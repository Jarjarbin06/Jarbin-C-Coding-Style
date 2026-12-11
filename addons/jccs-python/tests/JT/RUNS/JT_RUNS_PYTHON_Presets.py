from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import GOOGLE_BAD, PEP8_BAD, PEP257_BAD, SET_PREFIXES, WIDE_LINES, automatic, preset_config


# Ruleset each preset selects.
PRESET_SETS: dict[str, str] = {"pep8": "pep8", "google": "google", "pep257": "pep257", "relaxed": "pep8"}


def JT_presets_select_their_set() -> None:
    """
        Each preset loads as a project configuration, checks Python only, reports only the codes of its set and
        fails on the faulty projects.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {**PEP8_BAD, **GOOGLE_BAD, **PEP257_BAD, "src/main.c": "int main(void)\n{\n    return 0;\n}\n"}
    for preset, set_name in PRESET_SETS.items():
        result: CheckResult = run_check(files, preset_config(preset), addons=(ADDON,))
        codes: set[str] = {code for _name, _line, code in automatic(result)}
        Assertion(bool(codes) and all(code.startswith(SET_PREFIXES[set_name]) for code in codes), f"{preset}: codes of {set_name} only")
        Assertion(all(not diagnostic.location.path.endswith(".c") for diagnostic in result.diagnostics), f"{preset}: Python only")
        Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, f"{preset}: exit code")


def JT_presets_relaxed_line_length() -> None:
    """
        `python:pep8` reports both wide lines and fails on these minor findings; `python:relaxed` allows 99 columns
        (only the 104-column line is reported) and fails on major findings only.

        Returns
        ----------
        None
            Nothing.
    """
    strict: CheckResult = run_check(WIDE_LINES, preset_config("pep8"), addons=(ADDON,))
    Assertion.eq(automatic(strict), [("wide.py", 5, "PYPEP8-E501"), ("wide.py", 6, "PYPEP8-E501")], "pep8: 79 columns")
    Assertion.eq(strict.outcome.exit_code, ExitCode.FINDINGS, "pep8 fails on minor")
    relaxed: CheckResult = run_check(WIDE_LINES, preset_config("relaxed"), addons=(ADDON,))
    Assertion.eq(automatic(relaxed), [("wide.py", 6, "PYPEP8-E501")], "relaxed: 99 columns")
    Assertion.eq(relaxed.outcome.exit_code, ExitCode.OK, "relaxed passes minor findings")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# `jccs check` runs with the configuration each preset of the addon gives.
JTT_PYTHON_RUNS_Presets: JarTest = JarTest()
JTT_PYTHON_RUNS_Presets.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Presets.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Presets))
