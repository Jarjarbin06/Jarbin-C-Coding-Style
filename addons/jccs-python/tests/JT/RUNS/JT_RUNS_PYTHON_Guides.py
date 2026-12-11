from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import (GOOGLE_BAD, GOOGLE_CLEAN, PEP8_BAD, PEP8_CLEAN, PEP257_BAD, PEP257_CLEAN, SET_CONFIGS, SET_PREFIXES,
                        automatic)


# Findings of `pep8` on PEP8_BAD, as (file name, line, code).
PEP8_EXPECTED: list[tuple[str, int, str]] = [
    ("stock.py", 2, "PYPEP8-E401"), ("stock.py", 3, "PYPEP8-P202"), ("stock.py", 4, "PYPEP8-E225"),
    ("stock.py", 5, "PYPEP8-E201"), ("stock.py", 5, "PYPEP8-E202"), ("stock.py", 5, "PYPEP8-E302"),
    ("stock.py", 5, "PYPEP8-P1101"), ("stock.py", 7, "PYPEP8-E701"), ("stock.py", 7, "PYPEP8-E711"),
    ("stock.py", 7, "PYPEP8-P306"), ("stock.py", 8, "PYPEP8-P306"), ("stock.py", 9, "PYPEP8-P306"),
    ("stock.py", 12, "PYPEP8-E302"), ("stock.py", 12, "PYPEP8-N801"), ("stock.py", 14, "PYPEP8-E251"),
    ("stock.py", 14, "PYPEP8-E251"), ("stock.py", 14, "PYPEP8-E741"), ("stock.py", 14, "PYPEP8-N802"),
    ("stock.py", 14, "PYPEP8-P801"), ("stock.py", 16, "PYPEP8-E302"), ("stock.py", 16, "PYPEP8-P801"),
    ("stock.py", 17, "PYPEP8-E501"),
]

# Findings of `google` on GOOGLE_BAD.
GOOGLE_EXPECTED: list[tuple[str, int, str]] = [
    ("cart.py", 1, "PYGOOGLE-D1"), ("cart.py", 1, "PYGOOGLE-Q4"), ("cart.py", 3, "PYGOOGLE-I4"),
    ("cart.py", 6, "PYGOOGLE-F5"), ("cart.py", 6, "PYGOOGLE-T1"), ("cart.py", 7, "PYGOOGLE-D1"),
    ("cart.py", 7, "PYGOOGLE-D2"), ("cart.py", 7, "PYGOOGLE-Q4"), ("cart.py", 10, "PYGOOGLE-E1"),
    ("cart.py", 14, "PYGOOGLE-D6"), ("cart.py", 14, "PYGOOGLE-N3"), ("cart.py", 14, "PYGOOGLE-N6"),
    ("cart.py", 14, "PYGOOGLE-T1"),
]

# Findings of `pep257` on PEP257_BAD.
PEP257_EXPECTED: list[tuple[str, int, str]] = [
    ("__init__.py", 1, "PYPEP257-D104"), ("text.py", 1, "PYPEP257-D100"), ("text.py", 3, "PYPEP257-D201"),
    ("text.py", 3, "PYPEP257-D300"), ("text.py", 3, "PYPEP257-D400"), ("text.py", 3, "PYPEP257-D401"),
    ("text.py", 7, "PYPEP257-D101"), ("text.py", 8, "PYPEP257-D107"),
]


def _guide(set_name: str, clean: dict[str, str], bad: dict[str, str], expected: list[tuple[str, int, str]]) -> None:
    """
        Run one ruleset on a clean and on a faulty project: the clean one has no automatic finding and exits with
        OK, the faulty one has exactly the expected findings, all with the prefix of the set, and exits with FINDINGS.

        Parameters
        ----------
        set_name : str
            Ruleset.
        clean : dict[str, str]
            Project that follows the guide.
        bad : dict[str, str]
            Project that breaks the guide.
        expected : list[tuple[str, int, str]]
            Findings of the faulty project.

        Returns
        ----------
        None
            Nothing.
    """
    good: CheckResult = run_check(clean, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
    Assertion.eq(automatic(good), [], f"{set_name}: clean project")
    Assertion.eq(good.outcome.exit_code, ExitCode.OK, f"{set_name}: clean exit code")
    faulty: CheckResult = run_check(bad, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
    Assertion.eq(automatic(faulty), expected, f"{set_name}: findings")
    Assertion(all(diagnostic.code.startswith(SET_PREFIXES[set_name]) for diagnostic in faulty.diagnostics), f"{set_name}: prefixes")
    Assertion.eq(faulty.outcome.exit_code, ExitCode.FINDINGS, f"{set_name}: faulty exit code")


def JT_guides_pep8_project() -> None:
    """
        `pep8` (the default set) on a package: nothing on the clean one, the expected PYPEP8- codes on the faulty one.

        Returns
        ----------
        None
            Nothing.
    """
    _guide("pep8", PEP8_CLEAN, PEP8_BAD, PEP8_EXPECTED)


def JT_guides_google_project() -> None:
    """
        `google` on a module: nothing on the clean one, the expected PYGOOGLE- codes on the faulty one.

        Returns
        ----------
        None
            Nothing.
    """
    _guide("google", GOOGLE_CLEAN, GOOGLE_BAD, GOOGLE_EXPECTED)


def JT_guides_pep257_project() -> None:
    """
        `pep257` on a package: nothing on the clean one, the expected PYPEP257- codes on the faulty one.

        Returns
        ----------
        None
            Nothing.
    """
    _guide("pep257", PEP257_CLEAN, PEP257_BAD, PEP257_EXPECTED)


def JT_guides_sets_hold_their_guide_only() -> None:
    """
        A set reports only its own codes, even on files written against another guide.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {**PEP8_BAD, **GOOGLE_BAD, **PEP257_BAD}
    for set_name, prefix in SET_PREFIXES.items():
        result: CheckResult = run_check(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        codes: set[str] = {code for _name, _line, code in automatic(result)}
        Assertion(bool(codes) and all(code.startswith(prefix) for code in codes), f"{set_name}: only {prefix} codes")


def JT_guides_combined_sets() -> None:
    """
        `pep8` plus `[rules] enable = python:pep257/*` reports both sets; the bare tool codes `D100` and `E302` are
        aliases that `[rules] disable` accepts.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {**PEP257_BAD, **PEP8_BAD}
    combined: CheckResult = run_check(files, "[rules]\nenable = python:pep257/*\n", addons=(ADDON,), languages=("python",))
    codes: set[str] = {code for _name, _line, code in automatic(combined)}
    Assertion({"PYPEP257-D100", "PYPEP257-D401", "PYPEP8-E302", "PYPEP8-E711"} <= codes, "both sets")
    aliased: CheckResult = run_check(files, "[rules]\nenable = python:pep257/*\ndisable = D100, E302\n", addons=(ADDON,), languages=("python",))
    remaining: set[str] = {code for _name, _line, code in automatic(aliased)}
    Assertion.eq(codes - remaining, {"PYPEP257-D100", "PYPEP8-E302"}, "aliases disable their rules only")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# End-to-end `jccs check` runs of each ruleset, alone and combined, on realistic projects.
JTT_PYTHON_RUNS_Guides: JarTest = JarTest()
JTT_PYTHON_RUNS_Guides.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Guides.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Guides))
