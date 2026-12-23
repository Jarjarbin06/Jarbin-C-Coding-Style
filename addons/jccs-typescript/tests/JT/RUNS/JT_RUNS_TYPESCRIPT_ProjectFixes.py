from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check, run_fix
from jccs_typescript.addon import ADDON

from ..helpers import preset_config, rename_public, rule_findings, suite_exit_code


# A three-file project with the slips the multi-file fixes of plan 28 milestone M5 repair: an interface with an `I`
# prefix and a class in snake_case (T-11), imported by name, through a namespace and through a re-export, and a default
# export imported by a default import (T-42).
PROJECT: dict[str, str] = {
    "src/shape.ts": (
        "/** A point. */\n"
        "export interface IPoint {\n"
        "  x: number;\n"
        "}\n"
        "\n"
        "/** A shape. */\n"
        "export class shape_box {\n"
        "  /** Width. */\n"
        "  width = 1;\n"
        "}\n"
        "\n"
        "/** Makes a box. */\n"
        "export default function makeBox(): shape_box {\n"
        "  return new shape_box();\n"
        "}\n"
    ),
    "src/index.ts": "export {shape_box, type IPoint} from './shape';\n",
    "src/main.ts": (
        "import makeBox from './shape';\n"
        "import {IPoint, shape_box} from './shape';\n"
        "import * as shapes from './shape';\n"
        "\n"
        "/** Runs. */\n"
        "export function run(origin: IPoint): number {\n"
        "  const box: shape_box = makeBox();\n"
        "  const other = new shapes.shape_box();\n"
        "  return box.width + other.width + origin.x;\n"
        "}\n"
    ),
}

# PROJECT once fixed with the `google` preset and `--unsafe-fixes`.
FIXED: dict[str, str] = {
    "src/shape.ts": (
        "/** A point. */\n"
        "export interface Point {\n"
        "  x: number;\n"
        "}\n"
        "\n"
        "/** A shape. */\n"
        "export class ShapeBox {\n"
        "  /** Width. */\n"
        "  width = 1;\n"
        "}\n"
        "\n"
        "/** Makes a box. */\n"
        "export function makeBox(): ShapeBox {\n"
        "  return new ShapeBox();\n"
        "}\n"
    ),
    "src/index.ts": "export {ShapeBox, type Point} from './shape';\n",
    "src/main.ts": (
        "import {makeBox} from './shape';\n"
        "import {Point, ShapeBox} from './shape';\n"
        "import * as shapes from './shape';\n"
        "\n"
        "/** Runs. */\n"
        "export function run(origin: Point): number {\n"
        "  const box: ShapeBox = makeBox();\n"
        "  const other = new shapes.ShapeBox();\n"
        "  return box.width + other.width + origin.x;\n"
        "}\n"
    ),
}

# A module with a class to rename and a default export, and its importers in every form: an aliased specifier, a
# default import next to named imports, `{default as x}`, `export {default} from`, and a file that imports through an
# `export *` chain.
FORMS: dict[str, str] = {
    "src/widget.ts": (
        "/** A part. */\n"
        "export class widget_part {}\n"
        "\n"
        "/** The widget. */\n"
        "export default class Widget {}\n"
        "\n"
        "/** A size. */\n"
        "export const size = 1;\n"
    ),
    "src/all.ts": "export * from './widget';\n",
    "src/use.ts": (
        "import Thing, {size, widget_part as Part} from './widget';\n"
        "import {default as Other} from './widget';\n"
        "import {widget_part} from './all';\n"
        "\n"
        "/** Everything. */\n"
        "export const items = [new Thing(), new Other(), new Part(), new widget_part(), size];\n"
    ),
    "src/again.ts": "export {default} from './widget';\n",
}

# FORMS once fixed.
FORMS_FIXED: dict[str, str] = {
    "src/widget.ts": (
        "/** A part. */\n"
        "export class WidgetPart {}\n"
        "\n"
        "/** The widget. */\n"
        "export class Widget {}\n"
        "\n"
        "/** A size. */\n"
        "export const size = 1;\n"
    ),
    "src/all.ts": "export * from './widget';\n",
    "src/use.ts": (
        "import {Widget as Thing, size, WidgetPart as Part} from './widget';\n"
        "import {Widget as Other} from './widget';\n"
        "import {WidgetPart} from './all';\n"
        "\n"
        "/** Everything. */\n"
        "export const items = [new Thing(), new Other(), new Part(), new WidgetPart(), size];\n"
    ),
    "src/again.ts": "export {Widget} from './widget';\n",
}

# A module whose exported class is named in snake_case and one importer, the base of the refusal cases.
SMALL: dict[str, str] = {
    "src/part.ts": "/** A part. */\nexport class car_part {}\n",
    "src/use.ts": "import {car_part} from './part';\n\n/** A part. */\nexport const part = new car_part();\n",
}

# A module with a default export and one importer, the base of the T-42 refusal cases.
DEFAULT: dict[str, str] = {
    "src/make.ts": "/** Makes. */\nexport default function make(): number {\n  return 1;\n}\n",
    "src/use.ts": "import make from './make';\n\n/** Made. */\nexport const made = make();\n",
}


def _fix(files: dict[str, str], config: str = "") -> tuple[dict[str, str], list[str]]:
    """
        `jccs check --fix --unsafe-fixes` of the `google` preset on a project held in memory, exported names allowed to
        change (`rename_public = true`, plan 37 HARDEN-02).

        Parameters
        ----------
        files : dict[str, str]
            The project.
        config : str
            Configuration added to the preset.

        Returns
        ----------
        tuple[dict[str, str], list[str]]
            The files after the run and the kinds of the applied fixes.
    """
    result: Any = run_fix(files, rename_public(preset_config("google")) + config, addons=(ADDON,), unsafe=True)
    return {path: result.files[path] for path in files}, [fix.kind for fix in result.applied]


def _counts(files: dict[str, str]) -> dict[str, int]:
    """
        Findings of the automatic and heuristic rules of the `google` preset on a project, by code.

        Parameters
        ----------
        files : dict[str, str]
            The project.

        Returns
        ----------
        dict[str, int]
            Count by code.
    """
    counts: dict[str, int] = {}
    for _, _, code in rule_findings(run_check(files, preset_config("google"), addons=(ADDON,))):
        counts[code] = counts.get(code, 0) + 1
    return counts


def _assert_fixed(files: dict[str, str], expected: dict[str, str], fixed_codes: tuple[str, ...], label: str) -> None:
    """
        Assert a fix run of a project: the expected texts, the fixed rules no longer report, no rule reports more, and a
        second run changes nothing.

        Parameters
        ----------
        files : dict[str, str]
            The project.
        expected : dict[str, str]
            The files after the run.
        fixed_codes : tuple[str, ...]
            Codes of the rules the fixes clear.
        label : str
            Label of the assertions.

        Returns
        ----------
        None
            Nothing.
    """
    before: dict[str, int] = _counts(files)
    Assertion.eq(sorted(code for code in fixed_codes if before.get(code)), sorted(fixed_codes), f"{label}: the fixed rules report before")
    fixed, _ = _fix(files)
    Assertion.eq(fixed, expected, f"{label}: fixed texts")
    after: dict[str, int] = _counts(fixed)
    Assertion.eq([code for code in fixed_codes if after.get(code)], [], f"{label}: the fixed rules no longer report")
    Assertion.eq({code: count for code, count in after.items() if count > before.get(code, 0)}, {}, f"{label}: no new finding")
    again, kinds = _fix(fixed)
    Assertion.eq((again, kinds), (fixed, []), f"{label}: second run changes nothing")


def _assert_kept(files: dict[str, str], path: str, fragment: str, label: str, config: str = "") -> None:
    """
        Assert that a fix run leaves a fragment of a file as it was (the fix is refused).

        Parameters
        ----------
        files : dict[str, str]
            The project.
        path : str
            The file.
        fragment : str
            Text that stays.
        label : str
            Label of the assertion.
        config : str
            Configuration added to the preset.

        Returns
        ----------
        None
            Nothing.
    """
    fixed, _ = _fix(files, config)
    Assertion(fragment in fixed[path], f"kept: {label}")


def JT_project_fixes() -> None:
    """
        The three-file project: the interface loses its `I` prefix and the class takes UpperCamelCase in the module,
        the re-export, the named imports and the namespace access (T-11); the default export becomes a named export
        and its default import a named import (T-42); nothing new is reported and a second run is idle.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_fixed(PROJECT, FIXED, ("TSGOOGLE-N11", "TSGOOGLE-N5", "TSGOOGLE-S12"), "project")


def JT_project_fix_forms() -> None:
    """
        Every importer form follows: an aliased specifier keeps its alias, an `export *` chain is followed, a default
        import next to named imports and `{default as x}` name the export, `export {default} from` re-exports it by
        name (`export {Widget as default} from`, then `export {Widget} from`: nothing imports its default, plan 28
        T-42), so TSGOOGLE-S12 no longer reports.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_fixed(FORMS, FORMS_FIXED, ("TSGOOGLE-N11", "TSGOOGLE-S12"), "forms")


def JT_specifier_default() -> None:
    """
        `export {x as default}` becomes `export {x}` and its default import a named import.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "src/make.ts": "/** Makes. */\nfunction make(): number {\n  return 1;\n}\n\nexport {make as default};\n",
        "src/use.ts": "import build from './make';\n\n/** Built. */\nexport const built = build();\n",
    }
    expected: dict[str, str] = {
        "src/make.ts": "/** Makes. */\nfunction make(): number {\n  return 1;\n}\n\nexport {make};\n",
        "src/use.ts": "import {make as build} from './make';\n\n/** Built. */\nexport const built = build();\n",
    }
    _assert_fixed(files, expected, ("TSGOOGLE-S12",), "specifier")


def JT_project_rename_mentions() -> None:
    """
        A project rename rewrites the backticked mentions of the name in the comments of every file it edits.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "src/part.ts": "/** A part, see `car_part`. */\nexport class car_part {}\n",
        "src/use.ts": "import {car_part} from './part';\n\n/** One `car_part`. */\nexport const part = new car_part();\n",
    }
    expected: dict[str, str] = {path: text.replace("car_part", "CarPart") for path, text in files.items()}
    _assert_fixed(files, expected, ("TSGOOGLE-N11",), "mentions")


def JT_project_index_fixes() -> None:
    """
        The fixes that read the module index are applied: `relative_specifier` (TSGOOGLE-S7) writes the relative path of
        a project file, and `error_new` (TSGOOGLE-K10) a `new` before an error class called through a namespace import.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "tsconfig.json": '{"compilerOptions": {"baseUrl": "."}}\n',
        "src/a.ts": "/** A value. */\nexport const a = 1;\n",
        "src/b.ts": "import {a} from 'src/a';\n\n/** B. */\nexport const b = a;\n",
        "src/errors.ts": "/** A failure. */\nexport class MyError extends Error {}\n",
        "src/use.ts": "import * as errors from './errors';\n\n/** Fails. */\nexport const failure = errors.MyError('m');\n",
    }
    fixed, kinds = _fix(files)
    Assertion.eq((fixed["src/b.ts"].splitlines()[0], fixed["src/use.ts"].splitlines()[-1]),
                 ("import {a} from './a';", "export const failure = new errors.MyError('m');"), "both fixes applied")
    Assertion.eq(sorted(kinds), ["error_new", "relative_specifier"], "applied kinds")


def JT_project_rename_refusals() -> None:
    """
        T-11 refuses: a public entry point on the chain, a module loaded by `import()`, merged declarations, a
        `declare global` block, a collision in an importer, a namespace import read as a whole, a decorated class, a
        new name the module already exports, a namespace re-export, a lower-case name written as a JSX tag, and a
        name of an importer that shares the collision key of the new name (`point` for `IPoint` -> `Point`, plan 37
        HARDEN-01).

        Returns
        ----------
        None
            Nothing.
    """
    fixed, _ = _fix(SMALL)
    Assertion("car_part" not in fixed["src/part.ts"] + fixed["src/use.ts"], "the base case is renamed in both files")
    _assert_kept(SMALL, "src/use.ts", "car_part", "entry point", "\n[addon:typescript]\nentry_points = src/part.ts\n")
    dynamic: dict[str, str] = {**SMALL, "src/lazy.ts": "/** Loads. */\nexport async function load(): Promise<unknown> {\n  return import('./part');\n}\n"}
    _assert_kept(dynamic, "src/use.ts", "car_part", "dynamic import")
    merged: dict[str, str] = {**SMALL, "src/part.ts": "/** A part. */\nexport interface car_part {\n  id: number;\n}\n\n/** A part. */\nexport class car_part {\n  id = 1;\n}\n"}
    _assert_kept(merged, "src/use.ts", "car_part", "merged declarations")
    global_block: dict[str, str] = {**SMALL, "src/part.ts": SMALL["src/part.ts"] + "\ndeclare global {\n  /** Box. */\n  interface Window {\n    box: unknown;\n  }\n}\n"}
    _assert_kept(global_block, "src/use.ts", "car_part", "declare global")
    collision: dict[str, str] = {**SMALL, "src/use.ts": SMALL["src/use.ts"] + "\n/** Kind. */\nexport type CarPart = number;\n"}
    _assert_kept(collision, "src/use.ts", "import {car_part}", "collision in an importer")
    whole: dict[str, str] = {**SMALL, "src/use.ts": "import * as parts from './part';\n\n/** Keys. */\nexport const keys = Object.keys(parts);\n"}
    _assert_kept(whole, "src/part.ts", "car_part", "namespace read as a whole")
    decorated: dict[str, str] = {**SMALL, "src/part.ts": "/** Marks. */\nfunction Mark(target: unknown): void {\n  void target;\n}\n\n/** A part. */\n@Mark\nexport class car_part {}\n"}
    _assert_kept(decorated, "src/use.ts", "car_part", "decorated class")
    exported: dict[str, str] = {**SMALL, "src/part.ts": SMALL["src/part.ts"] + "\nexport * from './kinds';\n", "src/kinds.ts": "/** Kind. */\nexport type CarPart = number;\n"}
    _assert_kept(exported, "src/use.ts", "car_part", "new name already exported")
    namespace: dict[str, str] = {**SMALL, "src/all.ts": "export * as parts from './part';\n"}
    _assert_kept(namespace, "src/use.ts", "car_part", "namespace re-export")
    tag: dict[str, str] = {
        "src/card.tsx": "/** A card. */\nexport const userCard = (): JSX.Element => <div />;\n",
        "src/app.tsx": "import {userCard} from './card';\n\n/** The app. */\nexport const app = <userCard />;\n",
    }
    _assert_kept(tag, "src/card.tsx", "userCard", "lower-case JSX tag")
    point: dict[str, str] = {"src/shape.ts": "/** A point. */\nexport interface IPoint {\n  x: number;\n}\n",
                             "src/use.ts": "import {IPoint} from './shape';\n\n/** X. */\nexport function getX(point: IPoint): number {\n  return point.x;\n}\n"}
    _assert_kept(point, "src/shape.ts", "IPoint", "a name of the same collision key in an importer (HARDEN-01)")


def JT_project_rename_public_names() -> None:
    """
        An exported name is not renamed unless `[jccs] rename_public` is on (plan 37, HARDEN-02): with the preset alone,
        `export class car_part`, `export {carPart as x}` style exports and `export default` keep their names and the
        findings stay; a module-private name is still renamed. Two names of one file that share a collision key
        (`fooBar` and `FooBar`) never both get the same new name (HARDEN-01).

        Returns
        ----------
        None
            Nothing.
    """
    plain: Any = run_fix(SMALL, preset_config("google"), addons=(ADDON,), unsafe=True)
    Assertion.eq(dict(plain.files), SMALL, "exported class kept")
    Assertion("TSGOOGLE-N11" in [diagnostic.code for diagnostic in plain.diagnostics], "finding kept")
    listed: dict[str, str] = {"src/part.ts": "/** A part. */\nclass car_part {}\n\nexport {car_part};\n"}
    Assertion.eq(dict(run_fix(listed, preset_config("google"), addons=(ADDON,), unsafe=True).files), listed, "export specifier kept")
    private: dict[str, str] = {"src/part.ts": "/** A part. */\nclass car_part {}\n\n/** One. */\nexport const one = new car_part();\n"}
    Assertion("CarPart" in run_fix(private, preset_config("google"), addons=(ADDON,), unsafe=True).files["src/part.ts"], "module-private class renamed")
    opted, _ = _fix(SMALL)
    Assertion("car_part" not in opted["src/part.ts"] + opted["src/use.ts"], "renamed with rename_public")
    both: dict[str, str] = {"src/calc.ts": "/** Diff. */\nexport function diff(foo_bar: number, FooBar: number): number {\n  return foo_bar - FooBar;\n}\n"}
    result: Any = run_fix(both, preset_config("google"), addons=(ADDON,), unsafe=True)
    Assertion.eq((dict(result.files), sorted(diagnostic.code for diagnostic in result.diagnostics if diagnostic.code == "TSGOOGLE-N12")),
                 (both, ["TSGOOGLE-N12", "TSGOOGLE-N12"]), "parameters of the same key: both kept")


def JT_named_export_refusals() -> None:
    """
        T-42 refuses: an anonymous default export, a public entry point, a framework file, a module loaded by
        `import()`, a name the module already exports, a namespace import that reads `default`, a default import next
        to a namespace import.

        Returns
        ----------
        None
            Nothing.
    """
    fixed, _ = _fix(DEFAULT)
    Assertion("default" not in fixed["src/make.ts"] and "import {make} from" in fixed["src/use.ts"], "the base case is named")
    anonymous: dict[str, str] = {**DEFAULT, "src/make.ts": "/** Makes. */\nexport default function (): number {\n  return 1;\n}\n"}
    _assert_kept(anonymous, "src/make.ts", "export default", "anonymous default")
    _assert_kept(DEFAULT, "src/use.ts", "import make from", "entry point", "\n[addon:typescript]\nentry_points = src/make.ts\n")
    page: dict[str, str] = {"src/pages/home.ts": DEFAULT["src/make.ts"], "src/use.ts": DEFAULT["src/use.ts"].replace("./make", "./pages/home")}
    _assert_kept(page, "src/pages/home.ts", "export default", "framework file")
    dynamic: dict[str, str] = {**DEFAULT, "src/lazy.ts": "/** Loads. */\nexport async function load(): Promise<unknown> {\n  return import('./make');\n}\n"}
    _assert_kept(dynamic, "src/use.ts", "import make from", "dynamic import")
    twice: dict[str, str] = {**DEFAULT, "src/make.ts": DEFAULT["src/make.ts"].replace("export default function make", "function make") + "\nexport {make, make as default};\n"}
    _assert_kept(twice, "src/make.ts", "make as default", "name already exported")
    member: dict[str, str] = {**DEFAULT, "src/use.ts": "import * as maker from './make';\n\n/** Made. */\nexport const made = maker.default();\n"}
    _assert_kept(member, "src/make.ts", "export default", "namespace reads default")
    mixed: dict[str, str] = {**DEFAULT, "src/use.ts": "import make, * as maker from './make';\n\n/** Made. */\nexport const made = [make(), maker];\n"}
    _assert_kept(mixed, "src/make.ts", "export default", "default import next to a namespace import")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check --fix --unsafe-fixes` runs of the multi-file fixes of plan 28 milestone M5 (T-11 project
# renames, T-42 named exports) with the `google` preset: the fixed projects, every importer form, and the refusals.
JTT_TYPESCRIPT_RUNS_ProjectFixes: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_ProjectFixes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_ProjectFixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_ProjectFixes))
