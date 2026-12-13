from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check, run_fix
from jccs_typescript.addon import ADDON

from ..helpers import preset_config, rule_findings, suite_exit_code


# A module with an export another file uses and one nothing imports, and its importer (T-41).
UNUSED: dict[str, str] = {
    "src/a.ts": "/** Used. */\nexport const used = 1;\n\n/** Not used. */\nexport function helper(): number {\n  return used;\n}\n",
    "src/b.ts": "import {used} from './a';\n\n/** U. */\nexport const u = used;\n",
}

# A static method called on a subclass that only inherits it (T-55).
STATIC: dict[str, str] = {
    "src/base.ts": "/** Base. */\nexport class Base {\n  /** Make. */\n  static make(): number {\n    return 1;\n  }\n}\n",
    "src/sub.ts": "import {Base} from './base';\n\n/** Sub. */\nexport class Sub extends Base {}\n",
    "src/use.ts": "import {Base} from './base';\nimport {Sub} from './sub';\n\n/** V. */\nexport const v = Sub.make() + Base.make();\n",
}


def _fix(files: dict[str, str], config: str = "") -> tuple[dict[str, str], list[str]]:
    """
        `jccs check --fix --unsafe-fixes` of the `google` preset on a project held in memory.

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
    result: Any = run_fix(files, preset_config("google") + config, addons=(ADDON,), unsafe=True)
    return {path: result.files[path] for path in files}, [fix.kind for fix in result.applied]


def _counts(files: dict[str, str]) -> dict[str, int]:
    """
        Findings of the `google` preset on a project, by code.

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


def _assert_run(files: dict[str, str], expected: dict[str, str], code: str, label: str) -> None:
    """
        Assert a fix run: the expected texts, fewer findings of the fixed rule, no new finding, an idle second run.

        Parameters
        ----------
        files : dict[str, str]
            The project.
        expected : dict[str, str]
            The files after the run.
        code : str
            Code of the fixed rule.
        label : str
            Label of the assertions.

        Returns
        ----------
        None
            Nothing.
    """
    before: dict[str, int] = _counts(files)
    fixed, _ = _fix(files)
    Assertion.eq(fixed, expected, f"{label}: fixed texts")
    after: dict[str, int] = _counts(fixed)
    Assertion(after.get(code, 0) < before.get(code, 0), f"{label}: fewer {code}")
    Assertion.eq({key: count for key, count in after.items() if count > before.get(key, 0)}, {}, f"{label}: no new finding")
    Assertion.eq(_fix(fixed), (fixed, []), f"{label}: second run idle")


def JT_remove_export() -> None:
    """
        `remove_export` (T-41) drops `export` from a declaration of an imported module that no file imports; it leaves
        a module nothing imports (its exports may be its surface), an entry point and a test file alone.

        Returns
        ----------
        None
            Nothing.
    """
    expected: dict[str, str] = {**UNUSED, "src/a.ts": UNUSED["src/a.ts"].replace("export function helper", "function helper")}
    _assert_run(UNUSED, expected, "TSGOOGLE-S13", "remove_export")
    Assertion("export const u" in _fix(UNUSED)[0]["src/b.ts"], "kept: a module no file imports")
    entry: dict[str, str] = _fix(UNUSED, "\n[addon:typescript]\nentry_points = src/a.ts\n")[0]
    Assertion("export function helper" in entry["src/a.ts"], "kept: entry point")
    tests: dict[str, str] = {"src/a.test.ts": UNUSED["src/a.ts"], "src/b.ts": UNUSED["src/b.ts"].replace("./a", "./a.test")}
    Assertion("export function helper" in _fix(tests)[0]["src/a.test.ts"], "kept: test file")


def JT_named_export_leftovers() -> None:
    """
        `named_export` (T-42): `export default x;` of a declared name becomes `export {x};`, and
        `export {x as default} from` becomes `export {x} from`, their importers following; a reassigned `let` keeps
        its default export.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "src/make.ts": "/** Makes. */\nfunction make(): number {\n  return 1;\n}\n\nexport default make;\n",
        "src/use.ts": "import make from './make';\n\n/** Made. */\nexport const made = make();\n",
    }
    expected: dict[str, str] = {"src/make.ts": files["src/make.ts"].replace("export default make;", "export {make};"),
                                "src/use.ts": files["src/use.ts"].replace("import make from", "import {make} from")}
    _assert_run(files, expected, "TSGOOGLE-S12", "export default name")
    chain: dict[str, str] = {
        "src/make.ts": "/** Makes. */\nexport function make(): number {\n  return 1;\n}\n",
        "src/all.ts": "export {make as default} from './make';\n",
        "src/use.ts": "import make from './all';\n\n/** Made. */\nexport const made = make();\n",
    }
    fixed: dict[str, str] = _fix(chain)[0]
    Assertion.eq((fixed["src/all.ts"], fixed["src/use.ts"].splitlines()[0]), ("export {make} from './make';\n", "import {make} from './all';"), "re-export under default")
    reassigned: dict[str, str] = {"src/n.ts": "let n = 1;\n\n/** Bumps. */\nexport function bump(): void {\n  n++;\n}\n\nexport default n;\n",
                                  "src/use.ts": "import n from './n';\n\n/** V. */\nexport const v = n;\n"}
    Assertion("export default n;" in _fix(reassigned)[0]["src/n.ts"], "kept: reassigned binding")


def JT_static_dispatch() -> None:
    """
        `static_receiver` for TSGOOGLE-C8 (T-55) calls the static method on the declaring class imported in the file;
        without that import it is refused.

        Returns
        ----------
        None
            Nothing.
    """
    fixed, kinds = _fix(STATIC)
    Assertion("Base.make() + Base.make()" in fixed["src/use.ts"] and "static_receiver" in kinds, "declaring class named")
    alone: dict[str, str] = {**STATIC, "src/use.ts": "import {Sub} from './sub';\n\n/** V. */\nexport const v = Sub.make();\n"}
    Assertion("Sub.make()" in _fix(alone)[0]["src/use.ts"], "kept: the base class is not imported")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check --fix --unsafe-fixes` runs of the module and class fixes of plan 28 milestone M6 that read the
# module index (T-41, T-42 leftovers, T-55).
JTT_TYPESCRIPT_RUNS_ModuleFixes: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_ModuleFixes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_ModuleFixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_ModuleFixes))
