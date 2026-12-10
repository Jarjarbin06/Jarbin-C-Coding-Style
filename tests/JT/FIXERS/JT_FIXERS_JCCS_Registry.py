from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

import sources.constants
from sources.errors.config import RuleDefinitionError
from sources.fixers.names import FIXER_NAME_REGISTRY, VANILLA_FIXER_NAMES, vanilla_fixer_names
from sources.fixers.registry import FIXERS
from sources.registries.registry import VANILLA_PACKAGE, Entry, Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader, load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


# A custom rule whose check fixes trailing whitespace with the fixer written as `{kind}` and the applicability `{fix}`.
FIX_RULE: str = (
    "[rule]\nschema = 4\nid = team/trailing\nseverity = minor\n{extra}"
    "[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = {fix}\nfix.kind = {kind}\n"
)


def _load(kind: str, fix: str = "safe", extra: str = "") -> RuleDefinition:
    """
        Load FIX_RULE.

        Parameters
        ----------
        kind : str
            `fix.kind` as written.
        fix : str
            `fix` value.
        extra : str
            Lines added to `[rule]`.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    return load_rule_text(FIX_RULE.format(kind=kind, fix=fix, extra=extra), "team", "trailing")


def JT_fixer_names_registry() -> None:
    """
        The fixer names are the fixers, once each, under `jccs`; the frozen registry and FIXERS agree.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(set(VANILLA_FIXER_NAMES), set(FIXERS), "fixer names and FIXERS differ")
    Assertion.eq(len(VANILLA_FIXER_NAMES), len(set(VANILLA_FIXER_NAMES)), "a fixer name is listed twice")
    entries: list[Entry[str]] = list(FIXER_NAME_REGISTRY.items())
    Assertion.eq([entry.name for entry in entries], list(VANILLA_FIXER_NAMES), "registry and names differ")
    Assertion(all(entry.package == VANILLA_PACKAGE and entry.origin == "builtin" for entry in entries), "invalid package or origin")
    Assertion(FIXER_NAME_REGISTRY.frozen and not vanilla_fixer_names().frozen, "invalid freeze state")


def JT_fixer_kinds_constant_removed() -> None:
    """
        `FIX_KINDS` is gone from `sources/constants.py` (REG-05): fixer names come from the registry.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(not hasattr(sources.constants, "FIX_KINDS"), "FIX_KINDS still defined in constants")


def JT_fixer_qualified_fix_kind() -> None:
    """
        `fix.kind` accepts the qualified vanilla name (stored bare) and an addon fixer (stored qualified); an unknown
        qualified name is refused with a suggestion.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_load("jccs:strip_trailing_whitespace").checks[0].fix_kind, "strip_trailing_whitespace", "qualified vanilla fixer")
    Assertion.eq(_load("strip_trailing_whitespace").checks[0].fix_kind, "strip_trailing_whitespace", "bare vanilla fixer")
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load, "jccs:strip_trailing_whitespaces", message="unknown fixer accepted")
    Assertion(error is not None and "Did you mean 'strip_trailing_whitespace'?" in str(error), f"no suggestion: {error}")
    expect_error(RuleDefinitionError, _load, "demo:strip", message="fixer of an addon that is not loaded accepted")
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("demo", "strip", "strip", origin="addon:demo")
    text: str = FIX_RULE.format(kind="demo:strip", fix="unsafe", extra="")
    rule: RuleDefinition = RuleFileReader(Path("team/trailing.ini"), text, "team/trailing.ini", fixers=fixers.freeze()).read("team", "trailing", False)
    Assertion.eq(rule.checks[0].fix_kind, "demo:strip", "addon fixer not stored qualified")


def JT_fixer_safe_needs_verifier() -> None:
    """
        `fix = safe` needs a verifier for the language of the rule: refused for Make, accepted for C (LANG-09).

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load, "strip_trailing_whitespace", "safe", "language = make\n", message="safe fix accepted for make")
    Assertion(error is not None and "language make has no fix verifier" in error.message, f"invalid message: {error}")
    Assertion.eq(_load("strip_trailing_whitespace", "unsafe", "language = make\n").checks[0].fix.value, "unsafe", "unsafe fix refused for make")
    Assertion.eq(_load("strip_trailing_whitespace", "safe", "language = c\n").checks[0].fix.value, "safe", "safe fix refused for c")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixer name registry and of fix.kind resolution (plan 21, sections 3 and 6).
JTT_JCCS_FIXERS_Registry: JarTest = JarTest()
JTT_JCCS_FIXERS_Registry.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Registry.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Registry))
