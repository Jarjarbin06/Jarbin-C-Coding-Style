from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from sources.addons.addon_set import AddonSet
from sources.engine.examples import ExampleResult, run_example, run_rule_examples
from sources.rules.definition import ExampleDefinition, RuleDefinition
from sources.rules.rulesets import RulesetRegistry


def default_settings(addons: AddonSet) -> Mapping[str, Mapping[str, Any]]:
    """
        `[addon:<name>]` values of a project that sets none: the default of every config key of every addon.

        Parameters
        ----------
        addons : AddonSet
            The addons.

        Returns
        ----------
        Mapping[str, Mapping[str, Any]]
            Values by addon name, then key.
    """
    return MappingProxyType({addon.name: MappingProxyType({key.name: key.default for key in addon.manifest.config}) for addon in addons})



def run_addon_example(rule: RuleDefinition, example: ExampleDefinition, addons: AddonSet, rulesets: RulesetRegistry | None = None) -> ExampleResult:
    """
        Run one example of a rule with the registries of some addons (`sources.engine.examples.run_example`).

        Parameters
        ----------
        rule : RuleDefinition
            The rule (loaded with the same addons).
        example : ExampleDefinition
            The example.
        addons : AddonSet
            The addons.
        rulesets : RulesetRegistry | None
            Rulesets the rule may belong to (None: the built-in sets).

        Returns
        ----------
        ExampleResult
            The outcome.
    """
    return run_example(rule, example, addons, rulesets)


def run_addon_rule_examples(rule: RuleDefinition, addons: AddonSet, rulesets: RulesetRegistry | None = None) -> list[ExampleResult]:
    """
        Run every example of a rule with the registries of some addons.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        addons : AddonSet
            The addons.
        rulesets : RulesetRegistry | None
            Rulesets the rule may belong to.

        Returns
        ----------
        list[ExampleResult]
            One result per example, in file order.
    """
    return run_rule_examples(rule, addons, rulesets)
