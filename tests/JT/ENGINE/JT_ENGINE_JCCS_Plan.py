from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import PathOverride, ProjectConfig, RuleSettings
from sources.engine.plan import build_plan
from sources.enums import Layer, SeverityLevel
from sources.errors.config import BareRuleIdError, ProjectConfigError, UnknownSelectorError
from sources.errors.usage import UsageError
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


def _rule(name: str, extra: str = "", status: str = "preview", checks: str = "") -> RuleDefinition:
    """
        Small custom rule project:demo/<name> with two checks.

        Parameters
        ----------
        name : str
            Rule name.
        extra : str
            Extra `[rule]` keys.
        status : str
            Rule status (non-preview statuses get examples automatically).
        checks : str
            Replacement `[check:*]` sections.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    examples: str = ""
    if status != "preview":
        examples = "[example:g]\nkind = good\n[example:g:file:a.c]\ncode =\n    |x\n[example:b]\nkind = bad\nexpect = 1:1:one\n[example:b:file:a.c]\ncode =\n    |TODO\n"
    body: str = checks or "[check:one]\nkind = text_regex\npattern = TODO\n[check:two]\nkind = line_metric\nmax = @width\n"
    text: str = (
        f"[rule]\nschema = 2\nid = demo/{name}\nseverity = minor\nstatus = {status}\n{extra}"
        "[argument:width]\ntype = int\ndefault = 80\nmin = 1\n" + body + examples
    )
    return load_rule_text(text, "demo", name)


# Catalog of the tests: one stable rule, one preview rule, one deprecated rule with an alias.
CATALOG: RuleCatalog = RuleCatalog([
    _rule("stable", status="stable"),
    _rule("preview"),
    _rule("old", extra="aliases = OLD\n", status="deprecated"),
])


def _active(plan) -> list[str]:
    """
        IDs of the active rules of a plan.

        Parameters
        ----------
        plan : ActivePlan
            The plan.

        Returns
        ----------
        list[str]
            Rule IDs.
    """
    return [bound.rule.id for bound in plan.rules]


def JT_plan_default_selection() -> None:
    """
        By default every non-preview rule is active.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(CATALOG, ProjectConfig())
    Assertion.eq(_active(plan), ["project:demo/old", "project:demo/stable"], "invalid default selection")
    Assertion(plan.layer is Layer.TEXT, "invalid plan layer")


def JT_plan_enable_disable() -> None:
    """
        `[rules] enable/disable` and `[rule:<id>] enabled` change the selection; aliases work.

        Returns
        ----------
        None
            Nothing.
    """
    config = ProjectConfig(enable=("project:demo/preview",), disable=("OLD",))
    Assertion.eq(_active(build_plan(CATALOG, config)), ["project:demo/preview", "project:demo/stable"], "enable/disable ignored")
    forced = ProjectConfig(rules=MappingProxyType({"project:demo/stable": RuleSettings("project:demo/stable", enabled=False)}))
    Assertion.eq(_active(build_plan(CATALOG, forced)), ["project:demo/old"], "enabled = false ignored")


def JT_plan_only() -> None:
    """
        `only` replaces the selection; a check selector keeps only that check.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(CATALOG, ProjectConfig(disable=("project:demo/stable",)), only=("project:demo/stable:two", "project:demo/preview"))
    Assertion.eq(_active(plan), ["project:demo/preview", "project:demo/stable"], "only ignored")
    stable = next(bound for bound in plan.rules if bound.rule.id == "project:demo/stable")
    Assertion.eq([bound.check.id for bound in stable.checks], ["two"], "check selector ignored")
    expect_error(UnknownSelectorError, build_plan, CATALOG, ProjectConfig(), only=("project:demo/nothing",))
    error = expect_error(UsageError, build_plan, CATALOG, ProjectConfig(), only=("demo/stable",), message="bare ID accepted by only")
    if error is not None:
        Assertion("did you mean project:demo/stable?" in error.message, f"no suggestion in '{error.message}'")


def JT_plan_bare_ids_refused() -> None:
    """
        A bare 2.x ID (`<category>/<name>`) in the config is refused with the qualified ID as suggestion.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(BareRuleIdError, build_plan, CATALOG, ProjectConfig(disable=("demo/stable",)), message="bare ID accepted by disable")
    if error is not None:
        Assertion("'demo/stable' is not a rule ID in JCCS 3.0.0; did you mean project:demo/stable?" in error.message, f"invalid message '{error.message}'")
    expect_error(BareRuleIdError, build_plan, RuleCatalog.load(), ProjectConfig(enable=("functions/number_of_lines",)), message="bare built-in ID accepted")


def JT_plan_rulesets() -> None:
    """
        The default sets are epitech for C and make for Makefiles; `[rulesets] c = linux` switches the default
        selection and drops the make set (it follows `c=epitech`) unless `make = make` keeps it; a rule of another
        set selected by code joins the plan alone.

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = RuleCatalog.load()
    default = build_plan(catalog, ProjectConfig())
    Assertion.eq({bound.rule.ruleset for bound in default.rules}, {"epitech", "make"}, "default sets are not epitech and make")
    Assertion("jccs:epitech/functions/number_of_lines" in _active(default), "C-F4 not in the default plan")
    Assertion({"jccs:make/global_scope/file_header", "jccs:make/functions/number_of_columns"} <= set(_active(default)), "make rules not in the default plan")
    linux = build_plan(catalog, ProjectConfig(rulesets=MappingProxyType({"c": "linux"})))
    Assertion.eq(sorted(_active(linux)), sorted(rule.id for rule in catalog.rules.values() if rule.ruleset == "linux"), "[rulesets] c = linux ignored")
    Assertion({"jccs:linux/functions/line_length", "jccs:linux/global_scope/trailing_whitespace"} <= set(_active(linux)), "linux rules missing from the plan")
    with_make = build_plan(catalog, ProjectConfig(rulesets=MappingProxyType({"c": "linux", "make": "make"})))
    Assertion.eq({bound.rule.ruleset for bound in with_make.rules}, {"linux", "make"}, "[rulesets] make = make ignored")
    Assertion.eq(_active(build_plan(catalog, ProjectConfig(), only=("CLINUX-F1",))), ["jccs:linux/functions/line_length"], "code of another set not selected alone")


def JT_plan_check_disable() -> None:
    """
        A disabled check selector removes only that check.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(CATALOG, ProjectConfig(disable=("project:demo/stable:one",)))
    stable = next(bound for bound in plan.rules if bound.rule.id == "project:demo/stable")
    Assertion.eq([bound.check.id for bound in stable.checks], ["two"], "check not disabled")


def JT_plan_arguments_and_severity() -> None:
    """
        Config arguments and command-line overrides feed the check parameters; severities are overridden.

        Returns
        ----------
        None
            Nothing.
    """
    settings = RuleSettings(
        "project:demo/stable", severity=SeverityLevel.MAJOR,
        check_severity=MappingProxyType({"one": SeverityLevel.INFO}), arguments=MappingProxyType({"width": "100"}),
    )
    plan = build_plan(CATALOG, ProjectConfig(rules=MappingProxyType({"project:demo/stable": settings})))
    stable = next(bound for bound in plan.rules if bound.rule.id == "project:demo/stable")
    Assertion.eq(stable.arguments["width"], 100, "config argument ignored")
    Assertion.eq({bound.check.id: bound.severity for bound in stable.checks}, {"one": SeverityLevel.INFO, "two": SeverityLevel.MAJOR}, "invalid severities")
    Assertion.eq(stable.checks[1].parameters["max"], 100, "reference not bound to the config value")
    overridden = build_plan(CATALOG, ProjectConfig(), argument_overrides={"project:demo/stable": {"width": "60"}})
    Assertion.eq(next(bound for bound in overridden.rules if bound.rule.id == "project:demo/stable").arguments["width"], 60, "override ignored")


def JT_plan_invalid_settings() -> None:
    """
        Unknown arguments, invalid values, unknown checks and unknown rules are config errors.

        Returns
        ----------
        None
            Nothing.
    """
    def plan_with(settings: RuleSettings) -> object:
        """
            Build a plan with one rule setting.

            Parameters
            ----------
            settings : RuleSettings
                The setting.

            Returns
            ----------
            object
                The plan.
        """
        return build_plan(CATALOG, ProjectConfig(rules=MappingProxyType({settings.rule_id: settings})))

    expect_error(ProjectConfigError, plan_with, RuleSettings("project:demo/stable", arguments=MappingProxyType({"wdth": "1"})))
    expect_error(ProjectConfigError, plan_with, RuleSettings("project:demo/stable", arguments=MappingProxyType({"width": "0"})))
    expect_error(ProjectConfigError, plan_with, RuleSettings("project:demo/stable", check_enabled=MappingProxyType({"three": False})))
    expect_error(UnknownSelectorError, plan_with, RuleSettings("project:demo/missing"))


def JT_plan_relations() -> None:
    """
        Superseded rules are dropped, conflicting rules are refused, too-new rules are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    catalog = RuleCatalog([_rule("a", "supersedes = demo/b\n", "stable"), _rule("b", status="stable"), _rule("c", "requires_jccs = >=99\n", "stable")])
    plan = build_plan(catalog, ProjectConfig())
    Assertion.eq(_active(plan), ["project:demo/a"], "relations ignored")
    Assertion.eq(len(plan.warnings), 2, "missing warnings")
    conflicting = RuleCatalog([_rule("a", "conflicts_with = demo/b\n", "stable"), _rule("b", status="stable")])
    expect_error(ProjectConfigError, build_plan, conflicting, ProjectConfig())


def JT_plan_path_overrides() -> None:
    """
        Path overrides turn checks on or off for matching files; override-only rules are dormant.

        Returns
        ----------
        None
            Nothing.
    """
    config = ProjectConfig(overrides=(PathOverride("tests/**", disable=("project:demo/stable",)), PathOverride("tests/**", enable=("project:demo/preview",))))
    plan = build_plan(CATALOG, config)
    stable = next(bound for bound in plan.rules if bound.rule.id == "project:demo/stable").checks[0]
    Assertion(not plan.check_enabled_for(stable, "tests/a.c", True), "override did not disable")
    Assertion(plan.check_enabled_for(stable, "src/a.c", True), "override applied outside its glob")
    Assertion.eq([bound.rule.id for bound in plan.dormant], ["project:demo/preview"], "dormant rule missing")
    Assertion(plan.check_enabled_for(plan.dormant[0].checks[0], "tests/a.c", False), "override did not enable")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/plan.py.
JTT_JCCS_ENGINE_Plan: JarTest = JarTest()
JTT_JCCS_ENGINE_Plan.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Plan.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Plan))
