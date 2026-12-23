from collections.abc import Iterator
from contextlib import contextmanager
from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import AddonSet
from sources.addons.loader import load_addons, parse_requirements
from sources.configs.project import ProjectConfig, RuleSettings
from sources.engine.plan import build_plan, config_rulesets, skipped_packages
from sources.enums import Layer, SeverityLevel
from sources.errors.config import ProjectConfigError, UnknownSelectorError
from sources.rules.catalog import RuleCatalog
from sources.rules.rulesets import parse_ruleset_values
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


# Qualified ID of the rule of the `fakelang` ruleset of the fake addon.
ADDON_RULE: str = "fake:fakelang/lines/marker"

# Catalog of the built-in rules only (no addon loaded).
VANILLA: RuleCatalog = RuleCatalog.load()


@contextmanager
def _addon_catalog() -> Iterator[RuleCatalog]:
    """
        A catalog loaded with the fake addon and its `fakelang` ruleset (language `fake`).

        Returns
        ----------
        Iterator[RuleCatalog]
            The catalog.
    """
    with addon_sandbox() as sandbox:
        candidates = sandbox.candidates(sandbox.fake_with_rules())
        addons: AddonSet = load_addons(parse_requirements(["fake"]), candidates)
        yield RuleCatalog.load(addons=addons)


def _languages(catalog: RuleCatalog, config: ProjectConfig, languages: tuple[str, ...] | None) -> set[str]:
    """
        Languages of the active rules of a plan.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        languages : tuple[str, ...] | None
            Checked languages given to `build_plan`.

        Returns
        ----------
        set[str]
            The languages.
    """
    return {bound.rule.language for bound in build_plan(catalog, config, languages=languages).rules}


def JT_addon_plan_languages() -> None:
    """
        `build_plan(..., languages=)` binds only the rules of the checked languages; None binds every language and an
        empty tuple binds nothing.

        Returns
        ----------
        None
            Nothing.
    """
    config: ProjectConfig = ProjectConfig()
    Assertion.eq(_languages(VANILLA, config, None), {"c", "make"}, "every language")
    Assertion.eq(_languages(VANILLA, config, ("make",)), {"make"}, "make only")
    Assertion.eq(_languages(VANILLA, config, ("c",)), {"c"}, "c only")
    Assertion.eq(len(build_plan(VANILLA, config, languages=()).rules), 0, "no language")
    with _addon_catalog() as catalog:
        enabled: ProjectConfig = ProjectConfig(addons=("fake",), enable=(ADDON_RULE,))
        Assertion.eq(_languages(catalog, enabled, None), {"c", "make", "fake"}, "addon language")
        Assertion.eq(_languages(catalog, enabled, ("c",)), {"c"}, "addon language not checked")
        plan = build_plan(catalog, enabled, languages=("fake",))
        Assertion.eq([bound.rule.id for bound in plan.rules], [ADDON_RULE], "addon rule only")
        Assertion.eq([check.primitive.kind for check in plan.rules[0].checks], ["fake_lines", "line_metric"], "addon primitive bound by default")


def JT_addon_plan_language_layer() -> None:
    """
        `ActivePlan.language_layer` gives the highest layer of the rules of one language (the gate of
        `jccs/syntax-error`, plan 20 section 6.1): PROJECT for C with the default rules (cross-file checks), TEXT for
        Make, TEXT for the fake language whose rule reads lines, REPOSITORY for a language without rule or not checked.

        Returns
        ----------
        None
            Nothing.
    """
    vanilla = build_plan(VANILLA, ProjectConfig())
    Assertion.eq((vanilla.language_layer("c"), vanilla.language_layer("make"), vanilla.language_layer("fake")), (Layer.PROJECT, Layer.TEXT, Layer.REPOSITORY),
                 "vanilla layers")
    Assertion.eq(build_plan(VANILLA, ProjectConfig(), languages=("make",)).language_layer("c"), Layer.REPOSITORY, "unchecked language")
    with _addon_catalog() as catalog:
        plan = build_plan(catalog, ProjectConfig(addons=("fake",), enable=(ADDON_RULE,)), languages=("fake",))
        Assertion.eq((plan.language_layer("fake"), plan.layer), (Layer.TEXT, Layer.TEXT), "addon language")


def JT_addon_plan_language_selected() -> None:
    """
        A rule of an unchecked language stays out of the plan even when `--only` or `[rules] enable` selects it.

        Returns
        ----------
        None
            Nothing.
    """
    with _addon_catalog() as catalog:
        config: ProjectConfig = ProjectConfig(addons=("fake",), enable=(ADDON_RULE,))
        Assertion.eq(len(build_plan(catalog, config, only=("FL-L1",), languages=("c",)).rules), 0, "--only of an unchecked language")
        Assertion.eq([bound.rule.id for bound in build_plan(catalog, config, only=("FL-L1",)).rules], [ADDON_RULE], "--only")


def JT_addon_skipped_packages() -> None:
    """
        `skipped_packages` gives the addons the project enables (with or without a version constraint) that the
        catalog was not loaded with.

        Returns
        ----------
        None
            Nothing.
    """
    config: ProjectConfig = ProjectConfig(addons=("fake>=1.0", "ghost"))
    Assertion.eq(skipped_packages(VANILLA, config), frozenset({"fake", "ghost"}), "vanilla catalog")
    Assertion.eq(skipped_packages(VANILLA, ProjectConfig()), frozenset(), "no addon enabled")
    with _addon_catalog() as catalog:
        Assertion.eq(skipped_packages(catalog, config), frozenset({"ghost"}), "loaded addon")


def JT_addon_skipped_selectors() -> None:
    """
        Without the addon loaded, the qualified selectors (`[rules] enable`, `disable`, `[override:*]`) and the
        `[rule:<addon>:...]` sections of an enabled addon are ignored; those of an addon that is not enabled are
        still refused.

        Returns
        ----------
        None
            Nothing.
    """
    settings = MappingProxyType({ADDON_RULE: RuleSettings(ADDON_RULE, severity=SeverityLevel.MAJOR)})
    config: ProjectConfig = ProjectConfig(addons=("fake",), enable=(ADDON_RULE,), disable=("fake:fakelang/lines",), rules=settings)
    plan = build_plan(VANILLA, config)
    Assertion(all(bound.rule.package == "jccs" for bound in plan.rules), "an addon rule in a vanilla plan")
    expect_error(UnknownSelectorError, build_plan, VANILLA, ProjectConfig(enable=(ADDON_RULE,)), message="selector of an addon that is not enabled")
    expect_error(UnknownSelectorError, build_plan, VANILLA, ProjectConfig(rules=settings), message="section of an addon that is not enabled")
    with _addon_catalog() as catalog:
        bound = [item for item in build_plan(catalog, config).rules if item.rule.id == ADDON_RULE]
        Assertion.eq(len(bound), 0, "disable wins over enable with the addon loaded")
        bound = [item for item in build_plan(catalog, ProjectConfig(addons=("fake",), enable=(ADDON_RULE,), rules=settings)).rules if item.rule.id == ADDON_RULE]
        Assertion.eq([check.severity for check in bound[0].checks], [SeverityLevel.MAJOR] * 2, "[rule:fake:...] applies with the addon loaded")


def JT_addon_config_rulesets() -> None:
    """
        `config_rulesets` ignores `[rulesets]` entries of languages the catalog does not know (addon not loaded),
        and still refuses an unknown set of a known language.

        Returns
        ----------
        None
            Nothing.
    """
    selection = config_rulesets(VANILLA, ProjectConfig(rulesets=MappingProxyType({"fake": "fakelang", "c": "gnu"})))
    Assertion.eq((selection.sets["c"], "fake" in selection.sets), ("jccs:gnu", False), "unknown language ignored")
    error = expect_error(ProjectConfigError, config_rulesets, VANILLA, ProjectConfig(rulesets=MappingProxyType({"c": "bsd"})), message="unknown set accepted")
    Assertion(error is not None and "'bsd' for c in [rulesets]" in str(error), f"message: {error}")
    with _addon_catalog() as catalog:
        Assertion.eq(config_rulesets(catalog, ProjectConfig(rulesets=MappingProxyType({"fake": "fakelang"}))).sets["fake"], "fake:fakelang", "addon set")
        Assertion.eq(config_rulesets(catalog, ProjectConfig()).sets["fake"], "fake:fakelang", "default set of the addon language")
        expect_error(ProjectConfigError, config_rulesets, catalog, ProjectConfig(rulesets=MappingProxyType({"fake": "nope"})), message="unknown addon set accepted")


def JT_addon_parse_ruleset_values() -> None:
    """
        `parse_ruleset_values` accepts the languages of the registry (an addon language once loaded), by
        `<language>=<set>` or by bare set name, and lists them in the hint of an unknown language.

        Returns
        ----------
        None
            Nothing.
    """
    chosen, problems = parse_ruleset_values(VANILLA.rulesets, ["fake=fakelang"])
    Assertion.eq((chosen, problems), ({}, [("Unknown language 'fake' in ruleset 'fake=fakelang'.", "Expected one of: c, make. An addon language needs its addon in [addons] enable.")]), "vanilla registry")
    with _addon_catalog() as catalog:
        Assertion.eq(parse_ruleset_values(catalog.rulesets, ["fake=fakelang"]), ({"fake": "fake:fakelang"}, []), "language=set")
        Assertion.eq(parse_ruleset_values(catalog.rulesets, ["fakelang", "c=gnu"]), ({"fake": "fake:fakelang", "c": "jccs:gnu"}, []), "bare set")
        chosen, problems = parse_ruleset_values(catalog.rulesets, ["perl=x", "fake=nope"])
        Assertion.eq(chosen, {}, "nothing chosen")
        Assertion.eq(problems, [("Unknown language 'perl' in ruleset 'perl=x'.", "Expected one of: c, make, fake. An addon language needs its addon in [addons] enable."),
                                ("Unknown ruleset 'fake=nope'.", "Known rulesets of fake: fakelang.")], "problems")


def JT_addon_crash_names_the_addon() -> None:
    """
        A check of an addon rule that raises gives a `jccs/internal-error` diagnostic naming the addon distribution,
        its version and its issues page (plan 18, section 9.3); a vanilla rule names no addon.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.analysis.source import build_source_file
    from sources.engine.runner import _internal_error

    with _addon_catalog() as catalog:
        plan = build_plan(catalog, ProjectConfig(enable=(ADDON_RULE,)), languages=("c", "make", "fake"))
        bound = next(item for item in plan.rules if item.rule.id == ADDON_RULE)
        Assertion.eq((bound.addon, bound.addon_issues), ("fake 1.2.0", "https://example.org/fake/issues"), "bound rule names the addon")
        diagnostic = _internal_error(bound.checks[0], [build_source_file("a.fake", b"x\n")], RuntimeError("boom"), bound)
        Assertion.eq(diagnostic.message, f"check '{ADDON_RULE}:{bound.checks[0].check.id}' (addon fake 1.2.0) crashed: RuntimeError: boom; "
                                         "report it at https://example.org/fake/issues", "message")
        Assertion.eq(diagnostic.data["addon"], "fake 1.2.0", "data")
        vanilla = next(item for item in plan.rules if item.rule.package == "jccs")
        Assertion.eq(vanilla.addon, None, "vanilla rule")
        Assertion("addon" not in _internal_error(vanilla.checks[0], [], RuntimeError("x"), vanilla).message, "vanilla message")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the addon side of sources/engine/plan.py (checked languages, skipped addons, rulesets).
JTT_JCCS_ENGINE_AddonPlan: JarTest = JarTest()
JTT_JCCS_ENGINE_AddonPlan.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_AddonPlan.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_AddonPlan))
