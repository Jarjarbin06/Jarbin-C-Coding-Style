import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.examples import run_rule_examples
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from tests.JT.helpers import suite_exit_code


# Set tested by this group.
RULESET: str = "gnu"

# Sample project written in the GNU style (2-space indentation, braces on their own line), with known findings.
SAMPLE: dict[str, str] = {
    # Clean: GNU layout, line 5 exactly 79 columns.
    "src/clean.c": (
        "int\nadd (int a, int b)\n{\n  return a + b;\n"
        "  /* " + "x" * 71 + " */\n}\n"
    ),
    # Line 4: 80 columns (GNU-F1, max 79); the trailing spaces of line 5 are no GNU finding.
    "src/long.c": "int\nsum (void)\n{\n  return 1000000000 + 1000000000 + 1000000000 + 1000000000 + 1000000000 + 10000;\n  return 0;  \n}\n",
}

# Findings the sample gives with the `gnu` set: (path, line, code).
EXPECTED: set[tuple[str, int, str]] = {
    ("src/long.c", 4, "GNU-F1"),
}


def _rules() -> list[RuleDefinition]:
    """
        Rules of the set.

        Returns
        ----------
        list[RuleDefinition]
            The rules, by ID.
    """
    return [rule for rule in RuleCatalog.load().rules.values() if rule.ruleset == RULESET]


def _run(directory: Path, rulesets: tuple[str, ...]) -> CheckReport:
    """
        Write the sample project and check it.

        Parameters
        ----------
        directory : Path
            Project root (created).
        rulesets : tuple[str, ...]
            `--ruleset` values.

        Returns
        ----------
        CheckReport
            The run.
    """
    for path, text in SAMPLE.items():
        (directory / path).parent.mkdir(parents=True, exist_ok=True)
        (directory / path).write_text(text, encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir(exist_ok=True)
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\ncache = false\nhistory = false\n", encoding="utf-8")
    return check_project(directory, CheckOptions(rulesets=rulesets))


def JT_gnu_rules_identity() -> None:
    """
        Every rule of `gnu` has a qualified ID, a `GNU-` code, a guide section (`[standard] ref`) and a rationale.

        Returns
        ----------
        None
            Nothing.
    """
    rules: list[RuleDefinition] = _rules()
    Assertion(len(rules) >= 1, "gnu rules missing")
    for rule in rules:
        Assertion(rule.id.startswith("jccs:gnu/") and rule.code.startswith("GNU-"), f"{rule.id}: identity {rule.code}")
        Assertion(rule.standard.ref != "" and rule.rationale.strip() != "", f"{rule.id}: guide section or rationale missing")
        Assertion(rule.builtin and not rule.custom and rule.language == "c", f"{rule.id}: flags")


def JT_gnu_rule_examples() -> None:
    """
        Every example of every rule of `gnu` gives exactly the findings it expects.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        results = run_rule_examples(rule)
        Assertion(results, f"{rule.id}: no example")
        for result in results:
            Assertion(result.passed, f"{rule.id}:{result.example_id}: " + "; ".join(result.problems))


def JT_gnu_sample_project() -> None:
    """
        The sample GNU-style project gives exactly the expected findings with `--ruleset gnu`, and only rules of
        `gnu` run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = _run(Path(directory), (RULESET,))
        found: set[tuple[str, int, str]] = {(item.location.path, item.location.line, item.code) for item in report.result.diagnostics}
        Assertion.eq(found, EXPECTED, "gnu findings")
        Assertion.eq({bound.rule.ruleset for bound in report.plan.rules}, {RULESET}, "only gnu rules run")
        default: CheckReport = _run(Path(directory), ())
        Assertion(not any(item.code.startswith("GNU-") for item in default.result.diagnostics), "gnu findings with the default set")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `gnu` ruleset (sources/rules/sets/gnu/, plan 22, section 10).
JTT_JCCS_RULES_Gnu: JarTest = JarTest()
JTT_JCCS_RULES_Gnu.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Gnu.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Gnu))
