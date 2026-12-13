from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api._rulesets import addon_set
from sources.enums import Layer
from sources.errors.config import RuleDefinitionError
from sources.registries.registry import Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader, load_rule_text
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES, vanilla_primitive_registry
from sources.rules.primitives.tokens import TokenForbid
from tests.JT.helpers import expect_error, suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


# Vanilla primitives that accept every language whose frontend provides the layer they need (plan 21, section 4.2).
GENERIC_PRIMITIVES: frozenset[str] = frozenset({"manual_review", "token_forbid", "node_forbid", "node_metric", "naming"})

# Header of a custom rule of the test-only `demo` language (schema 5).
DEMO_HEADER: str = "[rule]\nschema = 5\nid = build/sample\nlanguage = demo\nseverity = minor\n"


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


def _demo(text: str) -> RuleDefinition:
    """
        Load a rule text of the `demo` language with the registries of the demo addon.

        Parameters
        ----------
        text : str
            Rule file content.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    return load_rule_text(text, "build", "sample", addons=addon_set((DEMO,)))


def _demo_error(text: str, needle: str) -> None:
    """
        Assert that a `demo` rule text is refused with a message (or hint) containing a text.

        Parameters
        ----------
        text : str
            Rule file content.
        needle : str
            Text expected in the error.

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _demo, text, message=f"rule accepted, expected '{needle}'")
    if error is not None:
        Assertion(needle in str(error), f"'{needle}' not in '{error}'")


def JT_primitive_languages_defaults() -> None:
    """
        Text and repository primitives and the generic primitives accept every language; the other primitives of the
        higher layers accept C only.

        Returns
        ----------
        None
            Nothing.
    """
    for kind, primitive in PRIMITIVES.items():
        generic: bool = primitive.layer <= Layer.TEXT or kind in GENERIC_PRIMITIVES
        Assertion.eq(primitive.supported_languages(), ("*",) if generic else ("c",), f"{kind}: invalid languages")
        Assertion(primitive.accepts_language("c"), f"{kind}: refuses c")
        Assertion.eq(primitive.accepts_language("make"), generic, f"{kind}: invalid make acceptance")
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
        A Make rule using a C-only primitive is refused; a generic primitive, or a primitive accepting every language,
        that needs a layer the Make frontend does not provide is refused too.

        Returns
        ----------
        None
            Nothing.
    """
    _error(MAKE_HEADER + "[check:goto]\nkind = token_forbid\nvalues = goto\n", "Language make provides TEXT only; jccs:token_forbid needs TOKENS")
    _error(MAKE_HEADER + "[check:width]\nkind = jccs:node_metric\nmeasure = lines\nmax = 3\n", "Language make provides TEXT only; jccs:node_metric needs SYNTAX")
    _error(MAKE_HEADER + "[check:space]\nkind = spacing\n", "Primitive jccs:spacing does not support language make")
    registry: Registry[Primitive] = vanilla_primitive_registry()
    registry.register("demo", "any_tokens", AnyLanguageTokens(), origin="addon:demo")
    text: str = MAKE_HEADER + "[check:goto]\nkind = demo:any_tokens\nvalues = goto\n"
    reader: RuleFileReader = RuleFileReader(Path("build/sample.ini"), text, "build/sample.ini", primitives=registry.freeze())
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, reader.read, "build", "sample", False, message="TOKENS primitive accepted for make")
    Assertion(error is not None and "Language make provides TEXT only; demo:any_tokens needs TOKENS" in error.message, f"invalid layer message: {error}")


def JT_primitive_languages_safe_fix() -> None:
    """
        `fix = safe` on a Make rule is accepted since Make has a verifier (plan 28, C11; a language without one is
        refused, LANG-09, `JT_fixer_safe_needs_verifier`); `fix = unsafe` is accepted, and C keeps its safe fixes.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = {fix}\nfix.kind = strip_trailing_whitespace\n"
    Assertion.eq(_load(MAKE_HEADER + check.format(fix="safe")).checks[0].fix.value, "safe", "safe fix refused for make")
    Assertion.eq(_load(MAKE_HEADER + check.format(fix="unsafe")).checks[0].fix.value, "unsafe", "unsafe fix refused for make")
    c_rule: RuleDefinition = _load(MAKE_HEADER.replace("language = make\n", "") + check.format(fix="safe"))
    Assertion.eq((c_rule.language, c_rule.checks[0].fix.value), ("c", "safe"), "safe fix refused for c")


def JT_primitive_languages_layer_per_target() -> None:
    """
        The layer a check needs depends on its target: `manual_review` on `file` (its default) and `naming` on
        `path_component` work on Make (TEXT only); a node target is not a target of Make, and `naming` on identifiers
        needs SYNTAX.

        Returns
        ----------
        None
            Nothing.
    """
    review: RuleDefinition = _load(MAKE_HEADER + "[check:ask]\nkind = manual_review\ntarget = file\ndetection = manual\nquestion = Clear?\n")
    Assertion.eq((review.language, review.checks[0].kind), ("make", "manual_review"), "manual_review file refused for make")
    names: RuleDefinition = _load(MAKE_HEADER + "[check:case]\nkind = naming\ntarget = path_component\ncase.file = [a-z]+\n")
    Assertion.eq(names.checks[0].kind, "naming", "naming path_component refused for make")
    _error(MAKE_HEADER + "[check:ask]\nkind = manual_review\ntarget = function_definition\ndetection = manual\n", "Invalid target 'function_definition'")
    Assertion.eq(_load(MAKE_HEADER + "[check:ask]\nkind = manual_review\ndetection = manual\n").checks[0].selection.target, None, "default target file refused")
    _error(MAKE_HEADER + "[check:case]\nkind = naming\ncase.function = [a-z]+\n", "jccs:naming needs SYNTAX")
    _error(MAKE_HEADER + "[check:ask]\nkind = text_regex\npattern = x\ndetection = manual\n", "Manual checks use kind = manual_review")


def JT_primitive_languages_vocabulary_accepted() -> None:
    """
        On an addon language, the generic primitives take the names of its vocabulary: common kinds aliased to its
        kinds (`identifier`, `loop`, `function_definition`) and its own kinds, as targets, `where.node`,
        `where.context` and kind parameters (stored as written).

        Returns
        ----------
        None
            Nothing.
    """
    tokens: RuleDefinition = _demo(DEMO_HEADER + "[check:goto]\nkind = token_forbid\nkinds = identifier, symbol\nvalues = goto\nwhere.not_context = string\n")
    Assertion.eq((tokens.language, tokens.checks[0].parameters["kinds"].value), ("demo", ("identifier", "symbol")), "token kinds")
    Assertion.eq(tokens.checks[0].selection.not_contexts, frozenset({"string"}), "contexts")
    review: RuleDefinition = _demo(DEMO_HEADER + "[check:ask]\nkind = manual_review\ntarget = function_definition\nwhere.context = function\ndetection = manual\n")
    Assertion.eq(review.checks[0].selection.target, "function_definition", "alias target")
    nodes: RuleDefinition = _demo(DEMO_HEADER + "[check:nested]\nkind = node_forbid\nnode = loop, param\npattern.ancestor = while_loop\npattern.fields = unknown_call=true\n")
    Assertion.eq(nodes.checks[0].parameters["node"].value, ("loop", "param"), "node kinds")
    metric: RuleDefinition = _demo(DEMO_HEADER + "[check:size]\nkind = node_metric\ntarget = function\nmeasure = count:loop\nmax = 1\nwhere.node = loop\n")
    Assertion.eq(metric.checks[0].selection.nodes, frozenset({"loop"}), "where.node")
    primitive: Primitive = PRIMITIVES["manual_review"]
    Assertion.eq(primitive.accepted_targets(DEMO.languages[0].frontend.resolve().vocabulary)[0], "file", "file target first")


def JT_primitive_languages_vocabulary_refused() -> None:
    """
        On an addon language, kinds, contexts, targets and measures that its vocabulary does not know are refused at
        load with the known names, and the C virtual fields of `node_forbid` are refused.

        Returns
        ----------
        None
            Nothing.
    """
    _demo_error(DEMO_HEADER + "[check:goto]\nkind = token_forbid\nkinds = keyword\n", "Invalid value 'keyword' for 'kinds'")
    _demo_error(DEMO_HEADER + "[check:goto]\nkind = token_forbid\nvalues = goto\nwhere.context = macro_body\n", "'macro_body' is not a context of language demo")
    _demo_error(DEMO_HEADER + "[check:ask]\nkind = manual_review\ntarget = class_definition\ndetection = manual\n", "Invalid target 'class_definition'")
    _demo_error(DEMO_HEADER + "[check:size]\nkind = node_metric\ntarget = function\nmeasure = lines\nmax = 3\nwhere.node = functon\n", "Did you mean 'function'?")
    _demo_error(DEMO_HEADER + "[check:size]\nkind = node_metric\ntarget = function\nmeasure = count:if\nmax = 1\n", "unknown node kind 'if' in measure 'count:if'")
    _demo_error(DEMO_HEADER + "[check:used]\nkind = node_forbid\nnode = statement\npattern.fields = value_used=false\n", "the virtual field 'value_used' exists for C only")
    _demo_error(DEMO_HEADER + "[check:space]\nkind = spacing\n", "Primitive jccs:spacing does not support language demo")
    _error(MAKE_HEADER.replace("language = make\n", "") + "[check:size]\nkind = node_metric\nmeasure = count:nope\nmax = 1\n", "unknown node kind 'nope' in measure 'count:nope'")


def JT_primitive_languages_where_filters_accepted() -> None:
    """
        `where.field.<name>` (values kept as written, fields sorted by name) and `where.min_lines` load for the generic
        node primitives, on an addon language and on C; a positional context of the vocabulary (`in_loop`) loads.

        Returns
        ----------
        None
            Nothing.
    """
    review: RuleDefinition = _demo(DEMO_HEADER + "[check:ask]\nkind = manual_review\ntarget = statement\ndetection = manual\n"
                                   "where.field.verb = call, print\nwhere.field.unknown_call = true\nwhere.min_lines = 2\nwhere.context = in_loop\n")
    selection: Any = review.checks[0].selection
    Assertion.eq(selection.fields, (("unknown_call", frozenset({"true"})), ("verb", frozenset({"call", "print"}))), "fields")
    Assertion.eq((selection.min_lines, selection.contexts), (2, frozenset({"in_loop"})), "min_lines and context")
    for kind, body in (("node_forbid", "node = statement\n"), ("node_metric", "target = function\nmeasure = lines\nmax = 3\n")):
        rule: RuleDefinition = _demo(DEMO_HEADER + f"[check:one]\nkind = {kind}\n{body}where.field.verb = none\nwhere.min_lines = 1\n")
        Assertion.eq((rule.checks[0].selection.fields, rule.checks[0].selection.min_lines), ((("verb", frozenset({"none"})),), 1), f"{kind} filters")
    c_rule: RuleDefinition = _load(MAKE_HEADER.replace("language = make\n", "").replace("schema = 4", "schema = 5") + "[check:ask]\nkind = manual_review\ntarget = function_definition\ndetection = manual\nwhere.field.return_type = int\n")
    Assertion.eq(c_rule.checks[0].selection.fields, (("return_type", frozenset({"int"})),), "C fields")
    Assertion.eq(_demo(DEMO_HEADER + "[check:ask]\nkind = manual_review\ndetection = manual\n").checks[0].selection.fields, (), "no filter")


def JT_primitive_languages_where_filters_refused() -> None:
    """
        An unknown `where.*` key, a field name that is not an identifier, a `min_lines` that is not a positive
        integer, a filter the primitive does not accept, and a context the vocabulary does not list (for
        `manual_review` too) are refused at load.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:ask]\nkind = manual_review\ntarget = statement\ndetection = manual\n"
    _demo_error(DEMO_HEADER + check + "where.fields.verb = call\n", "Unknown key 'where.fields.verb'")
    _demo_error(DEMO_HEADER + check + "where.min_line = 2\n", "Did you mean 'min_lines'?")
    _demo_error(DEMO_HEADER + check + "where.field.1st = x\n", "Invalid key 'where.field.1st': the field name must be an identifier")
    _demo_error(DEMO_HEADER + check + "where.field.a.b = x\n", "Invalid key 'where.field.a.b': the field name must be an identifier")
    _demo_error(DEMO_HEADER + check + "where.field = x\n", "Invalid key 'where.field': the field name must be an identifier")
    _demo_error(DEMO_HEADER + check + "where.min_lines = 0\n", "Invalid value for 'where.min_lines': expected a positive integer, not '0'")
    _demo_error(DEMO_HEADER + check + "where.min_lines = many\n", "expected a positive integer, not 'many'")
    _demo_error(DEMO_HEADER + "[check:goto]\nkind = token_forbid\nvalues = goto\nwhere.field.verb = call\n", "'where.field.verb' is not supported by token_forbid")
    _demo_error(DEMO_HEADER + "[check:goto]\nkind = token_forbid\nvalues = goto\nwhere.min_lines = 2\n", "'where.min_lines' is not supported by token_forbid")
    _demo_error(DEMO_HEADER + check + "where.context = in_loops\n", "'in_loops' is not a context of language demo")
    _demo_error(DEMO_HEADER + check + "where.not_context = condition\n", "'condition' is not a context of language demo")
    _error(MAKE_HEADER.replace("language = make\n", "") + "[check:ask]\nkind = manual_review\ntarget = function_definition\ndetection = manual\nwhere.context = in_loop\n", "Invalid value for 'where.context'")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the language and layer checks of primitives at rule load (plan 21, section 4.3).
JTT_JCCS_RULES_PrimitiveLanguages: JarTest = JarTest()
JTT_JCCS_RULES_PrimitiveLanguages.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_PrimitiveLanguages.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_PrimitiveLanguages))
