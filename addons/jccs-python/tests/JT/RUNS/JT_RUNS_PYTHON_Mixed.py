from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import PEP8_BAD


# A C file next to the Python package.
C_FILES: dict[str, str] = {"src/main.c": "int main(void)\n{\n    return 0;\n}\n"}


def JT_mixed_one_report() -> None:
    """
        C and Python in one project: one report, each file analysed by its own language, the rules of each language
        applied to its files only, no analysis error.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({**C_FILES, **PEP8_BAD}, addons=(ADDON,))
    kinds: dict[str, str] = {path: file.kind for path, file in result.report.project.files.items()}
    Assertion.eq(kinds, {"src/main.c": "c", "inventory/__init__.py": "python:source", "inventory/stock.py": "python:source"}, "kinds")
    python_paths: set[str] = {diagnostic.location.path for diagnostic in result.diagnostics if diagnostic.rule_id.startswith("python:")}
    c_paths: set[str] = {diagnostic.location.path for diagnostic in result.diagnostics if diagnostic.rule_id.startswith("jccs:")}
    Assertion(bool(python_paths) and python_paths <= {"inventory/__init__.py", "inventory/stock.py"}, "Python rules on Python files")
    Assertion(bool(c_paths) and c_paths <= {"src/main.c"}, "C rules on C files")
    Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics if diagnostic.rule_id.startswith("jccs/")], [], "no analysis error")


def JT_mixed_languages_key() -> None:
    """
        `[jccs] languages = python` drops the C file of a mixed project.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({**C_FILES, **PEP8_BAD}, addons=(ADDON,), languages=("python",))
    Assertion(all(diagnostic.location.path != "src/main.c" for diagnostic in result.diagnostics), "no finding on the C file")
    Assertion(any(diagnostic.rule_id.startswith("python:") for diagnostic in result.diagnostics), "Python findings")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# `jccs check` runs on a project that holds C and Python files.
JTT_PYTHON_RUNS_Mixed: JarTest = JarTest()
JTT_PYTHON_RUNS_Mixed.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Mixed.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Mixed))
