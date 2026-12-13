from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.errors import ConfigError
from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import corpus, findings, internal_errors, preset_config, suite_exit_code


# A project with every kind of TypeScript file and the project files.
FILES: dict[str, str | bytes] = {
    "src/index.ts": "export const answer: number = 42;\n",
    "src/module.mts": "export {answer} from './index.js';\n",
    "src/legacy.cts": "import path = require('path');\nexport = path;\n",
    "src/types.d.ts": "declare const flag: boolean;\n",
    "src/types.d.mts": "export declare function f(): void;\n",
    "src/view.tsx": "export const view = <div className=\"a\">{1}</div>;\n",
    "tsconfig.json": "{\"compilerOptions\": {\"strict\": true}}\n",
    "package.json": "{\"name\": \"demo\"}\n",
}

# Rule of the `google` set that every TypeScript file of FILES follows (no `var`): a run limited to it analyses every
# TypeScript file and ends with exit code OK, so that a refusal or a crash is not hidden by ordinary findings.
CLEAN_RULE: str = "TSGOOGLE-V1"

# Kind of each TypeScript file of FILES (JCCS 3.4.0: multi-dot globs and the specific claim win over `*.ts`).
EXPECTED_KINDS: dict[str, str] = {
    "src/index.ts": "typescript:source", "src/module.mts": "typescript:source", "src/legacy.cts": "typescript:source",
    "src/types.d.ts": "typescript:declaration", "src/types.d.mts": "typescript:declaration", "src/view.tsx": "typescript:tsx",
}


# Rules of the `google` set the valid corpus breaks on purpose (`var`, `with`, `debugger`).
GOOGLE_CORPUS_SLIPS: tuple[str, ...] = ("TSGOOGLE-V1", "TSGOOGLE-X10", "TSGOOGLE-X11")


def _refusal(config: str) -> ConfigError:
    """
        The configuration error of a run, which must stop before any file is analysed.

        Parameters
        ----------
        config : str
            Content of `.JCCS/jccs.ini`.

        Returns
        ----------
        ConfigError
            The error the run raised.
    """
    try:
        run_check(FILES, config, addons=(ADDON,))
    except ConfigError as error:
        return error
    raise AssertionError("the configuration is accepted")


def JT_kinds_and_units() -> None:
    """
        A run with the addon enabled gives each file its kind, reads the project files, and analyses every
        TypeScript file without error node (JSX only in `.tsx`, ambient declarations in `.d.ts`); limited to a rule
        every file follows, it ends with exit code OK.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(FILES, addons=(ADDON,), only=(CLEAN_RULE,))
    Assertion.eq((result.outcome.exit_code, result.codes), (ExitCode.OK, ()), "exit code and findings")
    project: Any = result.report.project
    Assertion.eq({path: project.file(path).kind for path in EXPECTED_KINDS}, EXPECTED_KINDS, "kinds")
    Assertion.eq(sorted(project.project_files), ["package.json", "tsconfig.json"], "project files")
    for path in EXPECTED_KINDS:
        unit: Any = project.language_unit(path)
        Assertion.eq((unit.errors, unit.fallback), ((), ""), f"{path}: analysed without error")
    Assertion.eq(project.language_unit("src/types.d.ts").tree.children[0].fields["ambient"], True, "ambient in a declaration file")
    Assertion.eq([node.kind for node in project.language_unit("src/view.tsx").tree.walk() if node.kind.startswith("jsx_")][:1], ["jsx_element"], "JSX in .tsx")


def JT_corpus_run() -> None:
    """
        A run over the whole valid corpus with each preset ends without an analysis, syntax or internal error, every
        file parsed without error node; the corpus breaks rules on purpose (`var`, `with`, `debugger` in the `google`
        set), so the minor findings fail the run (exit code 84).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {f"src/{name}": content for name, content in corpus().items()}
    for preset in ("google", "core"):
        result: CheckResult = run_check(files, preset_config(preset), addons=(ADDON,))
        Assertion.eq(internal_errors(result), [], f"{preset}: no analysis, syntax or internal error")
        project: Any = result.report.project
        Assertion.eq([path for path in files if project.language_unit(path).errors], [], f"{preset}: no error node")
        Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, f"{preset}: exit code")
        Assertion(result.outcome.counted > 0, f"{preset}: counted findings")
    google: set[str] = {code for _, _, code in findings(run_check(files, preset_config("google"), addons=(ADDON,), only=GOOGLE_CORPUS_SLIPS))}
    Assertion.eq(google, set(GOOGLE_CORPUS_SLIPS), "slips of the corpus")


def JT_settings_refused() -> None:
    """
        `[addon:typescript]` values the addon cannot use stop the run with `typescript:E0001`, located at their key
        line.

        Returns
        ----------
        None
            Nothing.
    """
    for config, line in (("[addon:typescript]\ntsconfig = ../tsconfig.json\n", 2), ("[addon:typescript]\ntsconfig = tsconfig.json\ntest_files = /abs/*.ts\n", 3)):
        error: ConfigError = _refusal(config)
        Assertion.eq((error.code, error.line), ("typescript:E0001", line), f"{config!r}: code and line")
    accepted: CheckResult = run_check(FILES, "[addon:typescript]\ntsconfig = config/tsconfig.json\nentry_points = src/index.ts\n", addons=(ADDON,),
                                      only=(CLEAN_RULE,))
    Assertion.eq((accepted.outcome.exit_code, accepted.codes), (ExitCode.OK, ()), "valid values accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory runs of plan 27 section 13.1 (`JT_RUNS_TYPESCRIPT_Kinds`): kinds of every TypeScript file, project files,
# settings refused at load time.
JTT_TYPESCRIPT_RUNS_Kinds: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Kinds.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Kinds.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Kinds))
