from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit
from jccs_typescript.facts import ModuleIndex, build_facts, build_index
from jccs_typescript.fixers import FIXERS
from jccs_typescript.fixers.exports import ADDED_NAME, NamedExport, export_changes, import_proof, index_proof
from jccs_typescript.fixers.names import Rename
from jccs_typescript.fixers.proofs import apply_edits
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, source, suite_exit_code


# A module, a named re-export, a star re-export, a namespace re-export and an importer of each.
FILES: dict[str, str] = {
    "src/m.ts": "export class Part {}\nexport default function make(): number {\n  return 1;\n}\n",
    "src/named.ts": "export {Part} from './m';\n",
    "src/star.ts": "export * from './m';\n",
    "src/use.ts": "import make, {Part} from './m';\nimport {Part as Q} from './star';\n\nexport const x = [make(), new Part(), new Q()];\n",
}


def _index(files: dict[str, str], entry_points: tuple[str, ...] = ()) -> ModuleIndex:
    """
        Module index of a project held in memory.

        Parameters
        ----------
        files : dict[str, str]
            The project.
        entry_points : tuple[str, ...]
            Paths of the public modules.

        Returns
        ----------
        ModuleIndex
            The index.
    """
    index: ModuleIndex = build_index({path: build_facts(analyse(text, path).tree, analyse(text, path).tokens) for path, text in files.items()})
    if not entry_points:
        return index
    return ModuleIndex(MappingProxyType({**index.data, "entry_points": frozenset(entry_points)}))


def _context(text: str, line: int, column: int, rename: str = "") -> Any:
    """
        A fix context without a project view (`available` False), as a unit test builds it.

        Parameters
        ----------
        text : str
            The file.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column.
        rename : str
            The `rename` data.

        Returns
        ----------
        Any
            The context.
    """
    project: Any = SimpleNamespace(available=False, index=lambda language: None)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({"rename": rename}))
    return SimpleNamespace(source=source(text, "src/m.ts"), unit=None, parameters=MappingProxyType({}), eol="\n", diagnostic=diagnostic, project=project)


def JT_exports_declared() -> None:
    """
        `named_export` is a fixer of the addon.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion("named_export" in [fixer.kind for fixer in FIXERS], "named_export declared")


def JT_export_changes() -> None:
    """
        A renamed export follows `export {x} from` and `export *`; a default made named is added by `export *` only;
        public entry points, namespace re-exports, `import()` and a name the module already exports refuse.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = _index(FILES)
    Assertion.eq(export_changes(index, "src/m.ts", {"Part": "Piece"}),
                 {"src/m.ts": {"Part": "Piece"}, "src/named.ts": {"Part": "Piece"}, "src/star.ts": {"Part": "Piece"}}, "rename chain")
    Assertion.eq(export_changes(index, "src/m.ts", {"default": "make"}), {"src/m.ts": {"default": "make"}, "src/star.ts": {ADDED_NAME: "make"}}, "default chain")
    Assertion.eq(export_changes(_index(FILES, ("src/named.ts",)), "src/m.ts", {"Part": "Piece"}), "src/named.ts is a public entry point", "entry point")
    spaced: dict[str, str] = {**FILES, "src/ns.ts": "export * as all from './m';\n"}
    Assertion.eq(export_changes(_index(spaced), "src/m.ts", {"Part": "Piece"}), "src/ns.ts re-exports src/m.ts as a namespace", "namespace re-export")
    lazy: dict[str, str] = {**FILES, "src/lazy.ts": "export const load = () => import('./m');\n"}
    Assertion.eq(export_changes(_index(lazy), "src/m.ts", {"Part": "Piece"}), "src/lazy.ts loads src/m.ts with dynamic", "dynamic import")
    both: dict[str, str] = {**FILES, "src/m.ts": FILES["src/m.ts"] + "export const Piece = 1;\n"}
    Assertion.eq(export_changes(_index(both), "src/m.ts", {"Part": "Piece"}), "src/m.ts already exports 'Piece'", "existing name")


def JT_index_proof() -> None:
    """
        The `ModuleIndex` re-run accepts a rename made in the module and its importers, and rejects one that leaves an
        importer on the old name.

        Returns
        ----------
        None
            Nothing.
    """
    index: ModuleIndex = _index(FILES)
    found: dict[str, dict[str, str]] = {"src/m.ts": {"Part": "Piece"}, "src/named.ts": {"Part": "Piece"}, "src/star.ts": {"Part": "Piece"}}
    renamed: dict[str, str] = {path: text.replace("Part", "Piece") for path, text in FILES.items() if path != "src/star.ts"}
    after: dict[str, TypeScriptUnit] = {path: analyse(text, path) for path, text in renamed.items()}
    locals_: dict[str, dict[str, str]] = {"src/use.ts": {"Part": "Piece"}}
    Assertion.eq(index_proof(index, after, found, locals_, {"src/m.ts": {"Part": "Piece"}}), None, "every link kept")
    stale: dict[str, TypeScriptUnit] = {**after, "src/named.ts": analyse(FILES["src/named.ts"], "src/named.ts")}
    Assertion.eq(index_proof(index, stale, found, locals_, {"src/m.ts": {"Part": "Piece"}}), "the imports and exports of src/named.ts no longer resolve as before",
                 "a re-export left on the old name")


def JT_import_proof() -> None:
    """
        The importer proof of `named_export` accepts a default import written as a named import and rejects a change
        outside the imports or a wrong imported name.

        Returns
        ----------
        None
            Nothing.
    """
    before: TypeScriptUnit = analyse(FILES["src/use.ts"], "src/use.ts")
    good: TypeScriptUnit = analyse(FILES["src/use.ts"].replace("import make, {Part}", "import {make, Part}"), "src/use.ts")
    modules: dict[str, dict[str, str]] = {"./m": {"default": "make"}}
    Assertion.eq(import_proof(before, good, modules), None, "named import")
    wrong: TypeScriptUnit = analyse(FILES["src/use.ts"].replace("import make, {Part}", "import {build as make, Part}"), "src/use.ts")
    Assertion.eq(import_proof(before, wrong, modules), "the imports no longer name the same exports", "another export")
    outside: TypeScriptUnit = analyse(FILES["src/use.ts"].replace("import make, {Part}", "import {make, Part}").replace("make()", "make(1)"), "src/use.ts")
    Assertion.eq(import_proof(before, outside, modules), "a token outside the imports changed", "code changed")


def JT_refused_without_project() -> None:
    """
        Without a project view, `named_export` proposes nothing and `rename` leaves exported names alone (other files
        cannot be seen), while a class that is not exported is renamed in its file; each fix is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export default function make(): number {\n  return 1;\n}\n"
    Assertion.eq(NamedExport().propose(_context(text, 1, 1)), (), "named_export without index")
    exported: str = "export class car_part {}\n"
    Assertion.eq(Rename().propose(_context(exported, 1, 14, "CarPart")), (), "exported class without index")
    local: str = "class car_part {}\n\nexport const part = new car_part();\n"
    edits: tuple[Edit, ...] = Rename().propose(_context(local, 1, 7, "CarPart"))
    fixed: str = apply_edits(local, edits)
    Assertion.eq(fixed, "class CarPart {}\n\nexport const part = new CarPart();\n", "local class renamed")
    Assertion.eq(Rename().propose(_context(fixed, 1, 7, "CarPart")), (), "idempotent")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Units of the multi-file fixers of plan 28 milestone M5 (`fixers/exports.py`): the export changes of a fix, the
# module index re-run, the importer proof of `named_export`, and the refusals without a project view.
JTT_TYPESCRIPT_UNITS_Fixers_Exports: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Exports.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Exports.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Exports))
