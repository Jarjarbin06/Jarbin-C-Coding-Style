import json
import pickle
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.facts import TsFacts, binding_names, build_facts
from jccs_typescript.frontend import TypeScriptFrontend

from ..helpers import analyse, suite_exit_code


# A module with every import form.
IMPORTS: str = (
    "import a, {b as c, type D} from './x.js';\n"
    "import * as ns from '../y';\n"
    "import type {T} from '@alias/z';\n"
    "import './side';\n"
    "import q = require('q');\n"
    "import Alias = Outer.Inner;\n"
    "const r = require('./req');\n"
    "async function load() { return import('./dyn'); }\n"
    "type X = import('./ty').T;\n"
)

# A module with every export form.
EXPORTS: str = (
    "import {imported} from './dep';\n"
    "import * as whole from './whole';\n"
    "export class Foo {}\n"
    "export let counter = 0, other = 1;\n"
    "export const {k, l: renamed, nested: [first]} = source;\n"
    "export interface I {}\n"
    "export type U = string;\n"
    "export enum E { A }\n"
    "export function f(): void;\n"
    "export function f(x?: number): void {}\n"
    "export namespace N.M { export const deep = 1; }\n"
    "var legacy = 1;\n"
    "export {legacy as old, imported as again, whole};\n"
    "export type {I as J};\n"
    "export * from './star';\n"
    "export * as grouped from './grouped';\n"
    "export {a as aa, type B} from './named';\n"
    "export default Foo;\n"
)

# A class hierarchy with every member kind.
CLASSES: str = (
    "export abstract class Base<T> extends mixin(Root) implements ns.Shape, Other<T> {\n"
    "  static readonly count = 1;\n"
    "  private value?: number;\n"
    "  #secret = 2;\n"
    "  constructor(protected readonly id: string, plain: number) { super(); }\n"
    "  override draw(): void {}\n"
    "  abstract area(): number;\n"
    "  get size() { return 1; }\n"
    "  set size(v) {}\n"
    "  [key: string]: unknown;\n"
    "  static { init(); }\n"
    "}\n"
    "interface Shape extends Named, geo.Positioned { area(): number; readonly name?: string }\n"
    "function local() { class Hidden {} }\n"
)


def _facts(text: str, path: str = "src/sample.ts") -> TsFacts:
    """
        Facts of a text, through the frontend hook.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Relative path.

        Returns
        ----------
        TsFacts
            The facts.
    """
    return TypeScriptFrontend().facts(analyse(text, path))


def JT_imports() -> None:
    """
        Every import form: default, named (with aliases and inline `type`), namespace, `import type`, side effect,
        `import x = require`, `require()` and `import()` calls, `import("x").T` types; `import x = A.B` is not a
        module import.

        Returns
        ----------
        None
            Nothing.
    """
    facts: TsFacts = _facts(IMPORTS)
    Assertion.eq(facts.module, True, "a module")
    Assertion.eq([(item["module"], item["form"], item["type_only"]) for item in facts.imports], [
        ("./x.js", "named", False), ("../y", "namespace", False), ("@alias/z", "named", True), ("./side", "side_effect", False),
        ("q", "require", False), ("./req", "require", False), ("./dyn", "dynamic", False), ("./ty", "type_import", True),
    ], "forms")
    first: dict[str, Any] = facts.imports[0]
    Assertion.eq((first["default"], first["names"]), ("a", [{"name": "b", "local": "c", "type_only": False}, {"name": "D", "local": "D", "type_only": True}]), "names")
    Assertion.eq((facts.imports[1]["namespace"], facts.imports[2]["names"][0]["type_only"]), ("ns", True), "namespace and import type")
    Assertion.eq(facts.specifiers(), ["./x.js", "../y", "@alias/z", "./side", "q", "./req", "./dyn", "./ty"], "specifiers")
    Assertion.eq(["Alias", "alias"] in facts.declarations, True, "import = A.B is a local alias")


def JT_exports() -> None:
    """
        Local exports with their kinds, mutable (`let`, `var`) flags and type-only flags; overloads once; re-exports
        (`export *`, `export * as`, named with `type`), an imported binding exported again (a re-export through the
        import), the default export and the declarations.

        Returns
        ----------
        None
            Nothing.
    """
    facts: TsFacts = _facts(EXPORTS)
    exports: list[tuple[Any, ...]] = [(item["name"], item["local"], item["kind"], item["type_only"], item["mutable"]) for item in facts.exports]
    Assertion.eq(exports, [
        ("Foo", "Foo", "class", False, False), ("counter", "counter", "variable", False, True), ("other", "other", "variable", False, True),
        ("k", "k", "variable", False, False), ("renamed", "renamed", "variable", False, False), ("first", "first", "variable", False, False),
        ("I", "I", "interface", False, False), ("U", "U", "type", False, False), ("E", "E", "enum", False, False),
        ("f", "f", "function", False, False), ("f", "f", "function", False, False), ("N", "N", "namespace", False, False),
        ("old", "legacy", "variable", False, True), ("J", "I", "interface", True, False), ("default", "Foo", "class", False, False),
    ], "local exports")
    reexports: list[tuple[Any, ...]] = [(item["module"], item["form"], item["alias"], item["via_import"], [(name["name"], name["alias"], name["type_only"]) for name in item["names"]])
                                        for item in facts.reexports]
    Assertion.eq(reexports, [
        ("./dep", "named", None, True, [("imported", "again", False)]), ("./whole", "named", None, True, [("*", "whole", False)]),
        ("./star", "star", None, False, []), ("./grouped", "star", "grouped", False, []),
        ("./named", "named", None, False, [("a", "aa", False), ("B", "B", True)]),
    ], "re-exports")
    Assertion.eq(["legacy", "variable"] in facts.declarations and ["f", "function"] in facts.declarations, True, "declarations")


def JT_export_assignment_and_umd() -> None:
    """
        `export =` records the `=` name with the kind of its local; `export as namespace` records the UMD name; a
        default export of an expression is a `value`.

        Returns
        ----------
        None
            Nothing.
    """
    facts: TsFacts = _facts("declare class Lib {}\nexport = Lib;\nexport as namespace LibGlobal;\n", "types/lib.d.ts")
    Assertion.eq([(item["name"], item["local"], item["kind"]) for item in facts.exports], [("=", "Lib", "class")], "export =")
    Assertion.eq(facts.ambient["umd"], "LibGlobal", "umd")
    Assertion.eq([(item["name"], item["kind"]) for item in _facts("export default 1 + 2;\n").exports], [("default", "value")], "default value")


def JT_classes() -> None:
    """
        Classes and interfaces outside function bodies: bases (calls such as mixins skipped), implemented interfaces,
        members with their kind, static, visibility, readonly, override, abstract and optional flags, and the members
        of constructor parameter properties.

        Returns
        ----------
        None
            Nothing.
    """
    facts: TsFacts = _facts(CLASSES)
    Assertion.eq([(item["name"], item["kind"]) for item in facts.classes], [("Base", "class"), ("Shape", "interface")], "classes, local one skipped")
    base: dict[str, Any] = facts.classes[0]
    Assertion.eq((base["exported"], base["abstract"], base["bases"], base["implements"]), (True, True, [], ["ns.Shape", "Other"]), "heritage")
    members: list[tuple[Any, ...]] = [(item["name"], item["kind"], item["static"], item["visibility"], item["readonly"], item["override"], item["abstract"], item["optional"])
                                      for item in base["members"]]
    Assertion.eq(members, [
        ("count", "property", True, "none", True, False, False, False), ("value", "property", False, "private", False, False, False, True),
        ("#secret", "property", False, "none", False, False, False, False), ("constructor", "constructor", False, "none", False, False, False, False),
        ("id", "property", False, "protected", True, False, False, False), ("draw", "method", False, "none", False, True, False, False),
        ("area", "method", False, "none", False, False, True, False), ("size", "get", False, "none", False, False, False, False),
        ("size", "set", False, "none", False, False, False, False), ("", "index", False, "none", False, False, False, False),
        ("", "static_block", False, "none", False, False, False, False),
    ], "members")
    shape: dict[str, Any] = facts.classes[1]
    Assertion.eq((shape["bases"], [(item["name"], item["kind"], item["readonly"], item["optional"]) for item in shape["members"]]),
                 (["Named", "geo.Positioned"], [("area", "method", False, False), ("name", "property", True, True)]), "interface")


def JT_ambient_and_script() -> None:
    """
        `declare global` names, `declare module "x"` blocks with their names, the top-level names of a script file (no
        import or export), and triple-slash references.

        Returns
        ----------
        None
            Nothing.
    """
    module: TsFacts = _facts("/// <reference path=\"./a.d.ts\" />\n/// <reference types='node' />\nexport {};\n"
                             "declare global { interface Window { x: number } var flag: boolean; }\n"
                             "declare module 'lib' { export function f(): void; const hidden: 1; }\n", "src/aug.d.ts")
    Assertion.eq((module.module, module.ambient["globals"], module.ambient["modules"], module.ambient["script"]),
                 (True, [["Window", "interface"], ["flag", "variable"]], [{"module": "lib", "names": ["f", "hidden"]}], []), "module augmentations")
    Assertion.eq(module.references, [{"kind": "path", "target": "./a.d.ts"}, {"kind": "types", "target": "node"}], "references")
    script: TsFacts = _facts("declare const VERSION: string;\nfunction helper() {}\ninterface Config { a: 1 }\n", "src/globals.d.ts")
    Assertion.eq((script.module, script.ambient["script"]), (False, [["VERSION", "variable"], ["helper", "function"], ["Config", "interface"]]), "script names")


def JT_json_without_positions() -> None:
    """
        Facts are JSON data without positions (only strings, booleans, None, lists and dicts), survive a JSON and a
        pickle round trip, and are memoised in the unit.

        Returns
        ----------
        None
            Nothing.
    """
    facts: TsFacts = _facts(EXPORTS + IMPORTS.replace("import a,", "import a2,") + CLASSES)
    data: dict[str, Any] = facts.to_dict()
    pending: list[Any] = [data]
    numbers: list[Any] = []
    while pending:
        value: Any = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            numbers.append(value)
    Assertion.eq(numbers, [], "no number (no position)")
    Assertion.eq(TsFacts.from_dict(json.loads(json.dumps(data))), facts, "JSON round trip")
    Assertion.eq(pickle.loads(pickle.dumps(facts)), facts, "pickle round trip")
    Assertion.eq(TsFacts.from_dict({}).ambient, {"globals": [], "modules": [], "script": [], "umd": None}, "defaults")
    unit: Any = analyse("export const a = 1;\n")
    frontend: TypeScriptFrontend = TypeScriptFrontend()
    Assertion(frontend.facts(unit) is frontend.facts(unit), "memoised")
    Assertion.eq(frontend.facts(object()), None, "another unit")
    Assertion.eq(build_facts(unit.tree, unit.tokens), frontend.facts(unit), "same facts without the memoised walk")


def JT_binding_names_and_broken_code() -> None:
    """
        Names of destructuring patterns (renamed, nested, defaults, rest), and facts of broken code never raise.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("const {a, b: c, d: {e}, ...f} = x, [g, , [h], ...i] = y;\n")
    declarators: list[Any] = [node for node in unit.tree.walk() if node.kind == "variable_declarator"]
    Assertion.eq([binding_names(node.fields.get("binding")) for node in declarators], [["a", "c", "e", "f"], ["g", "h", "i"]], "patterns")
    for text in ("export {", "import {a from", "class { extends", "export default", "declare module", "\x00\x01", ""):
        Assertion(isinstance(_facts(text), TsFacts), f"{text!r}: facts")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.facts (per-file facts): imports, exports, classes, ambient declarations (plan 27, section 5.8).
JTT_TYPESCRIPT_UNITS_Facts: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Facts.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Facts.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Facts))
