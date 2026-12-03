from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import PathOverride, ProjectConfig, RuleSettings
from sources.engine.plan import build_plan
from sources.enums import Layer, SeverityLevel
from sources.errors.exceptions import ProjectConfigError, UnknownSelectorError
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


def _rule(name: str, extra: str = "", status: str = "preview", checks: str = "") -> RuleDefinition:
    """
        Small rule demo/<name> with two checks.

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
    Assertion.eq(_active(plan), ["demo/old", "demo/stable"], "invalid default selection")
    Assertion(plan.layer is Layer.TEXT, "invalid plan layer")


def JT_plan_enable_disable() -> None:
    """
        `[rules] enable/disable` and `[rule:<id>] enabled` change the selection; aliases work.

        Returns
        ----------
        None
            Nothing.
    """
    config = ProjectConfig(enable=("demo/preview",), disable=("OLD",))
    Assertion.eq(_active(build_plan(CATALOG, config)), ["demo/preview", "demo/stable"], "enable/disable ignored")
    forced = ProjectConfig(rules=MappingProxyType({"demo/stable": RuleSettings("demo/stable", enabled=False)}))
    Assertion.eq(_active(build_plan(CATALOG, forced)), ["demo/old"], "enabled = false ignored")


def JT_plan_only() -> None:
    """
        `only` replaces the selection; a check selector keeps only that check.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(CATALOG, ProjectConfig(disable=("demo/stable",)), only=("demo/stable:two", "demo/preview"))
    Assertion.eq(_active(plan), ["demo/preview", "demo/stable"], "only ignored")
    stable = next(bound for bound in plan.rules if bound.rule.id == "demo/stable")
    Assertion.eq([bound.check.id for bound in stable.checks], ["two"], "check selector ignored")
    expect_error(UnknownSelectorError, build_plan, CATALOG, ProjectConfig(), only=("demo/nothing",))


def JT_plan_check_disable() -> None:
    """
        A disabled check selector removes only that check.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(CATALOG, ProjectConfig(disable=("demo/stable:one",)))
    stable = next(bound for bound in plan.rules if bound.rule.id == "demo/stable")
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
        "demo/stable", severity=SeverityLevel.MAJOR,
        check_severity=MappingProxyType({"one": SeverityLevel.INFO}), arguments=MappingProxyType({"width": "100"}),
    )
    plan = build_plan(CATALOG, ProjectConfig(rules=MappingProxyType({"demo/stable": settings})))
    stable = next(bound for bound in plan.rules if bound.rule.id == "demo/stable")
    Assertion.eq(stable.arguments["width"], 100, "config argument ignored")
    Assertion.eq({bound.check.id: bound.severity for bound in stable.checks}, {"one": SeverityLevel.INFO, "two": SeverityLevel.MAJOR}, "invalid severities")
    Assertion.eq(stable.checks[1].parameters["max"], 100, "reference not bound to the config value")
    overridden = build_plan(CATALOG, ProjectConfig(), argument_overrides={"demo/stable": {"width": "60"}})
    Assertion.eq(next(bound for bound in overridden.rules if bound.rule.id == "demo/stable").arguments["width"], 60, "override ignored")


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

    expect_error(ProjectConfigError, plan_with, RuleSettings("demo/stable", arguments=MappingProxyType({"wdth": "1"})))
    expect_error(ProjectConfigError, plan_with, RuleSettings("demo/stable", arguments=MappingProxyType({"width": "0"})))
    expect_error(ProjectConfigError, plan_with, RuleSettings("demo/stable", check_enabled=MappingProxyType({"three": False})))
    expect_error(UnknownSelectorError, plan_with, RuleSettings("demo/missing"))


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
    Assertion.eq(_active(plan), ["demo/a"], "relations ignored")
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
    config = ProjectConfig(overrides=(PathOverride("tests/**", disable=("demo/stable",)), PathOverride("tests/**", enable=("demo/preview",))))
    plan = build_plan(CATALOG, config)
    stable = next(bound for bound in plan.rules if bound.rule.id == "demo/stable").checks[0]
    Assertion(not plan.check_enabled_for(stable, "tests/a.c", True), "override did not disable")
    Assertion(plan.check_enabled_for(stable, "src/a.c", True), "override applied outside its glob")
    Assertion.eq([bound.rule.id for bound in plan.dormant], ["demo/preview"], "dormant rule missing")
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
