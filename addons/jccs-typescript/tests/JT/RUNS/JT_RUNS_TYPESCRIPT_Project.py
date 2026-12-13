import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.errors import ConfigError
from jccs_api.primitives import project_view
from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON
from jccs_typescript.errors import TsconfigError
from jccs_typescript.facts import ModuleIndex

from ..helpers import JCCS_LAUNCHER, findings, internal_errors, jccs_command, suite_exit_code, write_project


# A small multi-file project: a path alias, an `extends` chain, ESM `.js` specifiers, a package entry point.
FILES: dict[str, str] = {
    "tsconfig.json": "{\n  // app\n  \"extends\": \"./tsconfig.base.json\",\n  \"compilerOptions\": {\"outDir\": \"dist\", \"rootDir\": \"src\",},\n}\n",
    "tsconfig.base.json": "{\"compilerOptions\": {\"baseUrl\": \".\", \"paths\": {\"@lib/*\": [\"src/lib/*\"]}}}\n",
    "package.json": "{\"name\": \"demo\", \"main\": \"./dist/index.js\", \"types\": \"./dist/index.d.ts\"}\n",
    "src/index.ts": "export {Circle} from './shapes/circle.js';\nexport * from '@lib/math';\n",
    "src/shapes/base.ts": "export abstract class Shape {\n  static count = 0;\n  abstract area(): number;\n}\n",
    "src/shapes/circle.ts": "import {Shape} from './base.js';\nimport {square} from '@lib/math';\n\nexport class Circle extends Shape {\n  area(): number {\n"
                            "    return square(2);\n  }\n}\n",
    "src/lib/math.ts": "export function square(x: number): number {\n  return x * x;\n}\n\nexport function unused(): void {}\n",
    "src/standalone.ts": "const local = 1;\nconsole.log(local);\n",
}


# A tsconfig that cannot be read even tolerantly: the value of `compilerOptions` is missing.
BROKEN_TSCONFIG: str = "{\"compilerOptions\": "

# Rules of the `google` set that read the module index (PROJECT layer): relative imports of project files and unused
# exports.
INDEX_RULES: tuple[str, ...] = ("TSGOOGLE-S7", "TSGOOGLE-S13")


def _project(result: CheckResult) -> tuple[Any, ModuleIndex]:
    """
        Project context of a run and its TypeScript module index, built through the read-only project view.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        tuple[Any, ModuleIndex]
            (project context, index).
    """
    project: Any = result.report.project
    index: Any = project_view(SimpleNamespace(project=project)).index("typescript")
    Assertion(isinstance(index, ModuleIndex), "the link hook gives a ModuleIndex")
    return project, index


def JT_index_through_a_run() -> None:
    """
        A `jccs check` run over a multi-file project gives an index linked from the facts of every file, with the
        tsconfig chain (aliases) and the package entry point read from the project files; the PROJECT rules of
        INDEX_RULES read it: `@lib/math` is a project file imported by alias (TSGOOGLE-S7, info: exit code OK) and
        every export is imported or public through the entry point (no TSGOOGLE-S13).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(FILES, addons=(ADDON,), only=INDEX_RULES)
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion.eq((result.outcome.exit_code, findings(result)), (ExitCode.OK, [("src/shapes/circle.ts", 2, "TSGOOGLE-S7")]),
                 "exit code and findings: the alias of the base tsconfig resolved by the index, an info finding")
    project, index = _project(result)
    Assertion.eq(sorted(project.project_files), ["package.json", "tsconfig.base.json", "tsconfig.json"], "project files")
    Assertion.eq((index.resolve("src/shapes/circle.ts", "@lib/math"), index.resolve("src/index.ts", "./shapes/circle.js")),
                 ("src/lib/math.ts", "src/shapes/circle.ts"), "alias from the base tsconfig, .js mapped")
    Assertion.eq(sorted(path for path in FILES if index.is_entry_point(path)), ["src/index.ts"], "entry point from package.json")
    Assertion.eq((index.importers_of("src/lib/math.ts", "square"), index.importers_of("src/lib/math.ts", "unused")), (("src/shapes/circle.ts",), ()), "importers")
    Assertion.eq(index.exported_names("src/index.ts"), frozenset({"Circle", "square", "unused"}), "public names")
    Assertion.eq([item["path"] for item in index.base_chain("Circle")], ["src/shapes/circle.ts", "src/shapes/base.ts"], "base chain")


def JT_dependency_digest() -> None:
    """
        The dependency digest of a file depends on what its rules read from other files: deterministic, "" for a file
        that depends on no other file, changed by a new export of a module it imports from, unchanged by an edit of an
        unrelated file.

        Returns
        ----------
        None
            Nothing.
    """
    def digests(files: dict[str, str]) -> dict[str, str]:
        """
            Digest of every TypeScript file of a run.

            Parameters
            ----------
            files : dict[str, str]
                The project.

            Returns
            ----------
            dict[str, str]
                Digest by path.
        """
        project, _ = _project(run_check(files, addons=(ADDON,)))
        frontend: Any = project.frontend("typescript")
        return {path: frontend.dependency_digest(path, project) for path in sorted(files) if path.endswith(".ts")}

    first: dict[str, str] = digests(FILES)
    Assertion.eq(digests(FILES), first, "deterministic")
    Assertion.eq(first["src/standalone.ts"], "", "no dependency")
    Assertion(all(len(first[path]) == 64 for path in ("src/index.ts", "src/shapes/circle.ts", "src/lib/math.ts", "src/shapes/base.ts")), "digests")
    grown: dict[str, str] = digests({**FILES, "src/lib/math.ts": FILES["src/lib/math.ts"] + "export const PI = 3;\n"})
    Assertion(grown["src/shapes/circle.ts"] != first["src/shapes/circle.ts"], "a new export of an imported module")
    Assertion.eq(grown["src/shapes/base.ts"], first["src/shapes/base.ts"], "an unrelated file")


def JT_broken_tsconfig_refused() -> None:
    """
        A tsconfig that cannot be read even tolerantly stops the run before any file is analysed with
        `typescript:E0003` (a ConfigError: `jccs check` prints it and exits with code 3, see
        JT_broken_tsconfig_command); a missing configured tsconfig is not an error.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        run_check({**FILES, "tsconfig.json": BROKEN_TSCONFIG}, addons=(ADDON,))
    except ConfigError as error:
        Assertion.eq(error.code, "typescript:E0003", "code")
        Assertion("tsconfig.json: cannot be read (line 1, column 21" in str(error), f"message: {error}")
    else:
        Assertion(False, "a broken tsconfig is accepted")
    try:
        run_check({**FILES, "tsconfig.base.json": BROKEN_TSCONFIG}, addons=(ADDON,), only=INDEX_RULES)
    except ConfigError as error:
        Assertion.eq(error.code, "typescript:E0003", "code of a broken parent of the extends chain")
        Assertion("tsconfig.base.json: cannot be read" in str(error), f"message: {error}")
    else:
        Assertion(False, "a broken parent tsconfig is accepted")
    missing: CheckResult = run_check(FILES, "[addon:typescript]\ntsconfig = config/missing.json\n", addons=(ADDON,), only=INDEX_RULES)
    Assertion.eq(missing.outcome.exit_code, ExitCode.OK, "missing configured file")
    Assertion.eq(_project(missing)[1].resolve("src/shapes/circle.ts", "@lib/math"), None, "no alias without a tsconfig")


def JT_broken_tsconfig_command() -> None:
    """
        `bin/jccs check` on a scratch project whose tsconfig cannot be read prints the E0003 message and its advice,
        without a traceback, and exits with code 3 (configuration error), serial and with `--parallel`. Skipped when
        the JCCS launcher of a source checkout is not reachable (the addon installed alone).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-") as directory:
        root: Path = Path(directory) / "project"
        write_project(root, {**FILES, "tsconfig.json": BROKEN_TSCONFIG, ".JCCS/jccs.ini": "[addons]\nenable = typescript\n"})
        for arguments in (("check",), ("check", "--parallel", "2")):
            completed: subprocess.CompletedProcess[str] = jccs_command(root, Path(directory) / "global", *arguments)
            label: str = " ".join(arguments)
            Assertion.eq(completed.returncode, int(ExitCode.CONFIG), f"{label}: exit code")
            Assertion(completed.stderr.startswith("jccs: error: tsconfig.json: cannot be read (line 1, column 21"), f"{label}: message: {completed.stderr!r}")
            Assertion(f"hint: {TsconfigError.advice}" in completed.stderr, f"{label}: advice")
            Assertion("Traceback" not in completed.stdout + completed.stderr, f"{label}: no traceback")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory runs of plan 27 section 5.8 (`JT_RUNS_TYPESCRIPT_Project`): facts, link, dependency digests and the
# tsconfig refusal through `jccs check`.
JTT_TYPESCRIPT_RUNS_Project: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Project.fetch()
if not JCCS_LAUNCHER.is_file():
    print(f"JT_broken_tsconfig_command skipped: {JCCS_LAUNCHER} not found (the addon is not inside a JCCS checkout).")
    JTT_TYPESCRIPT_RUNS_Project.get_tests()["JT_broken_tsconfig_command"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Project))
