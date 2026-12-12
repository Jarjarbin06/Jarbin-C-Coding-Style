from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import PathOverride, ProjectConfig, RuleSettings
from sources.engine.plan import ActivePlan, CheckSelection, build_plan
from sources.enums import FileKind, Layer, SeverityLevel
from sources.utils.globs import match_glob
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


def _selection_plan() -> ActivePlan:
    """
        Plan of the selection tests: rule include/exclude globs, a C-only rule, single-check and whole-rule path
        overrides that later overrides undo, and a dormant rule enabled by an override.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    catalog: RuleCatalog = RuleCatalog([
        _rule("stable", status="stable"),
        _rule("preview"),
        _rule("sources", extra="applies_to = c\n", status="stable"),
    ])
    config: ProjectConfig = ProjectConfig(
        rules=MappingProxyType({
            "project:demo/stable": RuleSettings("project:demo/stable", include=("src/**", "tests/**", "*.h")),
            "project:demo/sources": RuleSettings("project:demo/sources", exclude=("src/gen/**",)),
        }),
        overrides=(
            PathOverride("src/**", disable=("project:demo/stable:two",)),
            PathOverride("tests/**", enable=("project:demo/preview",), disable=("project:demo/sources",)),
            PathOverride("tests/keep/**", enable=("project:demo/sources:one",), disable=("project:demo/preview:two",)),
            PathOverride("src/main.c", enable=("project:demo/stable",)),
        ),
    )
    return build_plan(catalog, config)


def _reference_indexes(plan: ActivePlan, path: str, kind: str) -> tuple[int, ...]:
    """
        Checks that run on a file, computed check by check as the runner did before plan 26 (file kind, rule
        include/exclude, then every matching override in order, later ones winning).

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        path : str
            Relative POSIX path.
        kind : str
            File kind of the file.

        Returns
        ----------
        tuple[int, ...]
            Indexes of the checks, active rules then dormant ones.
    """
    entries = [(rule, bound, active) for rules, active in ((plan.rules, True), (plan.dormant, False)) for rule in rules for bound in rule.checks]
    chosen: list[int] = []
    for index, (rule, bound, active) in enumerate(entries):
        if kind not in bound.file_kinds or not rule.accepts(path):
            continue
        state: bool = active
        names: set[tuple[str, str | None]] = {(rule.rule.id, None), (rule.rule.id, bound.check.id)}
        for override in plan.overrides:
            if not match_glob(path, override.glob):
                continue
            if names & {(item.rule_id, item.check_id) for item in override.enable}:
                state = True
            if names & {(item.rule_id, item.check_id) for item in override.disable}:
                state = False
        if state:
            chosen.append(index)
    return tuple(chosen)


# Files of the selection tests: (path, kind).
SELECTION_FILES: tuple[tuple[str, str], ...] = (
    ("src/a.c", FileKind.C), ("src/main.c", FileKind.C), ("src/gen/b.c", FileKind.C), ("tests/t.c", FileKind.C), ("tests/keep/k.c", FileKind.C),
    ("tests/keep/k.h", FileKind.H), ("inc/x.h", FileKind.H), ("x.h", FileKind.H), ("lib/c.c", FileKind.C), ("Makefile", FileKind.MAKE), ("notes.txt", "other"),
)


def JT_selection_same_as_reference() -> None:
    """
        `CheckSelection.indexes` gives, for every file, the checks of the check-by-check filter (kind, include/exclude,
        ordered overrides), in increasing order, and `check_enabled_for` agrees with it.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _selection_plan()
    selection: CheckSelection = CheckSelection(plan)
    Assertion.eq([rule.rule.id for rule in plan.dormant], ["project:demo/preview"], "dormant rule missing")
    Assertion.eq(len(selection.entries), 6, "entries are not every check")
    for path, kind in SELECTION_FILES:
        Assertion.eq(selection.indexes(path, kind), _reference_indexes(plan, path, kind), f"{path} selection differs")
        for index, (rule, bound, active) in enumerate(selection.entries):
            if kind in bound.file_kinds and rule.accepts(path):
                Assertion.eq(plan.check_enabled_for(bound, path, active), index in selection.indexes(path, kind), f"{path} {bound.check.id} enabled differs")
    ids = lambda path, kind: [f"{selection.entries[index][0].rule.id[13:]}:{selection.entries[index][1].check.id}" for index in selection.indexes(path, kind)]
    Assertion.eq(ids("src/a.c", FileKind.C), ["sources:one", "sources:two", "stable:one"], "single-check override")
    Assertion.eq(ids("src/main.c", FileKind.C), ["sources:one", "sources:two", "stable:one", "stable:two"], "later override did not win")
    Assertion.eq(ids("src/gen/b.c", FileKind.C), ["stable:one"], "exclude ignored")
    Assertion.eq(ids("tests/t.c", FileKind.C), ["stable:one", "stable:two", "preview:one", "preview:two"], "override on tests")
    Assertion.eq(ids("tests/keep/k.c", FileKind.C), ["sources:one", "stable:one", "stable:two", "preview:one"], "nested overrides")
    Assertion.eq((ids("x.h", FileKind.H), ids("inc/x.h", FileKind.H)), (["stable:one", "stable:two"], ["stable:one", "stable:two"]), "include of headers")
    Assertion.eq(ids("lib/c.c", FileKind.C), ["sources:one", "sources:two"], "include glob matched outside")
    Assertion.eq((ids("Makefile", FileKind.MAKE), ids("notes.txt", "other")), ([], []), "checks of another kind")


def JT_selection_memoised() -> None:
    """
        `CheckSelection.indexes` evaluates each (path, kind) once and returns the same tuple afterwards; another kind
        for the same path is computed apart; a plan without overrides selects by kind and globs only.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _selection_plan()
    selection: CheckSelection = CheckSelection(plan)
    first: tuple[int, ...] = selection.indexes("src/a.c", FileKind.C)
    Assertion(selection.indexes("src/a.c", FileKind.C) is first, "selection not memoised")
    Assertion.eq(selection.indexes("src/a.c", FileKind.H), _reference_indexes(plan, "src/a.c", FileKind.H), "kind not part of the key")
    Assertion(selection.indexes("src/a.c", FileKind.H) != first, "kinds share a result")
    plain: ActivePlan = build_plan(CATALOG, ProjectConfig())
    simple: CheckSelection = CheckSelection(plain)
    Assertion.eq(simple.indexes("a.c", FileKind.C), tuple(range(len(simple.entries))), "plan without overrides")
    Assertion.eq(simple.indexes("a.c", "unknown"), (), "unknown kind")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/plan.py.
JTT_JCCS_ENGINE_Plan: JarTest = JarTest()
JTT_JCCS_ENGINE_Plan.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Plan.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Plan))
