from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api._rulesets import addon_set
from jccs_api.frontend import TokenVerifier
from jccs_api.testing import CheckResult, check_fixers, check_frontend, check_primitives, check_rules, run_check, run_fix
from sources.analysis.project import ProjectContext, build_project_context
from sources.addons.loader import import_candidate
from sources.addons.testing import fixture_addons
from sources.constants import ANALYSIS_ERROR_CODE, SYNTAX_ERROR_CODE
from sources.errors.base import error_message
from sources.diagnostics.model import Diagnostic
from sources.languages.registry import LanguageOrigin
from tests.JT.helpers import expect_error, suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO
from tests.JT.LANG.demo_addon.frontend import DemoFrontend, DemoUnit
from tests.JT.LANG.demo_addon.settings import DemoProjectFileError


# Rules of the demo addon, by short name.
NESTED: str = "demo:demo/structure/nested_loops"
LENGTH: str = "demo:demo/structure/function_length"
NAMES: str = "demo:demo/naming/identifiers"
SPACES: str = "demo:demo/layout/spaces"
TRAILING_C: str = "jccs:epitech/global_scope/trailing_spaces"
C_SYNTAX: str = "jccs:epitech/functions/number_of_parameters"


def _errors(result: CheckResult) -> list[Diagnostic]:
    """
        `jccs/analysis-error` diagnostics of a run.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        list[Diagnostic]
            The diagnostics.
    """
    return [diagnostic for diagnostic in result.diagnostics if diagnostic.rule_id == ANALYSIS_ERROR_CODE]


def JT_mixed_demo_contracts() -> None:
    """
        The test-only demo addon passes the contracts of `jccs_api.testing`: its frontend (tree, aliases of token
        and node kinds), its rules written with the vanilla generic primitives (every example), its fixer.

        Returns
        ----------
        None
            Nothing.
    """
    samples: dict[str, str] = {"a.demo": "fn f(a)\n    while a\n    end\nend\n", "broken.demo": "end\nwhile x\n", "empty.demo": ""}
    Assertion.eq(check_frontend(DEMO.languages[0], samples), (), "frontend")
    Assertion.eq(check_rules(DEMO), (), "rules")
    Assertion.eq(check_primitives(DEMO), (), "primitives")
    Assertion.eq(check_fixers(DEMO), (), "fixers")


def JT_mixed_one_report() -> None:
    """
        A project of C and demo files gives one report: the C rules check the C file, the demo rules (vanilla
        generic primitives) check the demo file, and `languages` restricts both.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"main.c": "int x; \n", "app.demo": "fn Run(a, b, c)\n    while a\n        while b\n        end\n    end\nend\n"}
    result: CheckResult = run_check(files, addons=(DEMO,), only=(TRAILING_C, NESTED, LENGTH, NAMES))
    Assertion.eq(result.codes, (f"app.demo:1:{LENGTH}", f"app.demo:1:{LENGTH}", f"app.demo:1:{NAMES}", f"app.demo:3:{NESTED}", f"main.c:1:{TRAILING_C}"), "codes")
    only_demo: CheckResult = run_check(files, addons=(DEMO,), languages=("demo",), only=(NESTED,))
    Assertion.eq(only_demo.codes, (f"app.demo:3:{NESTED}",), "demo only")


def JT_mixed_settings_reach_frontend() -> None:
    """
        The frontend receives the `[addon:demo]` values of the project (`LanguageFrontend.settings`): `keyword = def`
        makes `def` open a function; the vanilla languages get no settings.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.demo": "def Big(a)\nend\n"}
    Assertion.eq(run_check(files, addons=(DEMO,), only=(NAMES,)).codes, (f"a.demo:2:{SYNTAX_ERROR_CODE}",), "default keyword: end without block")
    configured: CheckResult = run_check(files, "[jccs]\nversion = 3\n\n[addon:demo]\nkeyword = def\n", addons=(DEMO,), only=(NAMES,))
    Assertion.eq(configured.codes, (f"a.demo:1:{NAMES}",), "keyword = def")
    languages: Any = addon_set((DEMO,)).languages
    Assertion.eq(languages.origin("demo"), LanguageOrigin("demo", "0", "https://example.org/demo/issues", ("demo.toml",)), "origin")
    Assertion(languages.origin("c") is None, "vanilla language has an origin")
    project: ProjectContext = build_project_context({"a.demo": b"def Big(a)\nend\n", "m.c": b"int x;\n"}, languages=languages, addon_settings={"demo": {"keyword": "def"}})
    frontend: Any = project.frontend("demo")
    Assertion.eq(dict(frontend.settings), {"keyword": "def"}, "settings")
    Assertion(frontend is project.frontend("demo") and frontend is not languages.frontend("demo"), "configured copy not kept")
    Assertion.eq(dict(languages.frontend("demo").settings), {}, "shared frontend changed")
    Assertion(project.frontend("c") is languages.frontend("c"), "vanilla frontend copied")
    unit: Any = project.language_unit("a.demo")
    Assertion(isinstance(unit, DemoUnit) and unit.tree.children[0].kind == "function", "unit not parsed with the setting")


def JT_mixed_project_files() -> None:
    """
        The project files a language declares (`Language.project_files`) are read once from the project root and given
        to its configured frontend only: `demo.toml` gives the demo keyword when `[addon:demo]` is absent, the section
        wins over it, a file the frontend refuses in `hints` is a configuration error (exit 3, its path and line, not
        `jccs/analysis-error`), and the file of a language the run does not check is not read.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.demo": "def Big(a)\nend\n", "demo.toml": "# demo\nkeyword = def\n"}
    Assertion.eq(run_check(files, addons=(DEMO,), only=(NAMES,)).codes, (f"a.demo:1:{NAMES}",), "keyword of demo.toml")
    section: CheckResult = run_check(files, "[jccs]\nversion = 3\n\n[addon:demo]\nkeyword = fn\n", addons=(DEMO,), only=(NAMES,))
    Assertion.eq(section.codes, (f"a.demo:2:{SYNTAX_ERROR_CODE}",), "[addon:demo] wins over demo.toml")
    broken: dict[str, str] = {**files, "demo.toml": "keyword = def\nkeyword def\n", "main.c": "int x; \n"}
    error: DemoProjectFileError | None = expect_error(DemoProjectFileError, run_check, broken, addons=(DEMO,), only=(NAMES, TRAILING_C), message="broken demo.toml accepted")
    if error is not None:
        Assertion.eq((error.code, int(error.exit_code), error_message(error)), ("demo:E0002", 3, "demo.toml:2: Invalid line 'keyword def'."), "project file error")
    Assertion.eq(run_check(broken, addons=(DEMO,), languages=("c",), only=(TRAILING_C,)).codes, (f"main.c:1:{TRAILING_C}",), "file of an unchecked language read")
    languages: Any = addon_set((DEMO,)).languages
    Assertion.eq((languages.project_files(), languages.project_files(("c", "make"))), (("demo.toml",), ()), "declared project files")
    project: ProjectContext = build_project_context({"a.demo": b"def f()\nend\n", "m.c": b"int x;\n"}, languages=languages,
                                                    project_files={"demo.toml": "keyword = def\n", "other.toml": "x\n"})
    Assertion.eq(dict(project.frontend("demo").project_files), {"demo.toml": "keyword = def\n"}, "files of the language")
    Assertion.eq((dict(languages.frontend("demo").project_files), dict(project.frontend("c").project_files)), ({}, {}), "shared or vanilla frontend changed")
    Assertion.eq(project.language_unit("a.demo").tree.children[0].kind, "function", "unit not analysed with the project file")


def JT_mixed_syntax_errors() -> None:
    """
        `jccs/syntax-error` is reported for any language whose frontend reports error nodes (plan 20, section 6.3), with
        the C semantics: info, first region, count of regions, only when a rule of the file's language needs SYNTAX
        (a demo syntax rule does not report the C errors, a C text rule does not report them either); a tokens-only
        language (the sample addon) never gets one.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"b.demo": "fn f(a)\nwhile a\n", "c.demo": "end\n", "ok.demo": "fn g(a)\nend\n", "bad.c": "int f(void)\n{\n    x = ;\n}\n"}
    result: CheckResult = run_check(files, addons=(DEMO,), only=(NESTED, TRAILING_C))
    found: list[tuple[str, int, int, int, int, str, str, Any]] = [
        (item.location.path, item.location.line, item.location.column, item.location.end_line, item.location.end_column, item.severity.value, item.message,
         dict(item.data)) for item in result.diagnostics if item.rule_id == SYNTAX_ERROR_CODE]
    Assertion.eq(found, [("b.demo", 1, 7, 1, 8, "info", "2 region(s) could not be parsed; syntax checks skip them", {"regions": 2}),
                         ("c.demo", 1, 1, 1, 4, "info", "1 region(s) could not be parsed; syntax checks skip them", {"regions": 1})], "demo syntax errors")
    Assertion.eq(result.outcome.exit_code, ExitCode.OK, "syntax errors counted as findings")
    Assertion.eq(run_check(files, addons=(DEMO,), only=(SPACES,)).codes, (), "text rule reported syntax errors")
    with_c: CheckResult = run_check(files, addons=(DEMO,), only=(NESTED, C_SYNTAX))
    Assertion.eq([code for code in with_c.codes if code.endswith(SYNTAX_ERROR_CODE)], [f"b.demo:1:{SYNTAX_ERROR_CODE}", f"bad.c:3:{SYNTAX_ERROR_CODE}",
                                                                                     f"c.demo:1:{SYNTAX_ERROR_CODE}"], "C syntax rule")
    sample: Any = import_candidate(fixture_addons("sample")[0])
    broken: CheckResult = run_check({"a.smp": "PRINT \"open\n"}, addons=(sample,), only=("sample:*",))
    Assertion([code for code in broken.codes if code.endswith(SYNTAX_ERROR_CODE)] == [], f"tokens-only language: {broken.codes}")


def JT_mixed_analysis_error() -> None:
    """
        A frontend that raises on a file gives `jccs/analysis-error` on that file (fatal, naming the language, the
        addon, its version and its issues page), the file's checks are skipped, the other files are still checked,
        and the run exits INTERNAL (1).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"bad.demo": "fn f(a, b, c)\nCRASH\nend\n", "good.demo": "fn g(a, b, c)\nend\n", "main.c": "int x; \n"}
    result: CheckResult = run_check(files, addons=(DEMO,), only=(LENGTH, TRAILING_C))
    errors: list[Diagnostic] = _errors(result)
    Assertion.eq([(item.location.path, item.location.line, item.severity.value) for item in errors], [("bad.demo", 1, "fatal")], "analysis errors")
    Assertion.eq(errors[0].message, "the demo frontend (addon demo 0) raised on this file, so its checks were skipped: RuntimeError: demo frontend bug; "
                                    "report it at https://example.org/demo/issues", "message")
    Assertion.eq(dict(errors[0].data), {"language": "demo", "addon": "demo", "version": "0"}, "data")
    Assertion.eq(result.codes, (f"bad.demo:1:{ANALYSIS_ERROR_CODE}", f"good.demo:1:{LENGTH}", f"main.c:1:{TRAILING_C}"), "other files still checked")
    Assertion.eq((result.outcome.exit_code, result.outcome.reason), (ExitCode.INTERNAL, "1 file(s) could not be analysed"), "outcome")
    text_only: CheckResult = run_check(files, addons=(DEMO,), only=(SPACES,))
    Assertion.eq(_errors(text_only), [], "a text check analysed the file")


def JT_mixed_hints_error() -> None:
    """
        A `hints` pre-pass that raises gives `jccs/analysis-error` on every file of the language that a token or
        syntax check receives, and none on the other languages.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.demo": "# HINTSBUG\n", "b.demo": "fn g(a, b, c)\nend\n", "main.c": "int x; \n"}
    result: CheckResult = run_check(files, addons=(DEMO,), only=(LENGTH, TRAILING_C))
    Assertion.eq([item.location.path for item in _errors(result)], ["a.demo", "b.demo"], "analysis errors")
    Assertion("ValueError: demo hints bug" in _errors(result)[0].message, "exception not named")
    Assertion.eq(result.codes[-1], f"main.c:1:{TRAILING_C}", "C file not checked")
    Assertion.eq(result.outcome.exit_code, ExitCode.INTERNAL, "exit code")


def JT_mixed_generic_fix() -> None:
    """
        `--fix` applies the safe fixes of a demo rule (an addon fixer and a vanilla text fixer), verified by the
        generic `TokenVerifier`.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: Any = run_fix({"a.demo": "print   a\nprint b  \n"}, addons=(DEMO,), only=(SPACES,))
    Assertion.eq(fixed.files["a.demo"], "print a\nprint b\n", "fixed text")
    Assertion.eq(sorted(fix.kind for fix in fixed.applied), ["squeeze_spaces", "strip_trailing_whitespace"], "applied")
    Assertion.eq(fixed.diagnostics, (), "left")
    Assertion(isinstance(DemoFrontend().verifier(), TokenVerifier), "verifier")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of a project mixing C and an addon language (plan 20, section 10): one report, settings, analysis errors.
JTT_JCCS_LANG_Mixed: JarTest = JarTest()
JTT_JCCS_LANG_Mixed.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Mixed.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Mixed))
