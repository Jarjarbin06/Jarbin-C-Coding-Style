import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import AddonSet
from sources.addons.loader import load_addons, parse_requirements
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError, RuleDefinitionError, UnknownSelectorError
from sources.rules.catalog import RuleCatalog, SelectedRule
from sources.rules.loader import load_rule_text
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


# Custom rule file of the catalog cache test (`project:demo/todo`).
CUSTOM_RULE: str = "[rule]\nschema = 2\nid = demo/todo\nseverity = minor\napplies_to = c\n[check:todo]\nkind = text_regex\npattern = TODO\n"

# Built-in catalog shared by the tests (loading is deterministic and read-only).
BUILTIN: RuleCatalog = RuleCatalog.load()


def JT_catalog_builtin_rules() -> None:
    """
        Every built-in rule file loads with its qualified ID, with its Epitech reference as alias.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(len(BUILTIN.rules) >= 14, "built-in rules missing")
    Assertion(all(rule.builtin for rule in BUILTIN.rules.values()), "built-in rule not flagged")
    Assertion.eq(BUILTIN.get("C-F4").id, "jccs:epitech/functions/number_of_lines", "alias not resolved")
    Assertion.eq(BUILTIN.get("jccs:epitech/functions/number_of_lines").code, "C-F4", "qualified ID not resolved")
    Assertion.eq(BUILTIN.get("CLINUX-F1").id, "jccs:linux/functions/line_length", "code of another set not resolved")
    Assertion("functions" in BUILTIN.categories, "category missing")


def JT_catalog_selectors() -> None:
    """
        Selectors resolve qualified groups, wildcards, qualified IDs, codes, code patterns and single checks. A code
        two languages share (`C-G1` of C files and of Makefiles) selects both rules; with a check, the rule that has it.

        Returns
        ----------
        None
            Nothing.
    """
    functions = BUILTIN.resolve("jccs:epitech/functions/*")
    Assertion(SelectedRule("jccs:epitech/functions/number_of_lines") in functions, "group selector incomplete")
    Assertion.eq(set(BUILTIN.resolve("jccs:epitech/functions")), set(functions), "group without wildcard differs")
    make_functions = BUILTIN.resolve("jccs:make/functions/*")
    Assertion.eq(make_functions, (SelectedRule("jccs:make/functions/number_of_columns"),), "make group selector")
    Assertion.eq(set(BUILTIN.resolve("C-F*")), set(functions) | set(make_functions), "code pattern differs from the groups of both languages")
    Assertion.eq(BUILTIN.resolve("C-C3"), (SelectedRule("jccs:epitech/control_structures/goto"),), "code selector")
    Assertion.eq(
        BUILTIN.resolve("C-G1"),
        (SelectedRule("jccs:epitech/global_scope/file_header"), SelectedRule("jccs:make/global_scope/file_header")), "code shared by two languages",
    )
    Assertion.eq(BUILTIN.resolve("C-G1:makefile_header"), (SelectedRule("jccs:make/global_scope/file_header", "makefile_header"),), "check of the make rule")
    Assertion.eq(BUILTIN.resolve("C-G1:c_header"), (SelectedRule("jccs:epitech/global_scope/file_header", "c_header"),), "check of the C rule")
    Assertion.eq(BUILTIN.resolve("C-G8:leading"), (SelectedRule("jccs:epitech/global_scope/leading_trailing_lines", "leading"),), "check selector")
    Assertion.eq(
        BUILTIN.resolve("jccs:epitech/global_scope/leading_trailing_lines:leading"),
        (SelectedRule("jccs:epitech/global_scope/leading_trailing_lines", "leading"),), "qualified check selector",
    )
    epitech: int = sum(1 for rule in BUILTIN.rules.values() if rule.ruleset == "epitech")
    make: int = sum(1 for rule in BUILTIN.rules.values() if rule.ruleset == "make")
    Assertion.eq(make, 2, "make set rules")
    Assertion.eq(len(BUILTIN.resolve("*")), epitech + make, "wildcard selects the default sets only")
    Assertion.eq(len(BUILTIN.resolve("jccs:epitech/*")), epitech, "set selector")
    linux: tuple[SelectedRule, ...] = tuple(SelectedRule(rule_id) for rule_id in sorted(rule.id for rule in BUILTIN.rules.values() if rule.ruleset == "linux"))
    Assertion(SelectedRule("jccs:linux/functions/line_length") in linux and SelectedRule("jccs:linux/global_scope/trailing_whitespace") in linux, "linux rules missing")
    Assertion.eq(BUILTIN.resolve("jccs:linux/*"), linux, "other set selector")


def JT_catalog_unknown_selector() -> None:
    """
        Unknown selectors and checks fail with suggestions; 2.x forms fail with their qualified form.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(UnknownSelectorError, BUILTIN.resolve, "jccs:epitech/functions/number_of_line")
    if error is not None:
        Assertion("jccs:epitech/functions/number_of_lines" in (error.hint or ""), "no suggestion")
    expect_error(UnknownSelectorError, BUILTIN.resolve, "C-G8:nope")
    expect_error(UnknownSelectorError, BUILTIN.get, "nothing")
    bare = expect_error(BareRuleIdError, BUILTIN.resolve, "functions/number_of_lines")
    if bare is not None:
        Assertion("did you mean jccs:epitech/functions/number_of_lines (C-F4)?" in error_message(bare), f"bare ID suggestion: {error_message(bare)!r}")
        Assertion("migrating-to-3.md" in (bare.hint or ""), "migration guide missing")
    category = expect_error(BareRuleIdError, BUILTIN.resolve, "functions")
    if category is not None:
        Assertion("jccs:epitech/functions/*" in error_message(category), f"bare category suggestion: {error_message(category)!r}")
    expect_error(BareRuleIdError, BUILTIN.get, "functions/number_of_lines")


def JT_catalog_custom_rules() -> None:
    """
        Custom rules load from a directory as `project:<category>/<name>`; a custom rule may reuse the name of a
        built-in rule (its ID differs); a code without the custom prefix is refused.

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
        Assertion(not catalog.get("project:team/no_todo").builtin, "custom rule flagged built-in")
        Assertion(catalog.get("project:team/no_todo").custom, "custom rule not custom")
        Assertion.eq(len(catalog.rules), len(BUILTIN.rules) + 1, "custom rule missing")
        Assertion(SelectedRule("project:team/no_todo") in catalog.resolve("*"), "custom rule not in *")
        Assertion.eq(catalog.resolve("project:*"), (SelectedRule("project:team/no_todo"),), "project selector")
        (root / "control_structures").mkdir()
        (root / "control_structures" / "goto.ini").write_text(header.format(id="control_structures/goto"), encoding="utf-8")
        Assertion("project:control_structures/goto" in RuleCatalog.load([root]).rules, "built-in name refused for a custom rule")
        (root / "team" / "coded.ini").write_text(header.format(id="team/coded").replace("severity", "code = TEAM-1\nseverity"), encoding="utf-8")
        expect_error(RuleDefinitionError, RuleCatalog.load, [root])
        Assertion("project:team/coded" in RuleCatalog.load([root], custom_prefix="TEAM-").rules, "custom prefix not applied")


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


def JT_catalog_addon_rules_kept() -> None:
    """
        A process that loads the catalog again (`jccs watch`, `jccs ui`) reuses the rules of unchanged addon rule
        files (plan 26, SPEED-05); an edited file, or another set of addons, loads its rule again.

        Returns
        ----------
        None
            Nothing.
    """
    rule_id: str = "fake:fakelang/lines/marker"
    with addon_sandbox() as sandbox:
        addons: AddonSet = load_addons(parse_requirements(["fake"]), sandbox.candidates(sandbox.fake_with_rules()))
        first: RuleCatalog = RuleCatalog.load(addons=addons)
        second: RuleCatalog = RuleCatalog.load(addons=addons)
        Assertion(second.rules[rule_id] is first.rules[rule_id], "unchanged addon rule loaded again")
        Assertion.eq(sorted(second.rules), sorted(first.rules), "different catalog")
        path: Path = Path(first.rules[rule_id].source)
        path.write_text(path.read_text(encoding="utf-8").replace("title = Marker", "title = Marker of fake files"), encoding="utf-8")
        edited: RuleCatalog = RuleCatalog.load(addons=addons)
        Assertion.eq(edited.rules[rule_id].title, "Marker of fake files", "edited addon rule not loaded again")
        other: AddonSet = load_addons(parse_requirements(["fake"]), sandbox.candidates(sandbox.fake_with_rules(version="1.3.0")))
        Assertion(RuleCatalog.load(addons=other).rules[rule_id] is not edited.rules[rule_id], "rule of another addon version reused")
        custom: Path = sandbox.root / "custom"
        (custom / "demo").mkdir(parents=True)
        (custom / "demo" / "todo.ini").write_text(CUSTOM_RULE, encoding="utf-8")
        Assertion(RuleCatalog.load([custom]).rules["project:demo/todo"] is not RuleCatalog.load([custom]).rules["project:demo/todo"], "custom rule kept")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/catalog.py.
JTT_JCCS_RULES_Catalog: JarTest = JarTest()
JTT_JCCS_RULES_Catalog.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Catalog.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Catalog))
