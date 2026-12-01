from collections import Counter
from dataclasses import dataclass

from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import RunResult, run_plan
from sources.enums import ExampleKind
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import ExampleDefinition, RuleDefinition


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


def run_example(rule: RuleDefinition, example: ExampleDefinition) -> ExampleResult:
    """
        Run one example: build an in-memory project from its files, run only this rule (default arguments,
        every check) and compare the findings with `expect`.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        example : ExampleDefinition
            The example.

        Returns
        ----------
        ExampleResult
            The outcome.
    """
    project: ProjectContext = build_project_context({file.path: file.content for file in example.files})
    plan: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
    result: RunResult = run_plan(plan, project)
    produced: list[Diagnostic] = [diagnostic for diagnostic in result.diagnostics if diagnostic.rule_id == rule.id]
    crashes: list[str] = [diagnostic.message for diagnostic in result.diagnostics if diagnostic.rule_id == "jccs/internal-error"]
    expected: Counter[str] = Counter(str(item) for item in example.expect)
    actual: Counter[str] = Counter(_key(diagnostic) for diagnostic in produced)
    problems: list[str] = list(crashes)
    problems.extend(f"missing {key}" for key in sorted((expected - actual).elements()))
    problems.extend(f"unexpected {key}" for key in sorted((actual - expected).elements()))
    if example.kind is ExampleKind.GOOD:
        problems.extend(f"good example reports a violation at {_key(diagnostic)}" for diagnostic in produced if not diagnostic.review)
    return ExampleResult(rule.id, example.id, example.kind, tuple(sorted(expected.elements())), tuple(sorted(actual.elements())), tuple(problems))


def run_rule_examples(rule: RuleDefinition) -> list[ExampleResult]:
    """
        Run every example of a rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        list[ExampleResult]
            One result per example, in file order.
    """
    return [run_example(rule, example) for example in rule.examples]
