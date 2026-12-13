from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import suite_exit_code


# A multi-file project: a package entry point that re-exports a module, an alias in the tsconfig, classes across
# files, a type re-exported without `type`.
FILES: dict[str, str] = {
    "package.json": '{"name": "shapes", "main": "./dist/index.js"}',
    "tsconfig.json": '{"compilerOptions": {"rootDir": "src", "outDir": "dist", "baseUrl": ".", "paths": {"@lib/*": ["src/lib/*"]}}}',
    "src/index.ts": "export * from './api';\nexport {Shape} from './lib/types';\n",
    "src/api.ts": "export function area(): number {\n  return 1;\n}\n",
    "src/lib/types.ts": "export interface Shape {\n  area: number;\n}\n\nexport type Unused = string;\n",
    "src/lib/base.ts": "export class Base {\n  static create(): Base {\n    return new Base();\n  }\n}\n",
    "src/lib/sub.ts": "import {Base} from './base';\n\nexport class Sub extends Base {}\n",
    "src/main.ts": "import {Sub} from '@lib/sub';\nimport {Base} from './lib/base';\n\nconsole.log(Sub.create(), Base.create());\n",
    "src/legacy.ts": "function helper(): void {}\n",
}


def _found(result: CheckResult) -> list[tuple[str, int, int, str]]:
    """
        (path, line, column, rule code) of the diagnostics of a run, sorted.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        list[tuple[str, int, int, str]]
            The diagnostics.
    """
    return sorted((item.location.path, item.location.line, item.location.column, item.message.split(":", 1)[0]) for item in result.diagnostics)


def _run(files: dict[str, str], codes: tuple[str, ...], config: str = "") -> list[tuple[str, int, int, str]]:
    """
        Diagnostics of some rules on a project.

        Parameters
        ----------
        files : dict[str, str]
            The project.
        codes : tuple[str, ...]
            Rule codes (`--only`).
        config : str
            Content of `.JCCS/jccs.ini`.

        Returns
        ----------
        list[tuple[str, int, int, str]]
            The diagnostics.
    """
    return _found(run_check(files, config, addons=(ADDON,), only=codes))


def JT_unused_exports_across_files() -> None:
    """
        TSGOOGLE-S13: names imported elsewhere or reachable from the package entry point (through `export *` and named
        re-exports, an alias import included) are used; the others are reported; the `entry_points` setting replaces the package entry points.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_run(FILES, ("TSGOOGLE-S13",)), [("src/lib/types.ts", 5, 13, "TSGOOGLE-S13")],
                 "package entry point")
    configured: list[tuple[str, int, int, str]] = _run(FILES, ("TSGOOGLE-S13",), "[addon:typescript]\nentry_points = src/lib/*.ts\n")
    Assertion.eq(configured, [("src/api.ts", 1, 17, "TSGOOGLE-S13")], "entry_points setting")


def JT_core_unshared_exports() -> None:
    """
        TSCORE-T3 is the same check in the `core` set.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_run(FILES, ("TSCORE-T3",), "[rulesets]\ntypescript = core\n"),
                 [("src/lib/types.ts", 5, 13, "TSCORE-T3")], "core")


def JT_cross_file_rules() -> None:
    """
        Rules that read other files through the module index: type re-exports (S18), static dispatch through an aliased
        import (C8), alias imports of project files (S7), script declarations (TSCORE-T1, `moduleDetection`).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_run(FILES, ("TSGOOGLE-S18",)), [("src/index.ts", 2, 9, "TSGOOGLE-S18")], "type re-export")
    Assertion.eq(_run(FILES, ("TSGOOGLE-C8",)), [("src/main.ts", 4, 13, "TSGOOGLE-C8")], "static dispatch")
    Assertion.eq(_run(FILES, ("TSGOOGLE-S7",)), [("src/main.ts", 1, 19, "TSGOOGLE-S7")], "alias of a project file")
    core: str = "[rulesets]\ntypescript = core\n"
    Assertion.eq(_run(FILES, ("TSCORE-T1",), core), [("src/legacy.ts", 1, 10, "TSCORE-T1")], "script file")
    forced: dict[str, str] = dict(FILES, **{"tsconfig.json": '{"compilerOptions": {"moduleDetection": "force"}}'})
    Assertion.eq(_run(forced, ("TSCORE-T1",), core), [], "moduleDetection force")


def JT_same_report_every_run() -> None:
    """
        The project-wide rules give the same report on every run, and an unrelated file does not change the findings
        of the others. `jccs_api.testing.run_check` has no `--parallel` option: the cross-file data come only from the
        facts and the module index, which the engine links before the process pool forks (plan 27, section 5.10).

        Returns
        ----------
        None
            Nothing.
    """
    codes: tuple[str, ...] = ("TSGOOGLE-S13", "TSGOOGLE-S14", "TSGOOGLE-S18", "TSGOOGLE-C8", "TSGOOGLE-S7", "TSGOOGLE-T21")
    first: list[tuple[str, int, int, str]] = _run(FILES, codes)
    Assertion.eq(_run(FILES, codes), first, "deterministic")
    extra: dict[str, str] = dict(FILES, **{"src/other.ts": "export {};\n"})
    Assertion.eq(_run(extra, codes), first, "unrelated file")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory runs of the project-wide rules of batch C (`JT_RUNS_TYPESCRIPT_ExportGraph`): unused exports, type
# re-exports, static dispatch, alias imports and script declarations across the files of a project.
JTT_TYPESCRIPT_RUNS_ExportGraph: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_ExportGraph.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_ExportGraph.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_ExportGraph))
