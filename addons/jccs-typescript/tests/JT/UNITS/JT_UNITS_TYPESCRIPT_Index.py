from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.facts import ModuleIndex, Resolver, build_index, glob_pattern
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.project import ProjectConfig

from ..helpers import analyse, suite_exit_code


# A project whose modules import, re-export and extend each other.
PROJECT: dict[str, str] = {
    "src/index.ts": "export * from './models/index.js';\nexport {helper as util} from './util';\nexport {default as Main} from './main';\n",
    "src/models/index.ts": "export * from './shape';\nexport * from './circle.js';\nexport type {Named} from './named';\n",
    "src/models/shape.ts": "export abstract class Shape implements Named { static count = 0; abstract area(): number; name = ''; }\nexport let shapes = 0;\n"
                           "import type {Named} from './named';\n",
    "src/models/circle.ts": "import {Shape} from './shape';\nexport class Circle extends Shape { static unit = 1; override area() { return 1; } }\n",
    "src/models/named.ts": "export interface Named { name: string }\n",
    "src/util.ts": "export function helper() {}\nexport function unused() {}\n",
    "src/main.ts": "import {Circle, Shape} from './index';\nimport * as models from '@models/index';\nimport './side';\nexport default class Main {}\n",
    "src/side.ts": "console.log('side');\n",
    "src/cycle/a.ts": "export * from './b';\nexport const a = 1;\n",
    "src/cycle/b.ts": "export * from './a';\nexport const b = 2;\n",
    "src/cycle/user.ts": "import {a, b} from './a';\n",
    "src/merge.ts": "export interface Box { a: 1 }\nexport interface Box { b: 2 }\nexport function f(): void;\nexport function f(x?: 1) {}\nnamespace f {}\n",
    "src/globals.d.ts": "declare const VERSION: string;\ninterface Window { app: unknown }\n",
    "src/aug.ts": "export {};\ndeclare global { interface Window { other: 1 } }\n",
    "src/esm.mts": "export const m = 1;\n",
    "src/use-esm.ts": "import {m} from './esm.mjs';\nimport {x} from 'external-package';\nimport {y} from '../../outside';\n",
    "src/view.tsx": "export const View = 1;\n",
    "src/use-view.ts": "import {View} from './view.jsx';\n",
}

# tsconfig of PROJECT: aliases, baseUrl, rootDirs, output folders.
CONFIG: ProjectConfig = ProjectConfig(
    tsconfig="tsconfig.json", base_url="src", paths=(("@models/*", ("src/models/*",)), ("~util", ("src/util.ts",))),
    root_dirs=("src", "generated"), root_dir="src", out_dir="dist", package_entries=("dist/index.js", "dist/index.d.ts"),
)


def index_of(files: dict[str, str], config: ProjectConfig | None = None, through_dicts: bool = False) -> ModuleIndex:
    """
        Module index of a project held in memory.

        Parameters
        ----------
        files : dict[str, str]
            TypeScript texts by path.
        config : ProjectConfig | None
            Project configuration.
        through_dicts : bool
            Give the facts in their JSON form (as a cache would).

        Returns
        ----------
        ModuleIndex
            The index.
    """
    frontend: TypeScriptFrontend = TypeScriptFrontend()
    facts: dict[str, Any] = {path: frontend.facts(analyse(text, path)) for path, text in files.items()}
    if through_dicts:
        facts = {path: item.to_dict() for path, item in facts.items()}
    return build_index(facts, config if config is not None else CONFIG)


def _plain(value: Any) -> Any:
    """
        Plain, ordered form of an index table (mappings as sorted dicts, sets as sorted lists).

        Parameters
        ----------
        value : Any
            The table.

        Returns
        ----------
        Any
            Its plain form.
    """
    if isinstance(value, (dict, MappingProxyType)):
        return {key: _plain(item) for key, item in sorted(value.items())}
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def JT_resolution() -> None:
    """
        Relative specifiers (exact, TypeScript extensions, `.js`/`.mjs`/`.jsx` mapped to sources, `index` files),
        `paths` aliases (wildcard and exact), `baseUrl`, `rootDirs`; external and outside specifiers are None.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    cases: dict[tuple[str, str], str | None] = {
        ("src/index.ts", "./models/index.js"): "src/models/index.ts", ("src/index.ts", "./util"): "src/util.ts",
        ("src/main.ts", "./index"): "src/index.ts", ("src/main.ts", "@models/index"): "src/models/index.ts",
        ("src/main.ts", "~util"): "src/util.ts", ("src/main.ts", "models/shape"): "src/models/shape.ts",
        ("src/main.ts", "./models"): "src/models/index.ts", ("src/use-esm.ts", "./esm.mjs"): "src/esm.mts",
        ("src/use-view.ts", "./view.jsx"): "src/view.tsx", ("src/main.ts", "./globals.d.ts"): "src/globals.d.ts",
        ("src/main.ts", "./globals"): "src/globals.d.ts", ("generated/api.ts", "./util"): "src/util.ts",
        ("src/use-esm.ts", "external-package"): None, ("src/use-esm.ts", "../../outside"): None, ("src/main.ts", "/abs"): None,
        ("src/main.ts", "./missing"): None,
    }
    for (path, specifier), expected in cases.items():
        Assertion.eq(index.resolve(path, specifier), expected, f"{path}: {specifier}")
    Assertion.eq(index.data["resolved"]["src/use-esm.ts"]["external-package"], None, "resolved table")
    resolver: Resolver = Resolver(frozenset({"a.ts", "lib/index.d.ts"}), ProjectConfig(paths=(("*", ("lib/*",)), ("lib", ("lib/index.d.ts",)))))
    Assertion.eq((resolver.resolve("a.ts", "lib"), resolver.resolve("a.ts", "index"), resolver.resolve("a.ts", "nothing")),
                 ("lib/index.d.ts", "lib/index.d.ts", None), "catch-all alias and exact alias first")


def JT_exports_and_chains() -> None:
    """
        Exports per module with `export *` and named re-export chains followed to their declaration, type-only flags
        carried, `default` not re-exported by `export *`, and cycles cut.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    Assertion.eq(index.exported_names("src/index.ts"), frozenset({"Shape", "shapes", "Circle", "Named", "util", "Main"}), "public names")
    entry: Any = index.exports_of("src/index.ts")
    Assertion.eq((entry["Circle"]["origin"], entry["Circle"]["kind"], entry["Named"]["type_only"], entry["shapes"]["mutable"]),
                 ("src/models/circle.ts", "class", True, True), "entries")
    Assertion.eq((entry["util"]["origin"], entry["util"]["local"], entry["Main"]["origin"], entry["Main"]["local"]),
                 ("src/util.ts", "helper", "src/main.ts", "Main"), "renamed and default chains")
    Assertion.eq((index.exported_names("src/cycle/a.ts"), index.exported_names("src/cycle/b.ts")), (frozenset({"a", "b"}), frozenset({"a", "b"})), "cycle")
    Assertion.eq(index.exported_names("src/missing.ts"), frozenset(), "unknown module")


def JT_importers() -> None:
    """
        Importers per exported name: direct imports, imports through re-export chains and `export *`, whole-module
        imports (namespace, through an alias), named re-exports; side-effect imports and `export *` only as module
        importers (the names a star re-export passes on are counted at the files that import them).

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    Assertion.eq(index.importers_of("src/models/circle.ts", "Circle"), ("src/main.ts",), "through stars")
    Assertion.eq(index.module_importers_of("src/models/circle.ts"), ("src/models/index.ts",), "star re-export: module importer")
    Assertion.eq(index.importers_of("src/util.ts", "helper"), ("src/index.ts",), "named re-export")
    Assertion.eq(index.importers_of("src/util.ts", "unused"), (), "unused export")
    Assertion.eq(index.importers_of("src/models/index.ts", "anything"), ("src/main.ts",), "namespace import through an alias")
    Assertion.eq(index.importers_of("src/models/shape.ts", "Shape"), ("src/main.ts", "src/models/circle.ts"), "Shape")
    Assertion.eq(index.importers_of("src/side.ts", "x"), (), "side effect: no name")
    Assertion.eq(index.module_importers_of("src/side.ts"), ("src/main.ts",), "side effect: module importer")
    Assertion.eq(index.importers_of("src/cycle/b.ts", "b"), ("src/cycle/user.ts",), "through a cycle")
    Assertion.eq(index.imported_names("src/util.ts"), frozenset({"helper"}), "imported names")


def JT_entry_points() -> None:
    """
        Entry points from `package.json` (`dist/index.js` and `dist/index.d.ts` mapped to `src/index.ts` through
        `outDir` and `rootDir`), or from the `entry_points` globs, which replace them.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    Assertion.eq(sorted(path for path in PROJECT if index.is_entry_point(path)), ["src/index.ts"], "package entries")
    globbed: ModuleIndex = index_of(PROJECT, ProjectConfig(package_entries=("dist/index.js",), entry_globs=("src/models/*.ts", "main.ts")))
    Assertion.eq(sorted(path for path in PROJECT if globbed.is_entry_point(path)),
                 ["src/main.ts", "src/models/circle.ts", "src/models/index.ts", "src/models/named.ts", "src/models/shape.ts"], "globs")
    Assertion.eq([bool(glob_pattern(glob).match(path)) for glob, path in (("**/__tests__/**", "a/__tests__/b.ts"), ("src/[!x]*.ts", "src/a.ts"),
                                                                          ("src/?.ts", "src/ab.ts"), ("*.spec.ts", "deep/x.spec.ts"))],
                 [True, True, False, True], "glob forms")


def JT_classes_merged_and_globals() -> None:
    """
        Project classes by name with their path, base chains, static members; merged declarations (overloads once);
        globals from `declare global` and from script files; modules and scripts (`moduleDetection`).

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    Assertion.eq([(item["path"], item["bases"]) for item in index.class_info("Circle")], [("src/models/circle.ts", ["Shape"])], "class info")
    Assertion.eq(index.class_info("ns.Circle<T>"), index.class_info("Circle"), "qualified and generic names")
    Assertion.eq([item["name"] for item in index.base_chain("Circle")], ["Circle", "Shape", "Named"], "base chain")
    Assertion.eq((index.static_members("Circle"), index.static_members("Shape"), index.class_info("Missing")), (("unit",), ("count",), ()), "static members")
    Assertion.eq(dict(index.merged("src/merge.ts")), {"Box": ("interface", "interface"), "f": ("function", "namespace")}, "merged")
    Assertion.eq((index.global_declarations("Window"), index.global_declarations("VERSION")),
                 ((("src/aug.ts", "interface"), ("src/globals.d.ts", "interface")), (("src/globals.d.ts", "variable"),)), "globals")
    Assertion.eq((index.is_module("src/aug.ts"), index.is_module("src/globals.d.ts"), index.is_module("src/side.ts"), index.is_module("src/esm.mts")),
                 (True, False, False, True), "modules")
    forced: ModuleIndex = index_of(PROJECT, ProjectConfig(module_detection="force"))
    Assertion.eq((forced.is_module("src/side.ts"), forced.global_declarations("VERSION")), (True, ()), "moduleDetection force")


def JT_facts_from_cache_and_determinism() -> None:
    """
        The index is the same from facts objects and from their JSON form, and from facts given in another order;
        files without facts are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    first: ModuleIndex = index_of(PROJECT)
    second: ModuleIndex = index_of(dict(reversed(list(PROJECT.items()))), through_dicts=True)
    for key in ("exports", "importers", "module_importers", "merged", "modules", "entry_points", "resolved"):
        Assertion.eq(_plain(second.data[key]), _plain(first.data[key]), f"{key}: same index")
    Assertion.eq(dict(build_index({"a.ts": None, "b.ts": 3}).data["facts"]), {}, "no facts")
    Assertion.eq(build_index({}).dependency_payload("x.ts"), {}, "empty index")


def JT_dependency_payload() -> None:
    """
        The dependency payload of a file holds only what its rules read from other files: names others import from it,
        exports of the modules it imports from, classes its classes extend; it changes when one of them changes and
        not when an unrelated file changes.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = index_of(PROJECT)
    payload: dict[str, Any] = index.dependency_payload("src/models/circle.ts")
    Assertion.eq(payload["imported"], ["Circle"], "imported names")
    Assertion.eq([item[:2] for item in payload["modules"]], [["./shape", "src/models/shape.ts"]], "modules")
    Assertion.eq([item[1] for item in payload["bases"]], ["Shape", "Named"], "bases")
    Assertion.eq(index.dependency_payload("src/side.ts"), {}, "no dependency")
    unrelated: dict[str, str] = {**PROJECT, "src/util.ts": PROJECT["src/util.ts"] + "export const more = 1;\n"}
    Assertion.eq(index_of(unrelated).dependency_payload("src/models/circle.ts"), payload, "unrelated change")
    changed: dict[str, str] = {**PROJECT, "src/models/shape.ts": PROJECT["src/models/shape.ts"] + "export const extra = 1;\n"}
    Assertion(index_of(changed).dependency_payload("src/models/circle.ts") != payload, "an export of an imported module")
    based: dict[str, str] = {**PROJECT, "src/models/named.ts": "export interface Named { name: string; id: number }\n"}
    Assertion(index_of(based).dependency_payload("src/models/circle.ts") != payload, "a member of a base interface")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the ModuleIndex of jccs_typescript.facts: resolution, exports, importers, entry points, classes (plan 27,
# section 5.8).
JTT_TYPESCRIPT_UNITS_Index: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Index.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Index.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Index))
