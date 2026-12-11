import ast

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, FixResult, run_check, run_fix
from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import GOOGLE_BAD, PEP8_BAD, PEP257_BAD, SET_CONFIGS


# Faulty project of each ruleset.
BAD_PROJECTS: dict[str, dict[str, str]] = {"pep8": PEP8_BAD, "google": GOOGLE_BAD, "pep257": PEP257_BAD}

# Rule ids of the error diagnostics of JCCS itself: a frontend that raised, an unparsed region, a check that crashed.
INTERNAL_ERROR_RULES: frozenset[str] = frozenset({"jccs/analysis-error", "jccs/syntax-error", "jccs/internal-error"})

# Codes of `pep8` on PEP8_BAD that only unsafe fixers or no fixer address: they stay after `--fix`.
PEP8_LEFT: set[str] = {"PYPEP8-E401", "PYPEP8-E501", "PYPEP8-E701", "PYPEP8-E711", "PYPEP8-E741", "PYPEP8-N801", "PYPEP8-N802"}

# Codes of `pep8` on PEP8_BAD that the safe fixers remove.
PEP8_FIXED: set[str] = {"PYPEP8-E201", "PYPEP8-E202", "PYPEP8-E225", "PYPEP8-E251", "PYPEP8-E302", "PYPEP8-P306"}


def _same_program(before: str, after: str) -> bool:
    """
        Whether two texts are the same Python program (same tree without positions).

        Parameters
        ----------
        before : str
            Text before fixing.
        after : str
            Text after fixing.

        Returns
        ----------
        bool
            True when the trees are equal.
    """
    return ast.dump(ast.parse(before)) == ast.dump(ast.parse(after))


def _internal_errors(result: CheckResult | FixResult) -> list[str]:
    """
        Diagnostics of JCCS itself in a run (a check that crashed, a frontend that raised, an unparsed region): a check
        that crashes reports nothing, so its findings would look fixed.

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[str]
            Rule id and path of each one.
    """
    return [f"{diagnostic.rule_id} {diagnostic.location.path}" for diagnostic in result.diagnostics if diagnostic.rule_id in INTERNAL_ERROR_RULES]


def JT_fix_runs_per_set() -> None:
    """
        `--fix` with each ruleset converges, keeps every program and is idempotent: a second run applies nothing.

        Returns
        ----------
        None
            Nothing.
    """
    for set_name, files in BAD_PROJECTS.items():
        first: FixResult = run_fix(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        Assertion(first.converged, f"{set_name}: converged")
        Assertion.eq(_internal_errors(first), [], f"{set_name}: no check crashed")
        Assertion(all(_same_program(files[path], first.files[path]) for path in files), f"{set_name}: same programs")
        second: FixResult = run_fix(dict(first.files), SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        Assertion.eq((len(second.applied), dict(second.files)), (0, dict(first.files)), f"{set_name}: idempotent")


def JT_fix_safe_only() -> None:
    """
        `--fix` with `pep8` applies the safe layout fixers and leaves the findings of unsafe fixers and of rules
        without a fixer; every finding is reported before the fix and no check crashes, so a finding that is gone
        after the fix was fixed.

        Returns
        ----------
        None
            Nothing.
    """
    before: CheckResult = run_check(PEP8_BAD, addons=(ADDON,), languages=("python",))
    found: set[str] = {diagnostic.code for diagnostic in before.diagnostics if not diagnostic.is_manual}
    Assertion(PEP8_LEFT | PEP8_FIXED <= found, f"findings before the fix: {sorted((PEP8_LEFT | PEP8_FIXED) - found)} missing")
    result: FixResult = run_fix(PEP8_BAD, addons=(ADDON,), languages=("python",))
    Assertion.eq(_internal_errors(result), [], "no check crashed")
    Assertion(len(result.applied) > 0 and all(fix.applicability.value == "safe" for fix in result.applied), "safe fixes applied")
    left: set[str] = {diagnostic.code for diagnostic in result.diagnostics if not diagnostic.is_manual}
    Assertion(PEP8_LEFT <= left, f"unsafe and manual findings left: {sorted(PEP8_LEFT - left)}")
    Assertion.eq(left & PEP8_FIXED, set(), "safe findings fixed")
    Assertion("import os, sys\n" in result.files["inventory/stock.py"], "unsafe import split not applied")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check --fix` runs with the safe fixers of the addon.
JTT_PYTHON_RUNS_Fix: JarTest = JarTest()
JTT_PYTHON_RUNS_Fix.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Fix.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Fix))
