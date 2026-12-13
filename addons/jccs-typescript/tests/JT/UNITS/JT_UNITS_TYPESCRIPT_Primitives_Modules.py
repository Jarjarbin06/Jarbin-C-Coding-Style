import re

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.primitives.modules import ExportGraph, Exports, GlobalScope, Imports, PRIMITIVES, exported_items, is_relative

from ..helpers import analyse, suite_exit_code
from .run_primitive import findings, positions


# Broken input every primitive of the family must survive.
BROKEN: str = "import {a from './x';\nexport {b as} from;\nexport let = ;\nrequire(\ndeclare global {\nwindow. = 1;\n"


def JT_imports_checks() -> None:
    """
        `typescript:imports`: default imports (the default check), `require` calls with an unshadowed `require`,
        type-only imports used as values (type positions and re-exports are fine), JSPB proto modules.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("import A, {default as B, c} from './a';\nimport * as pb from './msg_pb';\nimport {Msg} from './msg_pb';\nimport type {T} from './t';\n"
                 "import {type U, V} from './u';\nconst x = require('x');\nlet y: T = new T();\nconst z: typeof U = U;\nexport {T};\n"
                 "console.log(A, B, c, pb, Msg, V, x, y, z);\n")
    Assertion.eq(Imports().parameters[0].default, "default_import", "default check")
    Assertion.eq(findings({"a.ts": text}, Imports()), [("a.ts", 1, 8, "A"), ("a.ts", 1, 12, "B")], "default imports")
    Assertion.eq(positions({"a.ts": text}, Imports(), check="require_call"), [(6, 11)], "require")
    Assertion.eq(positions({"a.ts": "function require(n: string): string {\n  return n;\n}\nrequire('a');\n"}, Imports(), check="require_call"), [],
                 "shadowed require")
    Assertion.eq(findings({"a.ts": text}, Imports(), check="type_only_value_use"), [("a.ts", 7, 16, "T"), ("a.ts", 8, 21, "U")], "type-only values")
    Assertion.eq(positions({"a.ts": text}, Imports(), check="jspb_named"), [(2, 1)], "jspb")
    Assertion.eq(positions({"a.ts": "import * as p from './proto/x';\n"}, Imports(), check="jspb_named", jspb_pattern=re.compile(r"/proto/")), [(1, 1)],
                 "own pattern")


def JT_imports_relative_project() -> None:
    """
        `relative_project`: a specifier through tsconfig `paths` or written from the project root names a project file;
        relative specifiers and packages are fine.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "tsconfig.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@app/*": ["src/*"]}}}',
        "src/a.ts": "export const a = 1;\n",
        "src/b.ts": "import {a} from '@app/a';\nimport {a as b} from 'src/a';\nimport {a as c} from './a';\nimport {map} from 'rxjs/operators';\n"
                    "console.log(a, b, c, map);\n",
    }
    Assertion.eq(findings(files, Imports(), check="relative_project"), [("src/b.ts", 1, 17, "@app/a"), ("src/b.ts", 2, 22, "src/a")], "project files")
    Assertion.eq([is_relative(item) for item in ("./a", "../a", ".", "a", "@a/b")], [True, True, True, False, False], "is_relative")


def JT_exports_mutable() -> None:
    """
        `typescript:exports`: `export let`, `export var` and `export {x}` of a mutable module binding; constants, ambient
        declarations and re-exports are fine.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export let a = 1;\nexport var b = 1;\nexport const c = 1;\nexport declare let d: number;\nlet e = 1;\nconst f = 1;\nexport {e, f};\n"
    Assertion.eq(findings({"a.ts": text}, Exports()), [("a.ts", 1, 8, "a"), ("a.ts", 2, 8, "b"), ("a.ts", 7, 9, "e")], "mutable")


def JT_export_graph_unused() -> None:
    """
        `unused_exports`: exports no other file imports, outside entry points (package.json, the addon setting, the
        rule parameter) and names an entry point re-exports; overloads count once; script files are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "package.json": '{"name": "lib", "main": "./index.js"}',
        "index.ts": "export * from './api';\nexport function root(): void {}\n",
        "api.ts": "export function pub(): void {}\n",
        "util.ts": "export function used(): void {}\nexport function over(a: string): void;\nexport function over(a: number): void;\n"
                   "export function over(a: unknown): void {}\nexport const [x, y] = [1, 2];\n",
        "main.ts": "import {used} from './util';\nused();\nexport {};\n",
        "script.ts": "function global(): void {}\n",
    }
    Assertion.eq(ExportGraph().parameters[0].default, "unused_exports", "default check")
    Assertion.eq(findings(files, ExportGraph()), [("util.ts", 2, 17, "over"), ("util.ts", 5, 15, "x"), ("util.ts", 5, 18, "y")], "unused")
    Assertion.eq(findings(files, ExportGraph(), entry_points=("util.ts",)), [], "rule entry points")
    Assertion.eq(findings(files, ExportGraph(), "[addon:typescript]\nentry_points = util.ts\n"), [("api.ts", 1, 17, "pub"), ("index.ts", 2, 17, "root")],
                 "the setting replaces package.json")
    names: list[str] = [name for name, _, _ in exported_items(analyse("export default class {}\nexport {a as b};\nconst a = 1;\nexport * from './x';\n"))]
    Assertion.eq(names, ["default", "b"], "exported items")


def JT_export_graph_types_and_generics() -> None:
    """
        `unexported_api_types`, `type_reexports` (direct and through an import) and `explicit_generic_arguments`.

        Returns
        ----------
        None
            Nothing.
    """
    api: str = ("interface A {}\ninterface B {}\ntype C = number;\nclass D {}\nexport function f(a: A): C {\n  const b: B = {};\n  return 1;\n}\n"
                "export class E {\n  private d: D = new D();\n  e?: A;\n}\nexport interface F extends A {}\n")
    Assertion.eq(findings({"a.ts": api}, ExportGraph(), check="unexported_api_types"),
                 [("a.ts", 5, 22, "A"), ("a.ts", 5, 26, "C"), ("a.ts", 11, 7, "A"), ("a.ts", 13, 28, "A")], "API types")
    Assertion.eq(positions({"a.ts": "interface A {}\nexport function f(a: A): void {}\n"}, ExportGraph(), check="unexported_api_types"), [(2, 22)], "module")
    files: dict[str, str] = {
        "types.ts": "export interface Shape {}\nexport type Id = string;\nexport class Circle {}\nexport enum Kind {A}\n",
        "index.ts": "import {Id} from './types';\nexport {Shape, Circle, Kind} from './types';\nexport type {Shape as S2} from './types';\n"
                    "export {type Id as I2} from './types';\nexport {Id};\nexport {Foo} from 'external';\n",
    }
    Assertion.eq(findings(files, ExportGraph(), check="type_reexports"), [("index.ts", 2, 9, "Shape"), ("index.ts", 5, 9, "Id")], "type re-exports")
    generics: str = ("function empty<T>(): T[] {\n  return [];\n}\nconst make = <T,>(): T => ({} as T);\nfunction id<T>(x: T): T {\n  return x;\n}\n"
                     "function bounded<T, U extends T>(u: U): T {\n  return u;\n}\nexport const v = [empty(), empty<number>(), make(), id(1), bounded(1)];\n")
    Assertion.eq(findings({"a.ts": generics}, ExportGraph(), check="explicit_generic_arguments"),
                 [("a.ts", 11, 19, "empty"), ("a.ts", 11, 45, "make")], "return-only generics")


def JT_global_scope() -> None:
    """
        `typescript:global_scope`: `declare global` (the default), declarations of script files (modules and
        `moduleDetection = force` exempt), assignments to the global object (shadowed names exempt).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(GlobalScope().parameters[0].default, "declare_global", "default check")
    Assertion.eq(positions({"a.ts": "declare global {\n  const v: string;\n}\nexport {};\n"}, GlobalScope()), [(1, 1)], "declare global")
    script: str = "const a = 1, b = 2;\nfunction f(): void {}\ninterface I {}\nnamespace N {}\ndeclare module 'm' {}\nconsole.log(a, b);\n"
    Assertion.eq(findings({"s.ts": script}, GlobalScope(), check="script_declarations"),
                 [("s.ts", 1, 7, "a"), ("s.ts", 1, 14, "b"), ("s.ts", 2, 10, "f"), ("s.ts", 3, 11, "I"), ("s.ts", 4, 11, "N")], "script")
    Assertion.eq(positions({"m.ts": "const a = 1;\nexport {a};\n"}, GlobalScope(), check="script_declarations"), [], "module")
    forced: dict[str, str] = {"tsconfig.json": '{"compilerOptions": {"moduleDetection": "force"}}', "s.ts": script}
    Assertion.eq(positions(forced, GlobalScope(), check="script_declarations"), [], "moduleDetection force")
    assigned: str = "window.a = 1;\nglobalThis['b'] = 2;\nwindow.a.b = 3;\nfunction f(window: {a: number}): void {\n  window.a = 1;\n}\n"
    Assertion.eq(positions({"a.ts": assigned}, GlobalScope(), check="global_assignment"), [(1, 1), (2, 1)], "global object")


def JT_modules_tolerance() -> None:
    """
        Every check of the module primitives survives broken input.

        Returns
        ----------
        None
            Nothing.
    """
    for primitive in PRIMITIVES:
        Assertion.eq(primitive.languages, ("typescript",), f"{primitive.kind}: language")
        check: object = primitive.parameters[0]
        for value in check.choices:  # type: ignore[attr-defined]
            for _, line, column, _ in findings({"broken.ts": BROKEN}, primitive, check=value):
                Assertion(line >= 1 and column >= 1, f"{primitive.kind}/{value}: position")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.modules (plan 27, section 7.4): imports, exports, the export graph, the global
# scope.
JTT_TYPESCRIPT_UNITS_Primitives_Modules: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Modules.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Modules.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Modules))
