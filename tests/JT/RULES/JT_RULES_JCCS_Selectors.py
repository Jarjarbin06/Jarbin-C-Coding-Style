import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.errors.config import UnknownSelectorError
from sources.rules.catalog import RuleCatalog
from sources.rules.rulesets import RulesetSelection
from tests.JT.helpers import expect_error, suite_exit_code


# A custom rule for Makefiles (schema 4, `language = make`).
MAKE_RULE: str = (
    "[rule]\nschema = 4\nid = build/no_todo\nlanguage = make\nseverity = minor\nstatus = stable\n"
    "[check:todo]\nkind = text_regex\npattern = TODO\n"
    "[example:good_1]\nkind = good\n[example:good_1:file:Makefile]\ncode =\n    |all:\n"
    "[example:bad_1]\nkind = bad\nexpect = 1:3:todo\n[example:bad_1:file:Makefile]\ncode =\n    |# TODO\n"
)

# A custom rule for C files (schema 4, language by default).
C_RULE: str = (
    "[rule]\nschema = 4\nid = team/no_todo\nseverity = minor\nstatus = stable\n"
    "[check:todo]\nkind = text_regex\npattern = TODO\n"
    "[example:good_1]\nkind = good\n[example:good_1:file:a.c]\ncode =\n    |int x;\n"
    "[example:bad_1]\nkind = bad\nexpect = 1:4:todo\n[example:bad_1:file:a.c]\ncode =\n    |/* TODO */\n"
)


def _catalog() -> RuleCatalog:
    """
        The rules of every built-in set, with a custom C rule and a custom Make rule.

        Returns
        ----------
        RuleCatalog
            The catalog.
    """
    with tempfile.TemporaryDirectory() as directory:
        rules: Path = Path(directory) / "rules"
        for path, text in (("build/no_todo.ini", MAKE_RULE), ("team/no_todo.ini", C_RULE)):
            (rules / path).parent.mkdir(parents=True, exist_ok=True)
            (rules / path).write_text(text, encoding="utf-8")
        return RuleCatalog.load([rules])


def _ids(catalog: RuleCatalog, selector: str, selection: RulesetSelection | None = None) -> set[str]:
    """
        Rule IDs a selector selects.

        Parameters
        ----------
        catalog : RuleCatalog
            The catalog.
        selector : str
            The selector.
        selection : RulesetSelection | None
            Selected sets (None: the defaults).

        Returns
        ----------
        set[str]
            The IDs.
    """
    return {item.rule_id for item in catalog.resolve(selector, selection=selection)}


def _set_ids(catalog: RuleCatalog, *sets: str) -> set[str]:
    """
        IDs of the rules of some built-in sets.

        Parameters
        ----------
        catalog : RuleCatalog
            The catalog.
        *sets : str
            Set names.

        Returns
        ----------
        set[str]
            The IDs.
    """
    return {rule.id for rule in catalog.rules.values() if rule.package == "jccs" and rule.ruleset in sets}


def JT_selectors_package() -> None:
    """
        `jccs:*` selects the rules of the selected vanilla sets only (epitech and make by default, linux alone when
        chosen for C, plan 21 section 5.3); custom rules are not in it.

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = _catalog()
    Assertion.eq(_ids(catalog, "jccs:*"), _set_ids(catalog, "epitech", "make"), "jccs:* with the default sets")
    linux: RulesetSelection = catalog.selection({"c": "jccs:linux"})
    Assertion.eq(_ids(catalog, "jccs:*", linux), _set_ids(catalog, "linux"), "jccs:* with linux")
    Assertion.eq(_ids(catalog, "project:*"), {"project:build/no_todo", "project:team/no_todo"}, "project:*")


def JT_selectors_language() -> None:
    """
        `language:<name>` selects every selected rule of a language, whatever its package (REG-10).

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = _catalog()
    Assertion.eq(_ids(catalog, "language:make"), _set_ids(catalog, "make") | {"project:build/no_todo"}, "language:make")
    Assertion.eq(_ids(catalog, "language:c"), _set_ids(catalog, "epitech") | {"project:team/no_todo"}, "language:c")
    linux: RulesetSelection = catalog.selection({"c": "jccs:linux"})
    Assertion.eq(_ids(catalog, "language:c", linux), _set_ids(catalog, "linux") | {"project:team/no_todo"}, "language:c with linux")
    Assertion(_set_ids(catalog, "make") and not _ids(catalog, "language:make", linux) & _set_ids(catalog, "make"), "make set selected while C uses linux")


def JT_selectors_unselected_set() -> None:
    """
        `jccs:linux/*` adds the rules of a set that is not selected (plan 22, SET-09).

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = _catalog()
    Assertion.eq(_ids(catalog, "jccs:linux/*"), _set_ids(catalog, "linux"), "jccs:linux/*")
    Assertion(not _ids(catalog, "jccs:*") & _set_ids(catalog, "linux"), "jccs:* selects an unselected set")


def JT_selectors_unknown_language() -> None:
    """
        An unknown language selector is refused with a close language suggested.

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = _catalog()
    error: UnknownSelectorError | None = expect_error(UnknownSelectorError, catalog.resolve, "language:mak", message="language:mak accepted")
    Assertion(error is not None and "language:make" in str(error.hint or "") + str(error.message), f"no suggestion: {error}")
    expect_error(UnknownSelectorError, catalog.resolve, "language:python", message="language:python accepted")


def JT_selector_hint_never_repeats_itself() -> None:
    """
        An unknown selector is never suggested as its own correction (a selector of a ruleset that is not selected).

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownSelectorError = UnknownSelectorError("language:make", ["language:make"])
    Assertion(error.hint is None, f"hint repeats the selector: {error.hint}")
    error = UnknownSelectorError("C-F44", ["C-F4", "C-F5"])
    Assertion.eq(error.hint, "Did you mean 'C-F4' or 'C-F5'?", "other suggestions kept")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the selectors across packages and languages (plan 21, section 5.3).
JTT_JCCS_RULES_Selectors: JarTest = JarTest()
JTT_JCCS_RULES_Selectors.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Selectors.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Selectors))
