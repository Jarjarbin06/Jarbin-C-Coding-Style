import json
import textwrap
from typing import Any

from sources.constants import (
    EXAMPLE_CONTEXT_LINES,
    EXAMPLE_HEAD_LINES,
    EXAMPLE_LINE_BUDGET,
    EXAMPLE_TAIL_LINES,
    EXPLAIN_SCHEMA_VERSION,
    EXPLAIN_SEPARATOR,
    EXPLAIN_WRAP_WIDTH,
    PROGRAM_VERSION,
    PROJECT_PACKAGE,
    TEXT_INDENT,
)
from sources.enums import Detection, ExampleMode, ExplanationKind, MatchKind
from sources.explain.links import rule_order
from sources.explain.model import CheckExplanation, ExampleFileExcerpt, Explanation
from sources.outputs.terminal.style import Style
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.rulesets import Ruleset, RulesetSelection
from sources.rules.suppressible import Suppressibility


# Extra line of a rule whose findings are not plain findings, by detection.
DETECTION_NOTES: dict[Detection, str] = {
    Detection.HEURISTIC: "Heuristic: findings are review items unless strict_heuristics is true.",
    Detection.MANUAL: "Manual: JCCS cannot check this rule; it is listed for review.",
}


def _wrap(text: str, width: int) -> list[str]:
    """
        Paragraph wrapped under a section title.

        Parameters
        ----------
        text : str
            The paragraph, on one line.
        width : int
            Total width of a line.

        Returns
        ----------
        list[str]
            The indented lines.
    """
    return textwrap.wrap(text, width=width, initial_indent=TEXT_INDENT, subsequent_indent=TEXT_INDENT, break_on_hyphens=False) or [TEXT_INDENT]


def truncate(file: ExampleFileExcerpt) -> ExampleFileExcerpt:
    """
        Example file cut for the default text mode (plan 15, section 6.6): a file longer than the budget keeps its
        first lines, every marked line with its context, and its last lines; each cut run becomes one line numbered 0.

        Parameters
        ----------
        file : ExampleFileExcerpt
            The untruncated file.

        Returns
        ----------
        ExampleFileExcerpt
            The kept lines (a line number 0 marks a cut run), elided when something was cut.
    """
    count: int = len(file.lines)
    if count <= EXAMPLE_LINE_BUDGET:
        return file
    keep: set[int] = set(range(1, EXAMPLE_HEAD_LINES + 1)) | set(range(count - EXAMPLE_TAIL_LINES + 1, count + 1))
    for mark in file.marks:
        keep.update(range(mark.line - EXAMPLE_CONTEXT_LINES, mark.line + EXAMPLE_CONTEXT_LINES + 1))
    lines: list[tuple[int, str]] = []
    for number, text in file.lines:
        if number in keep:
            lines.append((number, text))
        elif not lines or lines[-1][0] != 0:
            lines.append((0, ""))
    return ExampleFileExcerpt(file.path, tuple(lines), file.marks, True)


def _cut_ranges(file: ExampleFileExcerpt, original: ExampleFileExcerpt) -> str:
    """
        Text of the line ranges a truncation removed, for the example header.

        Parameters
        ----------
        file : ExampleFileExcerpt
            The truncated file.
        original : ExampleFileExcerpt
            The untruncated file.

        Returns
        ----------
        str
            E.g. "lines 6 to 19 cut", or "" when nothing was cut.
    """
    kept: set[int] = {number for number, _ in file.lines if number}
    ranges: list[tuple[int, int]] = []
    for number, _ in original.lines:
        if number in kept:
            continue
        if ranges and ranges[-1][1] == number - 1:
            ranges[-1] = (ranges[-1][0], number)
        else:
            ranges.append((number, number))
    return ", ".join(f"line {a} cut" if a == b else f"lines {a} to {b} cut" for a, b in ranges)


def _example_lines(explanation: Explanation, mode: ExampleMode, style: Style) -> list[str]:
    """
        `Example` section.

        Parameters
        ----------
        explanation : Explanation
            The explanation.
        mode : ExampleMode
            Example mode (first: truncated).
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            The lines, empty without examples.
    """
    lines: list[str] = []
    width: int = max((len(str(len(file.lines))) for example in explanation.examples for file in example.files), default=1) + 2
    for example in explanation.examples:
        for original in example.files:
            file: ExampleFileExcerpt = truncate(original) if mode is ExampleMode.FIRST else original
            notes: list[str] = []
            if file.marks:
                notes.append(f"{len(file.marks)} finding{'s' if len(file.marks) != 1 else ''}")
            cut: str = _cut_ranges(file, original) if file.elided else ""
            if cut:
                notes.append(cut)
            label: str = style.failure(str(example.kind)) if example.kind == "bad" else style.success(str(example.kind))
            lines.append(f"{TEXT_INDENT}{label}{' ' * (6 - len(example.kind))}{file.path}" + (f"  ({', '.join(notes)})" if notes else ""))
            marks: dict[int, list[Any]] = {}
            for mark in file.marks:
                marks.setdefault(mark.line, []).append(mark)
            for number, text in file.lines:
                if number == 0:
                    lines.append(f"{' ' * width}  {style.dim('...')}")
                    continue
                marked: bool = number in marks
                lines.append(f"{str(number).rjust(width)} {style.failure('>') if marked else ' '} {text}")
                for mark in marks.get(number, []):
                    lines.append(f"{' ' * (width + 3 + max(mark.column - 1, 0))}{style.failure('^ ' + mark.check)}")
    return lines


def _check_line(check: CheckExplanation, explanation: Explanation, style: Style, widths: tuple[int, int]) -> str:
    """
        One line of the `Checks` section (plan 15, section 6.4).

        Parameters
        ----------
        check : CheckExplanation
            The check.
        explanation : Explanation
            Its rule.
        style : Style
            Styling.
        widths : tuple[int, int]
            Widths of the check ID and severity columns.

        Returns
        ----------
        str
            The line.
    """
    values = {argument.name: argument for argument in explanation.arguments}
    parts: list[str] = []
    for name in check.arguments:
        if name in values:
            argument = values[name]
            origin: str = f"project; default {argument.default}" if argument.origin == "project" else "default"
            parts.append(f"{name} = {argument.value or '(empty)'} ({origin})")
    severity: str = style.severity(str(check.severity), check.severity) + " " * (widths[1] - len(check.severity))
    text: str = f"{check.id.ljust(widths[0])}  {severity}  {check.detection}"
    if parts:
        text += "  " + ", ".join(parts)
    if check.enabled is False:
        text += "  [disabled]"
    if explanation.selected_check is None:
        return TEXT_INDENT + text
    return f"> {text}" if check.id == explanation.selected_check else TEXT_INDENT + style.dim(text)


def _status_line(explanation: Explanation, style: Style) -> str:
    """
        Line under the title: severity, detection and status (plan 15, section 6.2).

        Parameters
        ----------
        explanation : Explanation
            The explanation.
        style : Style
            Styling.

        Returns
        ----------
        str
            The line.
    """
    if explanation.kind is ExplanationKind.INTERNAL:
        return f"{style.dim('Detection:')} internal"
    assert explanation.severity is not None and explanation.default_severity is not None
    severity: str = style.severity(str(explanation.severity), explanation.severity)
    if explanation.severity is not explanation.default_severity:
        severity += f" (rule file: {explanation.default_severity})"
    if explanation.enabled is None:
        state: str = " (built-in values)"
    else:
        state = ", enabled in this project" if explanation.enabled else ", disabled in this project"
    line: str = (
        f"{style.dim('Severity:')} {severity}   {style.dim('Detection:')} {explanation.detection}   "
        f"{style.dim('Status:')} {explanation.status}{state}"
    )
    if not explanation.builtin:
        line += f"   {style.dim('Source:')} {explanation.source}"
    return line


def _fix_lines(explanation: Explanation, width: int) -> list[str]:
    """
        `Fix` section (plan 15, section 6.5).

        Parameters
        ----------
        explanation : Explanation
            The explanation.
        width : int
            Line width.

        Returns
        ----------
        list[str]
            The lines.
    """
    safe: list[str] = [check.id for check in explanation.checks if check.safe_fix]
    if explanation.kind is ExplanationKind.INTERNAL:
        return _wrap(explanation.advice, width)
    if safe:
        text: str = f"Safe fix: jccs check --fix rewrites {', '.join(safe)}."
        others: list[str] = [check.id for check in explanation.checks if not check.safe_fix]
        if others:
            text += f" No safe fix for: {', '.join(others)}."
    else:
        text = "No safe fix."
    if explanation.advice:
        text += " " + explanation.advice
    return _wrap(text, width)


def _turn_off_lines(explanation: Explanation) -> list[str]:
    """
        `Turn off` section (plan 15, section 6.7).

        Parameters
        ----------
        explanation : Explanation
            The explanation.

        Returns
        ----------
        list[str]
            The lines.
    """
    turn_off = explanation.turn_off
    assert turn_off is not None
    lines: list[str] = [f"{TEXT_INDENT}For the whole project, in .JCCS/jccs.ini:"]
    lines.extend(f"{TEXT_INDENT * 2}{line}" for line in turn_off.project.splitlines())
    lines.append(f"{TEXT_INDENT}For some files only:")
    lines.extend(f"{TEXT_INDENT * 2}{line}" for line in turn_off.per_file.splitlines())
    lines.extend(f"{TEXT_INDENT}Already disabled by: {entry}" for entry in turn_off.disabled_by)
    return lines


def suppressible_lines(suppressibility: Suppressibility, style: Style) -> list[str]:
    """
        `Suppressible:` line of a rule (plan 25, section 9.3), with the directive that suppresses one finding.

        Parameters
        ----------
        suppressibility : Suppressibility
            The answer for the rule.
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            `Suppressible: yes` and the directive, or `Suppressible: no (<source>)`.
    """
    lines: list[str] = [f"{style.dim('Suppressible:')} {suppressibility.text()}"]
    if suppressibility.directive:
        lines.append(f"{TEXT_INDENT}{suppressibility.directive}")
    return lines


def _one(explanation: Explanation, mode: ExampleMode, style: Style, width: int) -> list[str]:
    """
        Text of one explanation (plan 15, section 6).

        Parameters
        ----------
        explanation : Explanation
            The explanation.
        mode : ExampleMode
            Example mode.
        style : Style
            Styling.
        width : int
            Line width.

        Returns
        ----------
        list[str]
            The lines.
    """
    title: str = f"{style.bold(explanation.code)}  {style.bold(explanation.title)}"
    if explanation.rule_id and explanation.rule_id != explanation.code:
        title += f"  ({explanation.rule_id})"
    lines: list[str] = [title, _status_line(explanation, style)]
    if explanation.detection in DETECTION_NOTES:
        lines.append(DETECTION_NOTES[explanation.detection])  # type: ignore[index]
    lines.extend(["", style.bold("Why"), *_wrap(explanation.rationale, width)])
    if explanation.rationale_origin == "rationale" and explanation.summary:
        lines.extend(["", style.bold("Rule"), *_wrap(explanation.summary, width)])
    referenced: set[str] = {name for check in explanation.checks for name in check.arguments}
    loose = [argument for argument in explanation.arguments if argument.name not in referenced]
    if loose:
        lines.extend(["", style.bold("Arguments")])
        for argument in loose:
            origin: str = f"project; default {argument.default}" if argument.origin == "project" else "default"
            lines.append(f"{TEXT_INDENT}{argument.name} = {argument.value or '(empty)'} ({origin})")
    if explanation.checks:
        widths: tuple[int, int] = (max(len(check.id) for check in explanation.checks), max(len(check.severity) for check in explanation.checks))
        lines.extend(["", style.bold("Checks"), *(_check_line(check, explanation, style, widths) for check in explanation.checks)])
    lines.extend(["", style.bold("Fix"), *_fix_lines(explanation, width)])
    examples: list[str] = _example_lines(explanation, mode, style)
    if examples:
        lines.extend(["", style.bold("Example" if mode is ExampleMode.FIRST else "Examples"), *examples])
    if explanation.turn_off is not None:
        lines.extend(["", style.bold("Turn off"), *_turn_off_lines(explanation)])
    if explanation.kind is ExplanationKind.RULE and explanation.suppressibility is not None:
        lines.extend(["", *suppressible_lines(explanation.suppressibility, style)])
    if explanation.doc:
        lines.extend(["", f"{style.dim('See')} {explanation.doc}"])
    return lines


def render_text(explanations: tuple[Explanation, ...], mode: ExampleMode, style: Style, columns: int) -> str:
    """
        Text output of `jccs explain` (plan 15, section 6); several explanations are separated by a dashed line.

        Parameters
        ----------
        explanations : tuple[Explanation, ...]
            The explanations.
        mode : ExampleMode
            Example mode.
        style : Style
            Styling.
        columns : int
            Terminal width.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    width: int = min(columns, EXPLAIN_WRAP_WIDTH)
    blocks: list[str] = ["\n".join(_one(explanation, mode, style, width)) for explanation in explanations]
    return f"\n{EXPLAIN_SEPARATOR}\n".join(blocks) + "\n"


def explanation_payload(explanation: Explanation) -> dict[str, Any]:
    """
        JSON object of one explanation (plan 15, section 7); examples are never truncated.

        Parameters
        ----------
        explanation : Explanation
            The explanation.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    def text(value: Any) -> Any:
        return None if value is None else str(value)

    return {
        "kind": str(explanation.kind),
        "code": explanation.code,
        "rule_id": explanation.rule_id,
        "title": explanation.title,
        "severity": text(explanation.severity),
        "default_severity": text(explanation.default_severity),
        "detection": text(explanation.detection) if explanation.detection is not None else "internal",
        "status": text(explanation.status),
        "builtin": explanation.builtin,
        "source": explanation.source,
        "enabled": explanation.enabled,
        "rationale": explanation.rationale,
        "rationale_origin": explanation.rationale_origin,
        "summary": explanation.summary,
        "advice": explanation.advice,
        "doc": explanation.doc,
        "selected_check": explanation.selected_check,
        "arguments": [
            {"name": item.name, "type": item.type, "default": item.default, "value": item.value, "origin": item.origin, "description": item.description}
            for item in explanation.arguments
        ],
        "checks": [
            {"id": item.id, "description": item.description, "severity": str(item.severity), "detection": str(item.detection),
             "enabled": item.enabled, "safe_fix": item.safe_fix, "arguments": list(item.arguments)}
            for item in explanation.checks
        ],
        "examples": [
            {"id": example.id, "kind": str(example.kind), "description": example.description, "files": [
                {"path": file.path, "elided": False, "lines": [[number, line] for number, line in file.lines],
                 "marks": [{"line": mark.line, "column": mark.column, "check": mark.check} for mark in file.marks]}
                for file in example.files
            ]}
            for example in explanation.examples
        ],
        "suppressible": None if explanation.suppressibility is None else explanation.suppressibility.to_dict(),
        "turn_off": None if explanation.turn_off is None else {
            "project": explanation.turn_off.project,
            "per_file": explanation.turn_off.per_file,
            "disabled_by": list(explanation.turn_off.disabled_by),
        },
    }


def render_json(query: str, matched_by: MatchKind, project: dict[str, Any] | None, explanations: tuple[Explanation, ...]) -> str:
    """
        JSON output of `jccs explain` (plan 15, section 7).

        Parameters
        ----------
        query : str
            The identifier as typed.
        matched_by : MatchKind
            Resolution step that matched.
        project : dict[str, Any] | None
            `root`, `config` and `valid` of the project, or None outside a project.
        explanations : tuple[Explanation, ...]
            The explanations.

        Returns
        ----------
        str
            The JSON text, ending with a newline.
    """
    payload: dict[str, Any] = {
        "schema_version": EXPLAIN_SCHEMA_VERSION,
        "jccs_version": PROGRAM_VERSION,
        "query": query,
        "matched_by": str(matched_by),
        "project": project,
        "explanations": [explanation_payload(item) for item in explanations],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def list_entries(catalog: RuleCatalog, internal: dict[str, str], selection: RulesetSelection | None = None, *, selected_only: bool = False) -> list[dict[str, Any]]:
    """
        Every code of `jccs explain --list` (plan 15, section 8; plan 22, section 7), grouped by language and set:
        for each language, its selected set first, then its other sets by qualified name; in each set the rules by
        code in natural order, then the rules without a code by ID; then the custom rules by code, then the internal
        codes.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        internal : dict[str, str]
            Titles of the internal codes, by code.
        selection : RulesetSelection | None
            Set of each language (None: the default sets).
        selected_only : bool
            Whether only the selected sets are listed (`--ruleset`).

        Returns
        ----------
        list[dict[str, Any]]
            One entry per rule or internal code: code, title, rule_id, kind, builtin, language, ruleset (qualified
            set, `project` for a custom rule, None for an internal code), ruleset_title and selected.
    """
    chosen: RulesetSelection = selection or catalog.selection()
    sets: dict[str, Ruleset] = dict(catalog.rulesets.rulesets)

    def key(rule: RuleDefinition) -> tuple[Any, ...]:
        qualified: str = rule.qualified_set or PROJECT_PACKAGE
        return (rule.custom, rule.language, qualified not in chosen.qualified, qualified, rule.code == rule.id, *rule_order(rule))

    entries: list[dict[str, Any]] = []
    for rule in sorted(catalog.rules.values(), key=key):
        qualified: str = rule.qualified_set or PROJECT_PACKAGE
        selected: bool = rule.custom or qualified in chosen.qualified
        if selected_only and not selected:
            continue
        entries.append({
            "code": rule.code, "title": rule.title, "rule_id": rule.id, "kind": "rule", "builtin": rule.builtin,
            "language": rule.language, "ruleset": qualified,
            "ruleset_title": sets[qualified].title if qualified in sets else "Custom rules", "selected": selected,
        })
    entries.extend(
        {"code": code, "title": title, "rule_id": None, "kind": "internal", "builtin": True, "language": None, "ruleset": None,
         "ruleset_title": "Internal codes", "selected": True}
        for code, title in internal.items()
    )
    return entries


def _group_header(entry: dict[str, Any]) -> str:
    """
        Header line of a group of `jccs explain --list`.

        Parameters
        ----------
        entry : dict[str, Any]
            First entry of the group.

        Returns
        ----------
        str
            `c: jccs:epitech, Epitech C Coding Style (selected)`, `c: project, Custom rules` or `Internal codes`.
    """
    if entry["ruleset"] is None:
        return "Internal codes"
    state: str = " (selected)" if entry["selected"] and entry["ruleset"] != PROJECT_PACKAGE else ""
    return f"{entry['language']}: {entry['ruleset']}, {entry['ruleset_title']}{state}"


def render_list(entries: list[dict[str, Any]], as_json: bool) -> str:
    """
        `jccs explain --list`: one group per language and set, each under a header line and separated by a blank
        line; one `<code><TAB><title>` line per entry, with the rule ID in a third column for codes shared by
        several rules; or JSON.

        Parameters
        ----------
        entries : list[dict[str, Any]]
            Entries from list_entries.
        as_json : bool
            Whether to print JSON.

        Returns
        ----------
        str
            The output, ending with a newline.
    """
    if as_json:
        return json.dumps({"schema_version": EXPLAIN_SCHEMA_VERSION, "codes": entries}, indent=2, ensure_ascii=False) + "\n"
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["code"]] = counts.get(entry["code"], 0) + 1
    lines: list[str] = []
    group: tuple[Any, Any] | None = None
    for entry in entries:
        current: tuple[Any, Any] = (entry.get("language"), entry.get("ruleset"))
        if "ruleset" in entry and current != group:
            if lines:
                lines.append("")
            lines.append(_group_header(entry))
            group = current
        lines.append(f"{entry['code']}\t{entry['title']}" + (f"\t{entry['rule_id']}" if counts[entry["code"]] > 1 else ""))
    return "\n".join(lines) + "\n"
