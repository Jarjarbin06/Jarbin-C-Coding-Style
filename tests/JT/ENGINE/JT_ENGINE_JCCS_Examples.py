from jarbin_toolkit_jartest import JarTest, Assertion

from sources.engine.examples import run_example, run_rule_examples
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from tests.JT.helpers import suite_exit_code


def JT_builtin_rule_examples() -> None:
    """
        Every example of every built-in rule produces exactly what it expects (plan 03, RULE-11).

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = RuleCatalog.load()
    for rule in catalog.rules.values():
        for result in run_rule_examples(rule):
            Assertion(result.passed, f"{rule.id}:{result.example_id}: " + "; ".join(result.problems))


def JT_example_detects_mismatch() -> None:
    """
        A wrong expectation and a violation in a good example are both reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "[rule]\nschema = 2\nid = demo/todo\nseverity = minor\n[check:todo]\nkind = text_regex\npattern = TODO\n"
        "[example:good_1]\nkind = good\n[example:good_1:file:a.c]\ncode =\n    |TODO\n"
        "[example:bad_1]\nkind = bad\nexpect = 2:1:todo\n[example:bad_1:file:a.c]\ncode =\n    |TODO\n"
    )
    rule = load_rule_text(text, "demo", "todo")
    good = run_example(rule, rule.examples[0])
    bad = run_example(rule, rule.examples[1])
    Assertion(not good.passed and not bad.passed, "mismatches not detected")
    Assertion.eq(bad.problems, ("missing a.c:2:1:todo", "unexpected a.c:1:1:todo"), "invalid problems")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/examples.py and of the built-in rule files.
JTT_JCCS_ENGINE_Examples: JarTest = JarTest()
JTT_JCCS_ENGINE_Examples.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Examples.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Examples))
