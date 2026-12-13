from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api._rulesets import addon_set

import sources.constants
from sources.constants import BUILTIN_PACKAGE, VANILLA_FIXER_LANGUAGES
from sources.errors.config import RuleDefinitionError
from sources.fixers.base import Fixer
from sources.fixers.names import FIXER_NAME_REGISTRY, VANILLA_FIXER_NAMES, vanilla_fixer_names
from sources.fixers.registry import FIXERS
from sources.languages.c.frontend import CFrontend
from sources.languages.frontend import Verifier
from sources.languages.kinds import VANILLA_KINDS, KindRegistry
from sources.languages.make.frontend import MakeFrontend
from sources.languages.registry import LanguageRegistry
from sources.registries.registry import Entry, Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader, load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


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
    Assertion(all(entry.package == BUILTIN_PACKAGE and entry.origin == "builtin" for entry in entries), "invalid package or origin")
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


class _NoVerifierMake(MakeFrontend):
    """
        Make frontend without its verifier, as before plan 28 C11: a language whose safe fixes nobody can prove.
        (MakeFrontend)
    """

    def verifier(self) -> Verifier | None:
        """
            No verifier.

            Returns
            ----------
            Verifier | None
                None.
        """
        return None


def _load_without_verifier(fix: str) -> RuleDefinition:
    """
        Load FIX_RULE for Make with the languages of `_NoVerifierMake`.

        Parameters
        ----------
        fix : str
            `fix` value.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    languages: LanguageRegistry = LanguageRegistry((CFrontend(), _NoVerifierMake()), KindRegistry(VANILLA_KINDS))
    text: str = FIX_RULE.format(kind="strip_trailing_whitespace", fix=fix, extra="language = make\n")
    return RuleFileReader(Path("team/trailing.ini"), text, "team/trailing.ini", languages=languages).read("team", "trailing", False, language="make")


def JT_fixer_safe_needs_verifier() -> None:
    """
        `fix = safe` needs a verifier for the language of the rule (LANG-09): refused for a language without one,
        accepted for C and for Make (`MakeVerifier`, plan 28 C11).

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load_without_verifier, "safe", message="safe fix accepted without a verifier")
    Assertion(error is not None and "language make has no fix verifier" in error.message, f"invalid message: {error}")
    Assertion.eq(_load_without_verifier("unsafe").checks[0].fix.value, "unsafe", "unsafe fix refused without a verifier")
    Assertion.eq(_load("strip_trailing_whitespace", "safe", "language = make\n").checks[0].fix.value, "safe", "safe fix refused for make")
    Assertion.eq(_load("strip_trailing_whitespace", "safe", "language = c\n").checks[0].fix.value, "safe", "safe fix refused for c")


def JT_fixer_languages_declared() -> None:
    """
        Every vanilla fixer declares its languages (REG-11), equal to VANILLA_FIXER_LANGUAGES that the loader reads:
        the text fixers fix every language, the layout and comment template fixers C only. The base `Fixer` declares none.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq({kind: fixer.languages for kind, fixer in FIXERS.items()}, dict(VANILLA_FIXER_LANGUAGES), "languages")
    Assertion.eq({kind for kind, languages in VANILLA_FIXER_LANGUAGES.items() if languages == ("c",)},
                 {"indent_directive", "fix_spacing", "place_braces", "separate_functions", "blank_after_declarations", "insert_function_comment",
                  "insert_variable_comment", "insert_file_header", "comment_conditional", "insert_kernel_doc", "split_statements", "reindent_line",
                  "indent_with_tabs", "close_token_gap", "column_one", "void_parameter_list", "split_declaration", "fix_braces", "prototype_form",
                  "kernel_alloc", "macro_body", "comment_sentences", "insert_include_guard", "rename_identifier", "break_before_operator",
                  "join_else_if", "join_continued_lines", "reflow_block_comment", "remove_modeline", "header_file_name",
                  "replace_escape_e", "bool_literals", "split_comma_statement", "kernel_macros", "add_static", "add_const", "move_export",
                  "hoist_condition_assignment", "hoist_declaration",
                  "place_form_feed", "ternary_to_if", "logic_to_if", "split_assignments", "move_declaration_up", "split_record_declaration",
                  "move_body_comment", "standard_keyword", "define_to_enum", "explicit_int", "gnu_message_text",
                  "include_instead_of_declaration", "warn_once", "join_string", "split_asm_template"}, "C-only fixers")
    Assertion.eq(Fixer.languages, (), "default languages")


def JT_fixer_languages_refused() -> None:
    """
        A check whose `fix.kind` names a fixer that does not accept the rule's language is refused at load: a C
        layout fixer on a Make rule, the demo fixer on a C rule; a text fixer is accepted on Make and on demo.

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load, "fix_spacing", "unsafe", "language = make\n", message="C fixer accepted for make")
    Assertion(error is not None and "Fixer jccs:fix_spacing does not support language make" in error.message and "Languages it supports: c." in str(error), f"invalid message: {error}")
    Assertion.eq(_load("strip_trailing_whitespace", "unsafe", "language = make\n").checks[0].fix_kind, "strip_trailing_whitespace", "text fixer refused for make")
    addons: Any = addon_set((DEMO,))
    text: str = FIX_RULE.format(kind="demo:squeeze_spaces", fix="safe", extra="")
    error = expect_error(RuleDefinitionError, load_rule_text, text, "team", "trailing", addons=addons, message="demo fixer accepted for c")
    Assertion(error is not None and "Fixer demo:squeeze_spaces does not support language c" in error.message, f"invalid message: {error}")
    demo: RuleDefinition = load_rule_text(FIX_RULE.format(kind="demo:squeeze_spaces", fix="safe", extra="language = demo\n"), "team", "trailing", addons=addons)
    Assertion.eq((demo.language, demo.checks[0].fix_kind), ("demo", "demo:squeeze_spaces"), "demo fixer refused for demo")
    stripped: RuleDefinition = load_rule_text(FIX_RULE.format(kind="strip_trailing_whitespace", fix="safe", extra="language = demo\n"), "team", "trailing", addons=addons)
    Assertion.eq(stripped.checks[0].fix.value, "safe", "safe text fixer refused for demo (it has a verifier)")


def JT_fixer_languages_of_addons() -> None:
    """
        `AddonSet.fixer_languages` holds the vanilla fixers and the addon fixers by qualified name: declared
        languages are kept, a fixer that declares none fixes the languages of its addon.

        Returns
        ----------
        None
            Nothing.
    """
    from tests.JT.API.fake_addon import addon_package

    languages: Any = addon_set((DEMO,)).fixer_languages
    Assertion.eq((languages["demo:squeeze_spaces"], languages["fix_spacing"]), (("demo",), ("c",)), "declared languages")
    with addon_package() as module:
        Assertion.eq(addon_set((module.ADDON,)).fixer_languages["fake:fake_fix"], ("fake",), "languages of the addon")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixer name registry and of fix.kind resolution (plan 21, sections 3 and 6).
JTT_JCCS_FIXERS_Registry: JarTest = JarTest()
JTT_JCCS_FIXERS_Registry.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Registry.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Registry))
