import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sources.enums import ArgumentType
from sources.outputs.terminal.style import Style
from sources.rules.arguments import ArgumentSpec, TemplateValue
from sources.rules.definition import RuleDefinition


# Widest code column of a rule listing (longer codes overflow it).
MAX_CODE_WIDTH: int = 6

# Version of the JSON documents printed by `rule --json`.
RULE_JSON_SCHEMA_VERSION: int = 1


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
    """

    rule: RuleDefinition
    active: bool
    configured: Mapping[str, str]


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
        "category": rule.category,
        "name": rule.name,
        "code": rule.code,
        "title": rule.title,
        "severity": rule.severity.value,
        "detection": rule.detection.value,
        "status": rule.status.value,
        "builtin": rule.builtin,
        "active": state.active,
        "source": rule.source,
        "arguments": arguments,
    }
    if detailed:
        item.update({
            "summary": rule.summary,
            "rationale": rule.rationale,
            "applies_to": sorted(kind.value for kind in rule.applies_to),
            "aliases": list(rule.selectors[1:]),
            "tags": list(rule.tags),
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


def render_rules_text(states: list[RuleState], style: Style, with_arguments: bool) -> str:
    """
        Text listing of rules, grouped by category.

        Parameters
        ----------
        states : list[RuleState]
            The rules, sorted by ID.
        style : Style
            Colour adapter.
        with_arguments : bool
            Whether the arguments of each rule are listed.

        Returns
        ----------
        str
            The listing.
    """
    if not states:
        return "No rule found.\n"
    lines: list[str] = []
    code_width: int = min(max(len(state.rule.code) for state in states), MAX_CODE_WIDTH)
    name_width: int = max(len(state.rule.name) for state in states)
    category: str | None = None
    for state in states:
        rule: RuleDefinition = state.rule
        if rule.category != category:
            if category is not None:
                lines.append("")
            category = rule.category
            lines.append(style.bold(category))
        marks: str = ("on " if state.active else "off") + (" custom" if not rule.builtin else "")
        lines.append(
            f"  {rule.code:<{code_width}}  {rule.name:<{name_width}}  {style.severity(f'{rule.severity.value:<5}', rule.severity)}  "
            f"{rule.status.value:<10} {style.dim(marks)}  {rule.title}"
        )
        if with_arguments:
            for name, spec in rule.arguments.items():
                value: str = state.configured.get(name, argument_text(spec, spec.default))
                origin: str = " (configured)" if name in state.configured else ""
                lines.append(f"  {'':<{code_width}}    {style.dim('-')} {name} = {value} {style.dim(f'[{spec.type.value}]{origin}')}")
    lines.append("")
    lines.append(f"{len(states)} rule(s), {sum(1 for state in states if state.active)} active.")
    return "\n".join(lines) + "\n"


def render_rule_text(state: RuleState, style: Style) -> str:
    """
        Full text description of one rule (`--show`).

        Parameters
        ----------
        state : RuleState
            The rule.
        style : Style
            Colour adapter.

        Returns
        ----------
        str
            The description.
    """
    rule: RuleDefinition = state.rule
    lines: list[str] = [
        style.bold(f"{rule.code} - {rule.title}"),
        f"id: {rule.id}",
        f"source: {rule.source} ({'built-in' if rule.builtin else 'custom'})",
        f"severity: {style.severity(rule.severity.value, rule.severity)}   detection: {rule.detection.value}   status: {rule.status.value}   active: {'yes' if state.active else 'no'}",
        f"applies to: {', '.join(sorted(kind.value for kind in rule.applies_to))}",
    ]
    if rule.selectors[1:]:
        lines.append(f"selectors: {', '.join(rule.selectors[1:])}")
    if rule.epitech.ref:
        banana: str = rule.epitech.banana.value if rule.epitech.banana else "-"
        lines.append(f"epitech: {rule.epitech.ref} (v{rule.epitech.version}, banana: {banana})")
    if rule.summary:
        lines.extend(["", rule.summary])
    if rule.epitech.manual_part:
        lines.append(style.dim(f"To review by a human: {rule.epitech.manual_part}"))
    if rule.arguments:
        lines.extend(["", style.bold("Arguments:")])
        for name, spec in rule.arguments.items():
            value: str = state.configured.get(name, argument_text(spec, spec.default))
            origin: str = "configured" if name in state.configured else "default"
            lines.append(f"  {name} = {value}  {style.dim(f'[{spec.type.value}, {origin}]')}")
            if spec.description:
                lines.append(f"      {style.dim(spec.description)}")
    lines.extend(["", style.bold("Checks:")])
    for check in rule.checks:
        severity = check.severity or rule.severity
        detection: str = (check.detection or rule.detection).value
        lines.append(f"  {check.id}  {check.kind}  {style.severity(severity.value, severity)}  {detection}" + (f"  fix: {check.fix_kind}" if check.fix_kind else ""))
        if check.description:
            lines.append(f"      {style.dim(check.description)}")
    other: dict[str, str] = {key: value for key, value in state.configured.items() if key not in rule.arguments}
    if other:
        lines.extend(["", style.bold("Project settings:")])
        lines.extend(f"  {key} = {value}" for key, value in other.items())
    lines.extend(["", f"examples: {len(rule.examples)} ({', '.join(example.id for example in rule.examples)})"])
    return "\n".join(lines) + "\n"
