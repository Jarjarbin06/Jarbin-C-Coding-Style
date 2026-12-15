from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import preset_config


# Code of the line-length finding every case suppresses or not.
LINE_CODE: str = "PYPEP8-E501"

# Code of the line-length finding of the Google ruleset (80 columns).
GOOGLE_LINE_CODE: str = "PYGOOGLE-L1"

# Prefix of the internal codes of JCCS (`jccs/ignored-suppression`, `jccs/invalid-suppression`, ...).
INTERNAL_PREFIX: str = "jccs/"

# Internal code of a directive recognised and never honoured (plan 25, section 9.1).
IGNORED_CODE: str = "jccs/ignored-suppression"

# A code line of 97 characters: one PYPEP8-E501 finding under `python:pep8` (79 columns).
LONG: str = 'value = "' + "a" * 86 + '"'

# A code line of 101 characters that no exemption of PYGOOGLE-L1 covers (a long string constant is exempt).
LONG_SUM: str = "total = " + " + ".join(["first_value"] * 7) + "\n"

# Module docstring: the first code token of the test files.
DOCSTRING: str = '"""Suppression cases."""\n'


def _run(text: str, config: str | None = None) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """
        Check one Python file with the addon under `python:pep8` (or the given configuration).

        Parameters
        ----------
        text : str
            Content of `module.py`.
        config : str | None
            `.JCCS/jccs.ini` text (None: what the `python:pep8` preset gives).

        Returns
        ----------
        tuple[list[tuple[int, str]], list[tuple[int, str]]]
            (line, code) of the shown line-length findings and internal diagnostics, and (line, form) of the
            suppressed line-length findings, sorted.
    """
    result: CheckResult = run_check({"module.py": text}, preset_config("pep8") if config is None else config, addons=(ADDON,))
    shown: list[tuple[int, str]] = sorted((item.location.line, item.rule_id if item.rule_id.startswith(INTERNAL_PREFIX) else item.code)
                                          for item in result.diagnostics if item.code == LINE_CODE or item.rule_id.startswith(INTERNAL_PREFIX))
    suppressed: list[tuple[int, str]] = sorted((item.location.line, item.suppressed.form) for item in result.report.result.suppressed
                                               if item.suppressed is not None and item.code == LINE_CODE)
    return shown, suppressed


def JT_suppression_noqa_line() -> None:
    """
        `# noqa: E501` suppresses the line-length finding of its line through the alias E501; the rule code works too;
        codes separated by spaces are read as ruff reads them; a line without the comment is still reported.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run(DOCSTRING + f"{LONG}  # noqa: E501\n{LONG}  # NOQA:W291,PYPEP8-E501\n{LONG}  # noqa: W291 E501\n{LONG}\n")
    Assertion.eq(suppressed, [(2, "noqa"), (3, "noqa"), (4, "noqa")], "suppressed")
    Assertion.eq(shown, [(5, LINE_CODE)], "shown")


def JT_suppression_ruff_file() -> None:
    """
        `# ruff: noqa: E501` on its own line in the module header suppresses the code in the whole file; after the
        first code token it is not honoured and is reported as ignored.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run("# ruff: noqa: E501\n" + DOCSTRING + f"{LONG}\n{LONG}\n")
    Assertion.eq((shown, suppressed), ([], [(3, "noqa"), (4, "noqa")]), "header")
    shown, suppressed = _run(DOCSTRING + f"# ruff: noqa: E501\n{LONG}\n")
    Assertion.eq((shown, suppressed), ([(2, IGNORED_CODE), (3, LINE_CODE)], []), "after code")


def JT_suppression_pylint_forms() -> None:
    """
        pylint forms through the `names` table of the addon: `disable=` after code covers its line, `disable-next=`
        the very next line (by message ID), an own-line `disable=` in the module header the whole file; an own-line
        `disable=` after the first code token is reported as ignored.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run(DOCSTRING + f"{LONG}  # pylint: disable=line-too-long\n# pylint: disable-next=C0301\n{LONG}\n{LONG}\n")
    Assertion.eq(suppressed, [(2, "pylint"), (4, "pylint")], "line and next line suppressed")
    Assertion.eq(shown, [(5, LINE_CODE)], "line and next line shown")
    shown, suppressed = _run("# pylint: disable=line-too-long\n" + DOCSTRING + f"{LONG}\n{LONG}\n")
    Assertion.eq((shown, suppressed), ([], [(3, "pylint"), (4, "pylint")]), "header")
    shown, suppressed = _run(DOCSTRING + f"# pylint: disable=line-too-long\n{LONG}\n")
    Assertion.eq((shown, suppressed), ([(2, IGNORED_CODE), (3, LINE_CODE)], []), "own line after code")


def JT_suppression_pylint_each_ruleset() -> None:
    """
        A pylint name maps to the rule of each ruleset that checks its statement: under `python:google`,
        `disable-next=C0301` suppresses `PYGOOGLE-L1`, while `# noqa: E501` names no Google rule and is silent. A
        line ending with a pylint disable comment is exempt from `PYGOOGLE-L1` anyway (Google 3.2), not suppressed.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({"module.py": DOCSTRING + f"{LONG_SUM[:-1]}  # pylint: disable=line-too-long\n# pylint: disable-next=C0301\n{LONG_SUM}"
                                                   f"{LONG_SUM[:-1]}  # noqa: E501\n"},
                                    preset_config("google"), addons=(ADDON,))
    suppressed: list[tuple[int, str]] = sorted((item.location.line, item.suppressed.form) for item in result.report.result.suppressed
                                               if item.suppressed is not None and item.code == GOOGLE_LINE_CODE)
    shown: list[int] = sorted(item.location.line for item in result.diagnostics if item.code == GOOGLE_LINE_CODE)
    Assertion.eq((suppressed, shown), ([(4, "pylint")], [5]), "google line length")


def JT_suppression_bare_forms() -> None:
    """
        Blanket forms are recognised and never honoured: bare `# noqa`, `# flake8: noqa`, bare `# ruff: noqa`,
        `# pylint: disable=all`, a category letter and `# pylint: skip-file` each give `jccs/ignored-suppression`.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run("# flake8: noqa\n# ruff: noqa\n# pylint: skip-file\n" + DOCSTRING
                             + f"{LONG}  # noqa\n{LONG}  # pylint: disable=all\n{LONG}  # pylint: disable=line-too-long,C\n")
    Assertion.eq(suppressed, [], "a blanket form suppressed a finding")
    Assertion.eq(shown, [(1, IGNORED_CODE), (2, IGNORED_CODE), (3, IGNORED_CODE), (5, LINE_CODE), (5, IGNORED_CODE), (6, LINE_CODE),
                         (6, IGNORED_CODE), (7, LINE_CODE), (7, IGNORED_CODE)], "shown")


def JT_suppression_foreign_and_unread() -> None:
    """
        A name no rule maps (`# noqa: F401`, `# pylint: disable=unused-import`) belongs to the other tool and is skipped
        silently; `# type: ignore` and `# pylint: enable=` are never read.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run(DOCSTRING + f"{LONG}  # noqa: F401\n{LONG}  # pylint: disable=unused-import\n{LONG}  # type: ignore\n"
                             f"{LONG}  # pylint: enable=line-too-long\n")
    Assertion.eq(suppressed, [], "suppressed")
    Assertion.eq(shown, [(2, LINE_CODE), (3, LINE_CODE), (4, LINE_CODE), (5, LINE_CODE)], "shown")


def JT_suppression_jccs_form() -> None:
    """
        The JCCS form works in Python files with a reason, next to the native forms.

        Returns
        ----------
        None
            Nothing.
    """
    shown, suppressed = _run(DOCSTRING + f"{LONG}  # jccs: ignore[PYPEP8-E501] -- url\n{LONG}  # type: ignore  # jccs: ignore[E501] -- url\n")
    Assertion.eq((shown, suppressed), ([], [(2, "jccs"), (3, "jccs")]), "jccs form")


def JT_suppression_native_none() -> None:
    """
        `[suppressions] native = none` makes the native comments plain comments: nothing suppressed, no bare form
        reported; `native = pylint` keeps the pylint forms only; the JCCS form still works.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = DOCSTRING + f"{LONG}  # noqa: E501\n{LONG}  # noqa\n{LONG}  # pylint: disable=line-too-long\n{LONG}  # jccs: ignore[E501] -- url\n"
    none: str = preset_config("pep8").replace("native = all", "native = none")
    shown, suppressed = _run(text, none)
    Assertion.eq((shown, suppressed), ([(2, LINE_CODE), (3, LINE_CODE), (4, LINE_CODE)], [(5, "jccs")]), "native = none")
    shown, suppressed = _run(text, preset_config("pep8").replace("native = all", "native = pylint"))
    Assertion.eq((shown, suppressed), ([(2, LINE_CODE), (3, LINE_CODE)], [(4, "pylint"), (5, "jccs")]), "native = pylint")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Inline suppression in Python files: the JCCS form and the native forms of flake8, ruff and pylint (plan 25, 6.3).
JTT_PYTHON_RUNS_Suppression: JarTest = JarTest()
JTT_PYTHON_RUNS_Suppression.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Suppression.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Suppression))
