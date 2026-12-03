import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.errors.exceptions import RuleDefinitionError, UnknownSelectorError
from sources.rules.catalog import RuleCatalog, SelectedRule
from sources.rules.loader import load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


# Built-in catalog shared by the tests (loading is deterministic and read-only).
BUILTIN: RuleCatalog = RuleCatalog.load()


def JT_catalog_builtin_rules() -> None:
    """
        Every built-in rule file loads, with its Epitech reference as alias.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(len(BUILTIN.rules) >= 14, "built-in rules missing")
    Assertion(all(rule.builtin for rule in BUILTIN.rules.values()), "built-in rule not flagged")
    Assertion.eq(BUILTIN.get("C-F4").id, "functions/number_of_lines", "alias not resolved")
    Assertion("functions" in BUILTIN.categories, "category missing")


def JT_catalog_selectors() -> None:
    """
        Selectors resolve categories, wildcards, IDs, aliases and single checks.

        Returns
        ----------
        None
            Nothing.
    """
    functions = BUILTIN.resolve("functions")
    Assertion(SelectedRule("functions/number_of_lines") in functions, "category selector incomplete")
    Assertion.eq(BUILTIN.resolve("functions/*"), functions, "category wildcard differs from category")
    Assertion.eq(BUILTIN.resolve("C-C3"), (SelectedRule("control_structures/goto"),), "alias selector")
    Assertion.eq(BUILTIN.resolve("C-G8:leading"), (SelectedRule("global_scope/leading_trailing_lines", "leading"),), "check selector")
    Assertion.eq(len(BUILTIN.resolve("*")), len(BUILTIN.rules), "wildcard selector")


def JT_catalog_unknown_selector() -> None:
    """
        Unknown selectors and checks fail with suggestions.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(UnknownSelectorError, BUILTIN.resolve, "functions/number_of_line")
    if error is not None:
        Assertion("functions/number_of_lines" in (error.hint or ""), "no suggestion")
    expect_error(UnknownSelectorError, BUILTIN.resolve, "C-G8:nope")
    expect_error(UnknownSelectorError, BUILTIN.get, "nothing")


def JT_catalog_custom_rules() -> None:
    """
        Custom rules load from a directory; reusing a built-in rule name is forbidden.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "[rule]\nschema = 2\nid = {id}\nseverity = minor\n[check:x]\nkind = text_regex\npattern = TODO\n"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "team").mkdir()
        (root / "team" / "no_todo.ini").write_text(header.format(id="team/no_todo"), encoding="utf-8")
        catalog = RuleCatalog.load([root])
        Assertion(not catalog.get("team/no_todo").builtin, "custom rule flagged built-in")
        Assertion.eq(len(catalog.rules), len(BUILTIN.rules) + 1, "custom rule missing")
        (root / "team" / "goto.ini").write_text(header.format(id="team/goto"), encoding="utf-8")
        expect_error(RuleDefinitionError, RuleCatalog.load, [root])


def JT_catalog_duplicate_alias() -> None:
    """
        Two rules cannot share an alias.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "[rule]\nschema = 2\nid = demo/{name}\nseverity = minor\naliases = SAME\n[check:x]\nkind = text_regex\npattern = a\n"
    rules = [load_rule_text(text.format(name=name), "demo", name) for name in ("one", "two")]
    expect_error(RuleDefinitionError, RuleCatalog, rules)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/catalog.py.
JTT_JCCS_RULES_Catalog: JarTest = JarTest()
JTT_JCCS_RULES_Catalog.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Catalog.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Catalog))
