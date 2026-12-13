from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.frontend import LanguageFrontend

from jccs_typescript.errors import TsconfigError
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.project import ProjectConfig, join_path, package_entry_points, read_project_config

from ..helpers import source, suite_exit_code


# A tsconfig that extends a base in another folder; each path option is relative to the file that sets it.
CHAIN_FILES: dict[str, str] = {
    "tsconfig.json": "{\n  // child\n  \"extends\": \"./config/tsconfig.base\",\n  \"compilerOptions\": {\"jsx\": \"React-JSX\", \"outDir\": \"dist\",},\n}\n",
    "config/tsconfig.base.json": "{\"extends\": [\"@tsconfig/node20/tsconfig.json\", \"../tsconfig.json\"], \"compilerOptions\": {\"baseUrl\": \"..\", "
                                 "\"paths\": {\"@app/*\": [\"src/app/*\", \"lib/*\"], \"~\": [\"src/root.ts\"]}, \"rootDirs\": [\"../src\", \"../gen\"], "
                                 "\"jsx\": \"preserve\", \"moduleDetection\": \"Force\", \"rootDir\": \"../src\"}}\n",
}


def _refusal(files: dict[str, str], settings: dict[str, Any] | None = None) -> TsconfigError | None:
    """
        The error reading a project configuration raises.

        Parameters
        ----------
        files : dict[str, str]
            Project files.
        settings : dict[str, Any] | None
            `[addon:typescript]` values.

        Returns
        ----------
        TsconfigError | None
            The error, or None when the configuration is read.
    """
    try:
        read_project_config(files, settings or {})
    except TsconfigError as error:
        return error
    return None


def JT_join_path() -> None:
    """
        Paths written in project files become project paths; a path leaving the project or absolute is None.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([join_path("config", "../src/a"), join_path("", "./x/./y"), join_path("a", "."), join_path("", "..")],
                 ["src/a", "x/y", "a", None], "joined")
    Assertion.eq([join_path("", "/etc/x"), join_path("a", "../../b"), join_path("", "C:/x"), join_path("", " ")], [None, None, None, None], "refused")


def JT_missing_tsconfig() -> None:
    """
        No tsconfig file (default or configured) is not an error: no alias, no option, `moduleDetection` `auto`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(read_project_config({}, {}), ProjectConfig(), "empty project")
    config: ProjectConfig = read_project_config({"tsconfig.json": "{}"}, {"tsconfig": "config/tsconfig.app.json"})
    Assertion.eq((config.tsconfig, config.chain, config.paths), ("", (), ()), "configured file not given: nothing read")


def JT_extends_chain() -> None:
    """
        `extends` chains are followed inside the project (string or list, `.json` added, cycle-safe); options of a child
        override its parents; path options are resolved against the folder of the file that sets them; package
        `extends` are skipped and reported.

        Returns
        ----------
        None
            Nothing.
    """
    config: ProjectConfig = read_project_config(CHAIN_FILES, {})
    Assertion.eq(config.chain, ("tsconfig.json", "config/tsconfig.base.json"), "chain, cycle cut")
    Assertion.eq((config.base_url, config.paths), ("", (("@app/*", ("src/app/*", "lib/*")), ("~", ("src/root.ts",)))), "baseUrl and paths")
    Assertion.eq((config.root_dirs, config.root_dir, config.out_dir), (("src", "gen"), "src", "dist"), "folders")
    Assertion.eq((config.jsx, config.module_detection), ("react-jsx", "force"), "child overrides, lower case")
    Assertion.eq(len(config.problems), 1, "one skipped extends")
    Assertion("names a package" in config.problems[0], "package extends reported")


def JT_paths_without_base_url() -> None:
    """
        Without `baseUrl`, `paths` targets are relative to the folder of the tsconfig that sets them; a target leaving
        the project is dropped.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"app/tsconfig.json": "{\"compilerOptions\": {\"paths\": {\"#lib/*\": [\"./lib/*\", \"../../out/*\"]}}}"}
    config: ProjectConfig = read_project_config(files, {"tsconfig": "app/tsconfig.json"})
    Assertion.eq((config.tsconfig, config.tsconfig_dir, config.base_url, config.paths), ("app/tsconfig.json", "app", None, (("#lib/*", ("app/lib/*",)),)), "paths")


def JT_unreadable_tsconfig() -> None:
    """
        A tsconfig present but unreadable even tolerantly, or not an object, raises `typescript:E0003`, also for a
        parent of the chain; the message names the file and the position.

        Returns
        ----------
        None
            Nothing.
    """
    error: TsconfigError | None = _refusal({"tsconfig.json": "{\"compilerOptions\": {"})
    Assertion(error is not None, "broken default refused")
    Assertion.eq(error.code, "typescript:E0003", "code")
    Assertion("tsconfig.json: cannot be read (line 1" in str(error), f"message: {error}")
    Assertion(_refusal({"tsconfig.json": "[1, 2]"}) is not None, "not an object")
    Assertion(_refusal({"tsconfig.json": "{\"extends\": \"./tsconfig.base.json\"}", "tsconfig.base.json": "{oops}"}) is not None, "broken parent")
    Assertion.eq(_refusal({"tsconfig.json": "{} // fine\n"}), None, "tolerant text accepted")


def JT_package_entry_points() -> None:
    """
        `main`, `types`, `typings` and every target of `exports` (strings, subpath and condition objects, fallback
        lists; patterns and nulls skipped) are the package entries; an unreadable package.json gives none.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("{\"main\": \"./dist/index.js\", \"types\": \"dist/index.d.ts\", \"exports\": {\".\": {\"import\": {\"types\": \"./dist/index.d.mts\", "
                 "\"default\": \"./dist/index.mjs\"}, \"require\": \"./dist/index.cjs\"}, \"./util\": [\"./dist/util.js\"], \"./feat/*\": \"./dist/feat/*.js\", "
                 "\"./internal\": null}}")
    Assertion.eq(package_entry_points(text), ("dist/index.js", "dist/index.d.ts", "dist/index.d.mts", "dist/index.mjs", "dist/index.cjs", "dist/util.js"), "entries")
    Assertion.eq(package_entry_points("{\"exports\": \"./src/main.ts\"}"), ("src/main.ts",), "string exports")
    Assertion.eq((package_entry_points("{oops"), package_entry_points("[]"), package_entry_points(None)), ((), (), ()), "unreadable")


def JT_frontend_hints() -> None:
    """
        The `hints` hook reads the project files given by JCCS, never the TypeScript sources (an unparseable source
        changes nothing); a broken tsconfig raises `typescript:E0003` when the frontend is given the project files,
        and in `hints`; the entry globs come from the settings.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: TypeScriptFrontend = TypeScriptFrontend().with_project_files(CHAIN_FILES)
    hints: Any = frontend.hints((source("@@@ ((( broken", "src/a.ts"),), {})
    Assertion.eq(dict(hints), {"tsconfig": "tsconfig.json", "jsx": "react-jsx", "module_detection": "force"}, "hints")
    Assertion.eq(dict(frontend.hints((), {})), dict(hints), "no source read")
    Assertion.eq(dict(TypeScriptFrontend().hints((), {})), {"tsconfig": "", "jsx": "", "module_detection": "auto"}, "no project file")
    try:
        TypeScriptFrontend().with_project_files({"tsconfig.json": "{"})
    except TsconfigError as error:
        Assertion.eq(error.code, "typescript:E0003", "refused when the frontend is configured")
    else:
        Assertion(False, "a broken tsconfig is accepted by with_project_files")
    broken: TypeScriptFrontend = LanguageFrontend.with_project_files(TypeScriptFrontend(), {"tsconfig.json": "{"})
    try:
        broken.hints((), {})
    except TsconfigError as error:
        Assertion.eq(error.code, "typescript:E0003", "hints refusal")
    else:
        Assertion(False, "a broken tsconfig is accepted by hints")
    configured: TypeScriptFrontend = TypeScriptFrontend().with_settings({"entry_points": ("src/index.ts",)})
    Assertion.eq(configured.project_config().entry_globs, ("src/index.ts",), "entry globs")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.project: tsconfig chains and package.json entry points (plan 27, sections 5.7 and 11.2).
JTT_TYPESCRIPT_UNITS_Project: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Project.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Project))
