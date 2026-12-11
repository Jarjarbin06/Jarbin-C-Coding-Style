from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import GLOB_STRENGTH
from sources.errors.base import error_message
from sources.errors.config import RuleDefinitionError
from sources.languages.c.frontend import CFrontend
from sources.languages.kinds import VANILLA_KIND_REGISTRY, VANILLA_KINDS, Claim, KindRegistry, KindSpec
from sources.languages.make.frontend import MakeFrontend
from sources.languages.registry import VANILLA_LANGUAGES, LanguageRegistry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


# Kind of a test-only addon language `py` (Python sources).
PY_SOURCE: KindSpec = KindSpec("py:source", "py", "source", (Claim("*.py", GLOB_STRENGTH),), package="other")

# A custom rule (schema 4) with an `{applies_to}` line and a `{where}` line in its check.
RULE: str = (
    "[rule]\nschema = 4\nid = demo/sample\ntitle = Sample\nseverity = minor\nstatus = preview\n{applies_to}"
    "[check:todo]\nkind = text_regex\n{where}pattern = TODO\nmessage = TODO left\n"
)


def _rule(applies_to: str = "", where: str = "", language: str = "c", custom: bool = False) -> RuleDefinition:
    """
        Load the sample rule with an `applies_to` value and a `where.file_kind` value, as a rule of the set
        `jccs:demo` of a language, or as a custom rule (whose language comes from its `applies_to`).

        Parameters
        ----------
        applies_to : str
            Value of `applies_to` ("" leaves the key out).
        where : str
            Value of `where.file_kind` ("" leaves the key out).
        language : str
            Language of the set (ignored for a custom rule).
        custom : bool
            Load it as the custom rule `project:demo/sample`.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    text: str = RULE.format(applies_to=f"applies_to = {applies_to}\n" if applies_to else "", where=f"where.file_kind = {where}\n" if where else "")
    if custom:
        return load_rule_text(text, "demo", "sample")
    return load_rule_text(text, "demo", "sample", package="jccs", ruleset="demo", language=language)


# ---------------------------------------------------------------------------
# Kind registry
# ---------------------------------------------------------------------------

def JT_vanilla_kinds() -> None:
    """
        The vanilla registry holds the 2.2.0 kinds `c`, `h` (language c) and `make` (language make), in that order, with
        their qualified forms `c:source`, `c:header` and `make:makefile`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(list(VANILLA_KIND_REGISTRY.kinds), ["c", "h", "make"], "vanilla kinds")
    Assertion.eq([spec.qualified for spec in VANILLA_KINDS], ["c:source", "c:header", "make:makefile"], "qualified forms")
    Assertion.eq(VANILLA_KIND_REGISTRY.languages, ("c", "make"), "languages")
    Assertion.eq((VANILLA_KIND_REGISTRY.language_of("h"), VANILLA_KIND_REGISTRY.language_of("make")), ("c", "make"), "language of a kind")
    Assertion.eq((VANILLA_KIND_REGISTRY.language_of("other"), VANILLA_KIND_REGISTRY.language_of("nope")), ("", ""), "language of other and of an unknown kind")
    Assertion.eq(VANILLA_KIND_REGISTRY.of_language("c"), frozenset({"c", "h"}), "kinds of c")
    Assertion.eq(VANILLA_KIND_REGISTRY.of_language("perl"), frozenset(), "kinds of an unknown language")
    Assertion.eq((VANILLA_KIND_REGISTRY.first_kind("c"), VANILLA_KIND_REGISTRY.first_kind("make"), VANILLA_KIND_REGISTRY.first_kind("perl")), ("c", "make", None), "first kind")
    Assertion.eq(set(VANILLA_KIND_REGISTRY.names()), {"c", "h", "make", "c:source", "c:header", "make:makefile", "other", "any"}, "names for hints")
    Assertion(all(spec.package == "jccs" for spec in VANILLA_KINDS), "vanilla kinds not registered by jccs")


def JT_resolve_names() -> None:
    """
        `resolve` accepts the aliases `c`/`h`/`make`/`other`, the qualified kinds, a language (`py`), `<language>:*`
        and `any`; aliases win over a language name (`c` stays the C sources); unknown names give None.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, frozenset[str] | None] = {
        "c": frozenset({"c"}),
        "h": frozenset({"h"}),
        "make": frozenset({"make"}),
        "other": frozenset({"other"}),
        " c ": frozenset({"c"}),
        "c:source": frozenset({"c"}),
        "c:header": frozenset({"h"}),
        "make:makefile": frozenset({"make"}),
        "c:*": frozenset({"c", "h"}),
        "make:*": frozenset({"make"}),
        "any": frozenset({"c", "h", "make", "other"}),
        "nope": None,
        "c:nope": None,
        "python": None,
        "other:*": None,
        "*": None,
        "": None,
    }
    for name, expected in cases.items():
        Assertion.eq(VANILLA_KIND_REGISTRY.resolve(name), expected, f"resolve {name!r}")
    addon: KindRegistry = KindRegistry((*VANILLA_KINDS, PY_SOURCE))
    Assertion.eq(addon.languages, ("c", "make", "py"), "addon language registered last")
    for name in ("py", "py:*", "py:source"):
        Assertion.eq(addon.resolve(name), frozenset({"py:source"}), f"addon {name!r}")
    Assertion.eq(addon.resolve("any"), frozenset({"c", "h", "make", "py:source", "other"}), "any with an addon")
    Assertion.eq(addon.first_kind("py"), "py:source", "first kind of the addon")


def JT_registry_refusals() -> None:
    """
        A kind registered twice (same identifier or same qualified form) is refused; a language registry needs one
        frontend per language of its kinds and refuses two frontends of one language.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(ValueError, KindRegistry, (*VANILLA_KINDS, VANILLA_KINDS[0]))
    if error is not None:
        Assertion.eq(str(error), "File kind 'c:source' is registered twice.", "same identifier")
    expect_error(ValueError, KindRegistry, (*VANILLA_KINDS, KindSpec("cc", "c", "source", ())), message="same qualified form accepted")
    error = expect_error(ValueError, LanguageRegistry, (CFrontend(),), VANILLA_KIND_REGISTRY)
    if error is not None:
        Assertion.eq(str(error), "No frontend for language(s): make.", "missing frontend")
    error = expect_error(ValueError, LanguageRegistry, (CFrontend(), MakeFrontend(), CFrontend()), VANILLA_KIND_REGISTRY)
    if error is not None:
        Assertion.eq(str(error), "Language 'c' is registered twice.", "frontend twice")
    Assertion.eq(VANILLA_LANGUAGES.languages, ("c", "make"), "vanilla languages")
    Assertion(isinstance(VANILLA_LANGUAGES.frontend("c"), CFrontend) and isinstance(VANILLA_LANGUAGES.frontend("make"), MakeFrontend), "vanilla frontends")
    Assertion.eq((VANILLA_LANGUAGES.frontend(""), VANILLA_LANGUAGES.frontend("perl")), (None, None), "no frontend for other files")
    Assertion(VANILLA_LANGUAGES.kinds is VANILLA_KIND_REGISTRY, "vanilla kinds of the vanilla languages")


# ---------------------------------------------------------------------------
# applies_to and where.file_kind
# ---------------------------------------------------------------------------

def JT_applies_to_values() -> None:
    """
        `applies_to` of a C rule defaults to `c, h` and of a Make rule to `make`; it accepts the aliases, the
        qualified kinds, `c:*`, `other` and `any` (every kind, Makefiles included, as in 2.2.0).

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, frozenset[str]] = {
        "": frozenset({"c", "h"}),
        "c": frozenset({"c"}),
        "h": frozenset({"h"}),
        "c, h": frozenset({"c", "h"}),
        "c:source": frozenset({"c"}),
        "c:header, other": frozenset({"h", "other"}),
        "c:*": frozenset({"c", "h"}),
        "other": frozenset({"other"}),
        "any": frozenset({"c", "h", "make", "other"}),
    }
    for value, expected in cases.items():
        Assertion.eq(_rule(value).applies_to, expected, f"applies_to = {value!r}")
    Assertion.eq(_rule(language="make").applies_to, frozenset({"make"}), "default of a Make rule")
    Assertion.eq(_rule("make:*", language="make").applies_to, frozenset({"make"}), "make:* of a Make rule")
    Assertion.eq(_rule(where="h").checks[0].selection.file_kinds, frozenset({"h"}), "where.file_kind")
    Assertion.eq(_rule(where="c:header").checks[0].selection.file_kinds, frozenset({"h"}), "qualified where.file_kind")


def JT_applies_to_refusals() -> None:
    """
        `applies_to` and `where.file_kind` of a rule of a set refuse an unknown kind (with the kinds of the rule's
        language in the hint) and a kind of another language (`make` in a C rule, `c` in a Make rule).

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(RuleDefinitionError, _rule, "nope")
    if error is not None:
        Assertion.eq((error_message(error), error.hint), ("demo/sample.ini:7: Unknown file kind 'nope' in applies_to.", "Expected c, h, other or any."), "unknown kind")
    error = expect_error(RuleDefinitionError, _rule, "nope", language="make")
    if error is not None:
        Assertion.eq(error.hint, "Expected make, other or any.", "unknown kind of a Make rule")
    hint: str = "A rule checks the files of its own language: put it in a ruleset of that language."
    error = expect_error(RuleDefinitionError, _rule, "c, h, make")
    if error is not None:
        Assertion.eq((error_message(error), error.hint), ("demo/sample.ini:7: File kind 'make' in applies_to belongs to language make, not c.", hint), "make in a C rule")
    error = expect_error(RuleDefinitionError, _rule, "make:makefile")
    if error is not None:
        Assertion("belongs to language make, not c" in error_message(error), f"qualified make kind: {error_message(error)!r}")
    error = expect_error(RuleDefinitionError, _rule, "c", language="make")
    if error is not None:
        Assertion.eq(error_message(error), "demo/sample.ini:7: File kind 'c' in applies_to belongs to language c, not make.", "c in a Make rule")
    error = expect_error(RuleDefinitionError, _rule, where="make")
    if error is not None:
        Assertion.eq(error_message(error), "demo/sample.ini:9: File kind 'make' in where.file_kind belongs to language make, not c.", "make in where.file_kind")


def JT_custom_rule_language() -> None:
    """
        A custom rule takes the one language its `applies_to` names: `make` (a 2.2.0 rule for Makefiles) makes it a
        Make rule, `c, h`, `other`, `any` or no `applies_to` a C rule; naming C and Make kinds together is refused.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[str, frozenset[str]]] = {
        "": ("c", frozenset({"c", "h"})),
        "c, h": ("c", frozenset({"c", "h"})),
        "h, other": ("c", frozenset({"h", "other"})),
        "other": ("c", frozenset({"other"})),
        "any": ("c", frozenset({"c", "h", "make", "other"})),
        "make": ("make", frozenset({"make"})),
        "make:makefile, other": ("make", frozenset({"make", "other"})),
    }
    for value, (language, kinds) in cases.items():
        rule: RuleDefinition = _rule(value, custom=True)
        Assertion.eq((rule.id, rule.language, rule.applies_to), ("project:demo/sample", language, kinds), f"custom applies_to = {value!r}")
    Assertion.eq(_rule("make", where="make", custom=True).checks[0].selection.file_kinds, frozenset({"make"}), "where.file_kind of a custom Make rule")
    for value in ("c, h, make", "h, make:*"):
        error = expect_error(RuleDefinitionError, _rule, value, custom=True)
        if error is not None:
            Assertion.eq((error_message(error), error.hint), ("demo/sample.ini:7: applies_to names files of several languages (c, make).",
                                                              "A rule checks one language: split it into one rule per language."), f"custom applies_to = {value!r}")
    error = expect_error(RuleDefinitionError, _rule, "make", where="c", custom=True)
    if error is not None:
        Assertion.eq(error_message(error), "demo/sample.ini:10: File kind 'c' in where.file_kind belongs to language c, not make.", "C kind in a custom Make rule")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/languages/kinds.py and registry.py, and of the kind names in rule files (plan 20, section 3.1).
JTT_JCCS_LANG_Kinds: JarTest = JarTest()
JTT_JCCS_LANG_Kinds.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Kinds.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Kinds))
