from sources.outputs.terminal.style import Style
from sources.rules.definition import RuleDefinition
from sources.rules.payload import RULE_JSON_SCHEMA_VERSION, RuleState, argument_text, render_rule_json, render_rules_json, rule_object


# Widest code column of a rule listing (longer codes overflow it).
MAX_CODE_WIDTH: int = 6

# Names kept importable from this module (the JSON payloads moved to sources/rules/payload.py, plan ui/06 UIR-18).
__all__: list[str] = [
    "MAX_CODE_WIDTH", "RULE_JSON_SCHEMA_VERSION", "RuleState", "argument_text", "render_rule_json", "render_rule_text",
    "render_rules_json", "render_rules_text", "rule_object",
]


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
