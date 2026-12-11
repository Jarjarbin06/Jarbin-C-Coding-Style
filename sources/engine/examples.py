from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import RunResult, run_plan
from sources.enums import ExampleKind
from sources.fixers.engine import FixOutcome, fix_project
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import ExampleDefinition, RuleDefinition


# Rule ID of the diagnostics of a primitive that raised (isolated by the runner).
INTERNAL_ERROR_RULE: str = "jccs/internal-error"

# Rule ID of the diagnostics of a frontend that raised on an example file (plan 20, section 6.3).
ANALYSIS_ERROR_RULE: str = "jccs/analysis-error"

@dataclass(frozen=True, slots=True)
class ExampleResult:
    """
        Outcome of running one rule example (plan 03, section 5.5).
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Rule of the example.
        example_id : str
            Example identifier.
        kind : ExampleKind
            good or bad.
        expected : tuple[str, ...]
            Expected findings ("path:line:column:check"), sorted.
        actual : tuple[str, ...]
            Produced findings of the rule, sorted.
        problems : tuple[str, ...]
            Why the example failed (empty when it passed).
    """

    rule_id: str
    example_id: str
    kind: ExampleKind
    expected: tuple[str, ...]
    actual: tuple[str, ...]
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """
            Whether the example produced exactly what it expects.

            Returns
            ----------
            bool
                True on success.
        """
        return not self.problems


def _key(diagnostic: Diagnostic) -> str:
    """
        "path:line:column:check" of a diagnostic.

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The key.
    """
    location = diagnostic.location
    return f"{location.path}:{location.line}:{location.column}:{diagnostic.check_id}"


def _fix_problems(plan: ActivePlan, contents: dict[str, bytes], produced: list[Diagnostic], analysis: Mapping[str, Any] | None = None) -> list[str]:
    """
        Verify the fixes of an example (plan 07, section 6): when the rule finds something fixable, fixing the
        example must reach a fixpoint without any rejected fix (every fix is whitespace-only and has an effect),
        and fixing the fixed files again must change nothing (idempotence).

        Parameters
        ----------
        plan : ActivePlan
            Plan of the rule alone.
        contents : dict[str, bytes]
            Files of the example.
        produced : list[Diagnostic]
            Findings of the rule on the example.
        analysis : Mapping[str, Any] | None
            How the files are analysed (languages and settings of the addons), or None for vanilla.

        Returns
        ----------
        list[str]
            Problems found (empty when the fixes behave).
    """
    if not any(diagnostic.fix_kind and not diagnostic.review for diagnostic in produced):
        return []
    outcome: FixOutcome = fix_project(plan, contents, analysis=analysis)
    problems: list[str] = [
        f"fix {rejected.fix.kind} rejected at {_key(rejected.fix.diagnostic)}: {rejected.reason}"
        for file in outcome.files for rejected in file.rejected
    ]
    if not outcome.converged:
        problems.append(f"fixes did not converge in {outcome.passes} passes")
    again: FixOutcome = fix_project(plan, dict(outcome.contents), analysis=analysis)
    if any(file.changed for file in again.files):
        problems.append("fixing the fixed example changes it again")
    return problems


def run_example(rule: RuleDefinition, example: ExampleDefinition, addons: Any = None, rulesets: Any = None) -> ExampleResult:
    """
        Run one example: build an in-memory project from its files, run only this rule (default arguments,
        every check) and compare the findings with `expect`. With addons, the files are analysed with their languages
        and the default `[addon:<name>]` settings, and the rule uses their primitives and fixers.

        Parameters
        ----------
        rule : RuleDefinition
            The rule (loaded with the same addons).
        example : ExampleDefinition
            The example.
        addons : Any
            `AddonSet` of the rule's addon (None or empty: vanilla).
        rulesets : Any
            `RulesetRegistry` the rule may belong to (None: the built-in sets).

        Returns
        ----------
        ExampleResult
            The outcome.
    """
    contents: dict[str, bytes] = {file.path: file.content for file in example.files}
    analysis: Mapping[str, Any] | None = None
    if addons is not None and len(addons):
        settings: Mapping[str, Mapping[str, Any]] = MappingProxyType({
            addon.name: MappingProxyType({key.name: key.default for key in addon.manifest.config}) for addon in addons
        })
        analysis = MappingProxyType({"languages": addons.languages, "addon_settings": settings})
    project: ProjectContext = build_project_context(contents, **(analysis or {}))
    plan: ActivePlan = build_plan(RuleCatalog([rule], rulesets, custom_prefix="", addons=addons), ProjectConfig(), only=(rule.id,))
    result: RunResult = run_plan(plan, project)
    produced: list[Diagnostic] = [diagnostic for diagnostic in result.diagnostics if diagnostic.rule_id == rule.id]
    crashes: list[str] = [diagnostic.message for diagnostic in result.diagnostics if diagnostic.rule_id in (INTERNAL_ERROR_RULE, ANALYSIS_ERROR_RULE)]
    expected: Counter[str] = Counter(str(item) for item in example.expect)
    actual: Counter[str] = Counter(_key(diagnostic) for diagnostic in produced)
    problems: list[str] = list(crashes)
    problems.extend(f"missing {key}" for key in sorted((expected - actual).elements()))
    problems.extend(f"unexpected {key}" for key in sorted((actual - expected).elements()))
    if example.kind is ExampleKind.GOOD:
        problems.extend(f"good example reports a violation at {_key(diagnostic)}" for diagnostic in produced if not diagnostic.review)
    problems.extend(_fix_problems(plan, contents, produced, analysis))
    return ExampleResult(rule.id, example.id, example.kind, tuple(sorted(expected.elements())), tuple(sorted(actual.elements())), tuple(problems))


def run_rule_examples(rule: RuleDefinition, addons: Any = None, rulesets: Any = None) -> list[ExampleResult]:
    """
        Run every example of a rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        addons : Any
            `AddonSet` of the rule's addon (None: vanilla).
        rulesets : Any
            `RulesetRegistry` the rule may belong to (None: the built-in sets).

        Returns
        ----------
        list[ExampleResult]
            One result per example, in file order.
    """
    return [run_example(rule, example, addons, rulesets) for example in rule.examples]
