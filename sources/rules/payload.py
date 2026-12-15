import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sources.constants import RULE_JSON_SCHEMA_VERSION
from sources.enums import ArgumentType
from sources.rules.arguments import ArgumentSpec, TemplateValue
from sources.rules.definition import RuleDefinition
from sources.rules.suppressible import Suppressibility, rule_suppressibility


@dataclass(frozen=True, slots=True)
class RuleState:
    """
        A rule as seen from the current project: definition, activity and configured values.
        (dataclass)

        Attributes
        ----------
        rule : RuleDefinition
            The rule.
        active : bool
            Whether `check` runs it in this project.
        configured : Mapping[str, str]
            Raw values set for it in the project config (`[rule:<id>]`), by key.
        selected : bool
            Whether the rule belongs to a selected ruleset (or is a custom rule in scope); a rule of another set
            runs only when named (plan 22, SET-09).
        suppressibility : Suppressibility | None
            Whether inline directives may suppress it in this project (plan 25, section 9.3); None: from the rule
            alone (`rule_suppressibility`, no project tightening).
    """

    rule: RuleDefinition
    active: bool
    configured: Mapping[str, str]
    selected: bool = True
    suppressibility: Suppressibility | None = None

    def suppression(self) -> Suppressibility:
        """
            Whether inline directives may suppress the rule.

            Returns
            ----------
            Suppressibility
                The project answer when set, else the answer of the rule alone.
        """
        return self.suppressibility if self.suppressibility is not None else rule_suppressibility(self.rule)


def argument_text(spec: ArgumentSpec, value: Any) -> str:
    """
        Value of an argument as written in an INI file.

        Parameters
        ----------
        spec : ArgumentSpec
            Its specification.
        value : Any
            The typed value.

        Returns
        ----------
        str
            The text.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, frozenset):
        return ", ".join(sorted(value))
    if isinstance(value, tuple):
        return ", ".join(str(item) for item in value)
    if isinstance(value, TemplateValue):
        return "\\n".join(value.lines)
    if spec.type is ArgumentType.REGEX and value is not None:
        return value.pattern
    return "" if value is None else str(value)


def rule_object(state: RuleState, detailed: bool) -> dict[str, Any]:
    """
        JSON object of a rule.

        Parameters
        ----------
        state : RuleState
            The rule and its project state.
        detailed : bool
            Whether checks, examples and texts are included (`--show`).

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    rule: RuleDefinition = state.rule
    arguments: list[dict[str, Any]] = [
        {
            "name": name,
            "type": spec.type.value,
            "default": argument_text(spec, spec.default),
            "value": state.configured.get(name, argument_text(spec, spec.default)),
            "description": spec.description,
        }
        for name, spec in rule.arguments.items()
    ]
    item: dict[str, Any] = {
        "id": rule.id,
        "package": rule.package,
        "ruleset": rule.ruleset,
        "language": rule.language,
        "category": rule.category,
        "name": rule.name,
        "code": rule.code,
        "title": rule.title,
        "severity": rule.severity.value,
        "detection": rule.detection.value,
        "status": rule.status.value,
        "builtin": rule.builtin,
        "origin": rule.origin,
        "active": state.active,
        "selected": state.selected,
        "source": rule.source,
        "suppressible": state.suppression().to_dict(),
        "arguments": arguments,
    }
    if detailed:
        item.update({
            "summary": rule.summary,
            "rationale": rule.rationale,
            "applies_to": sorted(str(kind) for kind in rule.applies_to),
            "aliases": list(rule.selectors[1:]),
            "tags": list(rule.tags),
            "rulesets": list(rule.rulesets),
            "standard": {"ref": rule.standard.ref} if rule.standard.ref else None,
            "epitech": {
                "ref": rule.epitech.ref,
                "version": rule.epitech.version,
                "banana": rule.epitech.banana.value if rule.epitech.banana else None,
                "manual_part": rule.epitech.manual_part,
            },
            "configured": dict(state.configured),
            "checks": [
                {
                    "id": check.id,
                    "kind": check.kind,
                    "description": check.description,
                    "severity": (check.severity or rule.severity).value,
                    "detection": (check.detection or rule.detection).value,
                    "fix": check.fix.value,
                }
                for check in rule.checks
            ],
            "examples": [{"id": example.id, "kind": example.kind.value, "expect": [str(item) for item in example.expect]} for example in rule.examples],
        })
    return item


def render_rules_json(states: Iterable[RuleState]) -> str:
    """
        JSON document of a rule listing.

        Parameters
        ----------
        states : Iterable[RuleState]
            The rules.

        Returns
        ----------
        str
            The document, with a final newline.
    """
    return json.dumps({"schema_version": RULE_JSON_SCHEMA_VERSION, "rules": [rule_object(state, False) for state in states]}, indent=2, ensure_ascii=False) + "\n"


def render_rule_json(state: RuleState) -> str:
    """
        JSON document of one rule.

        Parameters
        ----------
        state : RuleState
            The rule.

        Returns
        ----------
        str
            The document, with a final newline.
    """
    return json.dumps({"schema_version": RULE_JSON_SCHEMA_VERSION, "rule": rule_object(state, True)}, indent=2, ensure_ascii=False) + "\n"
