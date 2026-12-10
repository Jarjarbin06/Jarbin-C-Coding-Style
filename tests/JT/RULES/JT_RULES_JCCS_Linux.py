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
RULESET: str = "linux"

# Sample project written in the kernel style (tabs of 8, K&R braces), with known findings.
SAMPLE: dict[str, str] = {
    # Clean: a tab-indented function, every line under 80 columns.
    "drivers/clean.c": "static int add(int a, int b)\n{\n\treturn a + b;\n}\n",
    # Line 3: 83 columns once its tab is expanded to 8 (LNX-F1); line 4: a trailing tab (LNX-G1).
    "drivers/long.c": "int sum(void)\n{\n\treturn 1000000000 + 1000000000 + 1000000000 + 1000000000 + 1000000000 + 10;\n\treturn 0;\t\n}\n",
    # Line 1: trailing spaces after a declaration (LNX-G1).
    "include/demo.h": "int sum(void);  \n",
}

# Findings the sample gives with the `linux` set: (path, line, code).
EXPECTED: set[tuple[str, int, str]] = {
    ("drivers/long.c", 3, "LNX-F1"),
    ("drivers/long.c", 4, "LNX-G1"),
    ("include/demo.h", 1, "LNX-G1"),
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


def JT_linux_rules_identity() -> None:
    """
        Every rule of `linux` has a qualified ID, a `LNX-` code, a guide section (`[standard] ref`) and a rationale.

        Returns
        ----------
        None
            Nothing.
    """
    rules: list[RuleDefinition] = _rules()
    Assertion(len(rules) >= 2, "linux rules missing")
    for rule in rules:
        Assertion(rule.id.startswith("jccs:linux/") and rule.code.startswith("LNX-"), f"{rule.id}: identity {rule.code}")
        Assertion(rule.standard.ref != "" and rule.rationale.strip() != "", f"{rule.id}: guide section or rationale missing")
        Assertion(rule.builtin and not rule.custom and rule.language == "c", f"{rule.id}: flags")


def JT_linux_rule_examples() -> None:
    """
        Every example of every rule of `linux` gives exactly the findings it expects.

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


def JT_linux_sample_project() -> None:
    """
        The sample kernel-style project gives exactly the expected findings with `--ruleset linux`, and only rules of
        `linux` run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = _run(Path(directory), (RULESET,))
        found: set[tuple[str, int, str]] = {(item.location.path, item.location.line, item.code) for item in report.result.diagnostics}
        Assertion.eq(found, EXPECTED, "linux findings")
        Assertion.eq({bound.rule.ruleset for bound in report.plan.rules}, {RULESET}, "only linux rules run")
        default: CheckReport = _run(Path(directory), ())
        Assertion(not any(item.code.startswith("LNX-") for item in default.result.diagnostics), "linux findings with the default set")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `linux` ruleset (sources/rules/sets/linux/, plan 22, section 10).
JTT_JCCS_RULES_Linux: JarTest = JarTest()
JTT_JCCS_RULES_Linux.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Linux.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Linux))
