from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.enums import Layer
from sources.errors.config import RuleDefinitionError
from sources.registries.registry import Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader, load_rule_text
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES, vanilla_primitive_registry
from sources.rules.primitives.tokens import TokenForbid
from tests.JT.helpers import expect_error, suite_exit_code


# Header of a custom Make rule (schema 4).
MAKE_HEADER: str = "[rule]\nschema = 4\nid = build/sample\nlanguage = make\nseverity = minor\n"

# Primitives of the TEXT and REPOSITORY layers a Make rule may use, with valid parameters.
TEXT_CHECKS: dict[str, str] = {
    "text_regex": "pattern = TODO\n",
    "line_metric": "max = 80\n",
}


class AnyLanguageTokens(TokenForbid):
    """
        A token primitive that claims every language, as an addon could declare it.
        (ABC -> Primitive -> TokenForbid -> AnyLanguageTokens)

        Attributes
        ----------
        languages : tuple[str, ...]
            Every language.
    """

    languages = ("*",)


def _load(text: str) -> RuleDefinition:
    """
        Load a rule text as `project:build/sample`.

        Parameters
        ----------
        text : str
            Rule file content.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    return load_rule_text(text, "build", "sample")


def _error(text: str, needle: str) -> None:
    """
        Assert that a rule text is refused with a message containing a text.

        Parameters
        ----------
        text : str
            Rule file content.
        needle : str
            Text expected in the message.

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load, text, message=f"rule accepted, expected '{needle}'")
    if error is not None:
        Assertion(needle in error.message, f"'{needle}' not in '{error.message}'")


def JT_primitive_languages_defaults() -> None:
    """
        Text and repository primitives accept every language; the primitives of the higher layers accept C only.

        Returns
        ----------
        None
            Nothing.
    """
    for kind, primitive in PRIMITIVES.items():
        expected: tuple[str, ...] = ("*",) if primitive.layer <= Layer.TEXT else ("c",)
        Assertion.eq(primitive.supported_languages(), expected, f"{kind}: invalid languages")
        Assertion(primitive.accepts_language("c"), f"{kind}: refuses c")
        Assertion.eq(primitive.accepts_language("make"), primitive.layer <= Layer.TEXT, f"{kind}: invalid make acceptance")
    Assertion(AnyLanguageTokens().accepts_language("make"), "declared languages ignored")


def JT_primitive_languages_text_accepted() -> None:
    """
        A Make rule may use the text primitives.

        Returns
        ----------
        None
            Nothing.
    """
    for kind, parameters in TEXT_CHECKS.items():
        rule: RuleDefinition = _load(MAKE_HEADER + f"[check:one]\nkind = {kind}\n{parameters}")
        Assertion.eq((rule.language, rule.checks[0].kind), ("make", kind), f"{kind} refused for make")


def JT_primitive_languages_refused() -> None:
    """
        A Make rule using a token or syntax primitive is refused; a primitive accepting every language but needing a
        layer the Make frontend does not provide is refused too.

        Returns
        ----------
        None
            Nothing.
    """
    _error(MAKE_HEADER + "[check:goto]\nkind = token_forbid\nvalues = goto\n", "Primitive jccs:token_forbid does not support language make")
    _error(MAKE_HEADER + "[check:width]\nkind = jccs:node_metric\nmax = 3\n", "does not support language make")
    registry: Registry[Primitive] = vanilla_primitive_registry()
    registry.register("demo", "any_tokens", AnyLanguageTokens(), origin="addon:demo")
    text: str = MAKE_HEADER + "[check:goto]\nkind = demo:any_tokens\nvalues = goto\n"
    reader: RuleFileReader = RuleFileReader(Path("build/sample.ini"), text, "build/sample.ini", primitives=registry.freeze())
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, reader.read, "build", "sample", False, message="TOKENS primitive accepted for make")
    Assertion(error is not None and "Language make provides TEXT only; demo:any_tokens needs TOKENS" in error.message, f"invalid layer message: {error}")


def JT_primitive_languages_safe_fix() -> None:
    """
        `fix = safe` on a Make rule is refused (no verifier for Make, LANG-09); `fix = unsafe` is accepted, and C
        keeps its safe fixes.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = {fix}\nfix.kind = strip_trailing_whitespace\n"
    _error(MAKE_HEADER + check.format(fix="safe"), "fix = safe, but language make has no fix verifier")
    Assertion.eq(_load(MAKE_HEADER + check.format(fix="unsafe")).checks[0].fix.value, "unsafe", "unsafe fix refused for make")
    c_rule: RuleDefinition = _load(MAKE_HEADER.replace("language = make\n", "") + check.format(fix="safe"))
    Assertion.eq((c_rule.language, c_rule.checks[0].fix.value), ("c", "safe"), "safe fix refused for c")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the language and layer checks of primitives at rule load (plan 21, section 4.3).
JTT_JCCS_RULES_PrimitiveLanguages: JarTest = JarTest()
JTT_JCCS_RULES_PrimitiveLanguages.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_PrimitiveLanguages.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_PrimitiveLanguages))
