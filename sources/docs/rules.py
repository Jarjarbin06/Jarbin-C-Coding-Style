from enum import Enum
from typing import Any

from sources.constants import BREADCRUMB_SEPARATOR, CATEGORY_PAGES, DOCS_LINE_WIDTH, FIRST_VERSION
from sources.docs.markdown import Page, code, fenced, page, table, wrap
from sources.enums import Detection, ExampleKind, FixApplicability, RuleStatus
from sources.errors.internal import GenerationError
from sources.explain.links import category_page, heading_anchor as anchor, rule_heading, rule_order
from sources.rules.arguments import ArgumentSpec
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import ExampleDefinition, ExampleFile, RuleDefinition
from sources.rules.rulesets import Ruleset


# What each detection level means for the reader.
DETECTION_TEXTS: dict[Detection, str] = {
    Detection.AUTOMATIC: "decided from the source; a finding",
    Detection.HEURISTIC: "an approximation; a review item, counted only with `--strict`",
    Detection.MANUAL: "cannot be decided by a program; a review item, never counted",
}


# Most items of a list or set default shown in a table cell before the rest is summarised.
MAX_LISTED_ITEMS: int = 4


# File extensions shown with the `c` language in code blocks.
C_SUFFIXES: tuple[str, ...] = (".c", ".h")


def category_title(category: str) -> str:
    """
        Title of a category, from its directory name.

        Parameters
        ----------
        category : str
            Category directory.

        Returns
        ----------
        str
            The title, sentence case.
    """
    words: str = category.replace("_", " ")
    return words[:1].upper() + words[1:]


def ordered_categories(catalog: RuleCatalog) -> list[str]:
    """
        Categories of the catalog: the built-in order first, the others sorted.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.

        Returns
        ----------
        list[str]
            The categories.
    """
    known: list[str] = [category for category in CATEGORY_PAGES if category in catalog.categories]
    return known + sorted(category for category in catalog.categories if category not in CATEGORY_PAGES)


def rule_label(rule: RuleDefinition) -> str:
    """
        How a rule is named in prose and tables.

        Parameters
        ----------
        rule : RuleDefinition
            A rule.

        Returns
        ----------
        str
            The code in code style.
    """
    return code(rule.code)


def fixable(rule: RuleDefinition) -> bool:
    """
        Whether a check of the rule offers a safe fix.

        Parameters
        ----------
        rule : RuleDefinition
            A rule.

        Returns
        ----------
        bool
            True when `jccs check --fix` can fix some of its findings.
    """
    return any(check.fix is FixApplicability.SAFE for check in rule.checks)


def argument_effect(rule: RuleDefinition, argument: ArgumentSpec) -> str:
    """
        Effect column of a rule argument: its description, and the `.editorconfig` property that may set it with its
        bounds (plan 36, POLISH-04).

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        argument : ArgumentSpec
            One of its arguments.

        Returns
        ----------
        str
            The cell text.
    """
    text: str = argument.description or "-"
    binding: Any = rule.editorconfig.get(argument.name)
    if binding is None:
        return text
    bounds: str = ""
    if binding.minimum is not None or binding.maximum is not None:
        low: str = str(int(binding.minimum)) if binding.minimum is not None else "-"
        high: str = str(int(binding.maximum)) if binding.maximum is not None else "-"
        bounds = f", {low} to {high}"
    return f"{text.rstrip('.')}; `.editorconfig` `{binding.property}` may set it{bounds}"


def argument_default(argument: ArgumentSpec) -> str:
    """
        Default column of a rule argument.

        Parameters
        ----------
        argument : ArgumentSpec
            The argument.

        Returns
        ----------
        str
            The cell.
    """
    value: Any = argument.default
    if value is None:
        return "-"
    if isinstance(value, (tuple, list, frozenset, set)):
        items: list[str] = sorted(str(item) for item in value) if isinstance(value, (frozenset, set)) else [str(item) for item in value]
        if not items:
            return "none"
        shown: str = ", ".join(code(item) for item in items[:MAX_LISTED_ITEMS])
        rest: int = len(items) - MAX_LISTED_ITEMS
        return shown if rest <= 0 else f"{shown} and {rest} more"
    if isinstance(value, bool):
        return code("true" if value else "false")
    if isinstance(value, Enum):
        value = value.value
    return code(str(value))


def example_blocks(example: ExampleDefinition) -> list[str]:
    """
        Files of an example, one code block each, named when the example has several files.

        Parameters
        ----------
        example : ExampleDefinition
            The example.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = []
    file: ExampleFile
    for file in example.files:
        text: str = file.content.decode("utf-8", "replace")
        binary: bool = any(ord(character) < 32 and character not in "\t\n\r" for character in text) or "�" in text
        if len(example.files) > 1:
            lines.extend([f"{code(file.path)}:", ""])
        if binary:
            lines.extend(["(binary content)", ""])
            continue
        language: str = "c" if file.path.endswith(C_SUFFIXES) else "text"
        if "\r" in text:
            lines.extend(["This file ends its lines with CRLF (`\\r\\n`), not shown below:", ""])
            text = text.replace("\r", "")
        trailing: list[str] = [str(number) for number, line in enumerate(text.split("\n"), 1) if line != line.rstrip()]
        if trailing:
            listed: str = trailing[0] if len(trailing) == 1 else ", ".join(trailing[:-1]) + " and " + trailing[-1]
            label: str = "Line" if len(trailing) == 1 else "Lines"
            lines.extend([f"{label} {listed} end with spaces or tabulations, not shown below:", ""])
            text = "\n".join(line.rstrip() for line in text.split("\n"))
        lines.extend([*fenced(language, text if text.strip() else "(empty file)"), ""])
    return lines


def expected_text(example: ExampleDefinition, single_file: bool) -> str:
    """
        Sentence listing the findings an example produces.

        Parameters
        ----------
        example : ExampleDefinition
            A bad example.
        single_file : bool
            Whether the example has one file (then paths are left out).

        Returns
        ----------
        str
            The sentence.
    """
    items: list[str] = []
    for finding in example.expect:
        where: str = f"line {finding.line}" if single_file else f"{code(finding.path)} line {finding.line}"
        items.append(f"{where} ({code(finding.check)})")
    return "Expected findings: " + ", ".join(items) + "."


def rule_section(rule: RuleDefinition) -> tuple[str, list[str]]:
    """
        Section of one rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        tuple[str, list[str]]
            Heading and body.
    """
    body: list[str] = [*wrap(rule.summary), ""]
    if rule.rationale:
        body.extend([*wrap(rule.rationale), ""])
    if rule.status is RuleStatus.PREVIEW:
        body.extend(["> [!NOTE]", f"> Preview rule: active only when selected with {code('jccs check --only')}.", ""])
    elif rule.status is RuleStatus.DEPRECATED:
        replacement: str = f" Use {code(rule.deprecated_by)} instead." if rule.deprecated_by else ""
        body.extend(["> [!WARNING]", f"> Deprecated rule.{replacement}", ""])
    properties: list[tuple[str, str]] = [
        ("ID", code(rule.id)),
        ("Code", code(rule.code)),
        ("Severity", code(rule.severity.value)),
        ("Detection", code(rule.detection.value)),
        ("Applies to", ", ".join(code(str(kind)) for kind in sorted(str(kind) for kind in rule.applies_to))),
    ]
    if rule.epitech.ref:
        version: str = f" (version {rule.epitech.version})" if rule.epitech.version else ""
        properties.append(("Epitech reference", f"{code(rule.epitech.ref)}{version}"))
    if rule.standard.ref:
        properties.append(("Guide section", rule.standard.ref))
    properties.append(("Safe fix", "Yes" if fixable(rule) else "No"))
    properties.append(("Since", rule.since or FIRST_VERSION))
    body.extend([*table(("Property", "Value"), properties), ""])
    if rule.epitech.manual_part:
        manual: str = rule.epitech.manual_part
        if len(manual) > 1 and manual[1].islower():
            manual = manual[0].lower() + manual[1:]
        body.extend([*wrap(f"Left to manual review: {manual}"), ""])
    body.extend(["Checks:", "", *table(("Check", "Severity", "Detection", "Fix"), [
        (code(check.id), code((check.severity or rule.severity).value), code((check.detection or rule.detection).value),
         code(check.fix.value))
        for check in rule.checks
    ]), ""])
    if rule.arguments:
        body.extend(["Arguments:", "", *table(("Argument", "Type", "Default", "Effect"), [
            (code(argument.name), code(argument.type.value), argument_default(argument), argument_effect(rule, argument))
            for argument in rule.arguments.values()
        ]), ""])
    good: ExampleDefinition | None = next((example for example in rule.examples if example.kind is ExampleKind.GOOD), None)
    bad: ExampleDefinition | None = next((example for example in rule.examples if example.kind is ExampleKind.BAD), None)
    if good is not None and good.files:
        body.extend(["Code that follows the rule:", "", *example_blocks(good)])
    if bad is not None and bad.files:
        body.extend([f"Code that breaks rule {rule_label(rule)}:", "", *example_blocks(bad)])
        if bad.expect:
            body.extend([*wrap(expected_text(bad, len(bad.files) == 1)), ""])
    return rule_heading(rule), body


def rules_in(catalog: RuleCatalog, ruleset: Ruleset, category: str) -> list[RuleDefinition]:
    """
        Rules of one category of one ruleset, in code order.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.
        ruleset : Ruleset
            The ruleset.
        category : str
            Category directory.

        Returns
        ----------
        list[RuleDefinition]
            The rules.
    """
    return sorted((rule for rule in catalog.rules.values() if rule.category == category and rule.qualified_set == ruleset.qualified), key=rule_order)


def set_categories(catalog: RuleCatalog, ruleset: Ruleset) -> list[str]:
    """
        Categories that hold at least one rule of a ruleset, the built-in order first.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.
        ruleset : Ruleset
            The ruleset.

        Returns
        ----------
        list[str]
            The categories.
    """
    return [category for category in ordered_categories(catalog) if rules_in(catalog, ruleset, category)]


def category_page_content(catalog: RuleCatalog, ruleset: Ruleset, category: str) -> Page:
    """
        Page of one rule category of one ruleset.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.
        ruleset : Ruleset
            The ruleset.
        category : str
            Category directory.

        Returns
        ----------
        Page
            The page.
    """
    title: str = category_title(category)
    rules: list[RuleDefinition] = rules_in(catalog, ruleset, category)
    summary: str = (f"The rules of the {code(category)} category of the {ruleset.title} ruleset ({code(ruleset.qualified)}): "
                    "what each one checks, its checks, its arguments and an example of code that follows it and code "
                    "that breaks it.")
    breadcrumb: list[tuple[str, str | None]] = [
        ("Documentation", "../../../README.md"), ("Reference", None), ("Rules", "../README.md"), (ruleset.name, "README.md"),
        (title, None),
    ]
    # A long category title would push the breadcrumb past the line width: the "Reference" crumb is dropped then.
    if len(BREADCRUMB_SEPARATOR.join(f"[{label}]({link})" if link else label for label, link in breadcrumb)) > DOCS_LINE_WIDTH:
        breadcrumb = [crumb for crumb in breadcrumb if crumb != ("Reference", None)]
    see_also: list[tuple[str, str, str]] = [
        (ruleset.title, "README.md", "every rule of the ruleset in one table"),
        (code("jccs rule"), "../../cli/rule.md", "list, show, enable, disable and tune rules"),
        (code("jccs check"), "../../cli/check.md", "select rules for one run with `--only`, `--override` and `--ruleset`"),
    ]
    return Page(f"reference/rules/{ruleset.name}/{category_page(category)}.md",
                page(title, breadcrumb, summary, [rule_section(rule) for rule in rules], see_also))


def legend_lines() -> list[str]:
    """
        Explanation of the severities, detection levels and safe fixes of the rule tables.

        Returns
        ----------
        list[str]
            The lines.

        Raises
        ----------
        GenerationError
            A detection level has no explanation.
    """
    missing: list[Detection] = [level for level in Detection if level not in DETECTION_TEXTS]
    if missing:
        raise GenerationError("No text for detection level(s): " + ", ".join(level.value for level in missing))
    return [
        "Severities, from lowest to highest: `info`, `minor`, `major`, `fatal`. Detection levels:",
        "",
        *(f"- **{level.value.capitalize()}:** {DETECTION_TEXTS[level]}." for level in Detection),
        "",
        *wrap("A rule with a safe fix has at least one check that `jccs check --fix` can fix without changing what the "
              "program does."),
    ]


def ruleset_index(catalog: RuleCatalog, ruleset: Ruleset) -> Page:
    """
        Index of one ruleset: its guide, its categories in reading order, the categories its guide is silent on, then
        one table of every rule.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.
        ruleset : Ruleset
            The ruleset.

        Returns
        ----------
        Page
            The page.

        Raises
        ----------
        GenerationError
            A detection level has no explanation.
    """
    categories: list[str] = set_categories(catalog, ruleset)
    category_lines: list[str] = [
        f"{index}. [{category_title(category)}]({category_page(category)}.md)" for index, category in enumerate(categories, 1)
    ]
    if ruleset.silent:
        category_lines.extend(["", *wrap("Not covered by the guide: " + ", ".join(code(category) for category in ruleset.silent) + ".")])
    rows: list[tuple[str, ...]] = []
    for category in categories:
        for rule in rules_in(catalog, ruleset, category):
            rows.append((
                f"[{rule_label(rule)}]({category_page(category)}.md#{anchor(rule_heading(rule))})",
                rule.title,
                code(rule.severity.value),
                code(rule.detection.value),
                "Yes" if fixable(rule) else "No",
            ))
    guide: str = ruleset.standard.name or ruleset.title
    if ruleset.standard.url:
        guide = f"[{guide}]({ruleset.standard.url})"
    properties: list[tuple[str, str]] = [
        ("ID", code(ruleset.qualified)),
        ("Language", code(ruleset.language)),
        ("Guide", guide + (f" ({ruleset.standard.version})" if ruleset.standard.version else "")),
        ("Code prefix", code(ruleset.code_prefix)),
        ("Default", "Yes" if ruleset.default else "No"),
        ("Rules", str(sum(1 for rule in catalog.rules.values() if rule.qualified_set == ruleset.qualified))),
    ]
    selecting: list[str] = wrap(
        f"Select this ruleset for one run with `jccs check --ruleset {ruleset.name}`, or for the project with "
        f"`[rulesets] {ruleset.language} = {ruleset.name}` in `.JCCS/jccs.ini`."
        + (" It is the default ruleset of its language." if ruleset.default else "")
    )
    sections: list[tuple[str, list[str]]] = [
        ("Ruleset", [*table(("Property", "Value"), properties), "", *selecting]),
        ("Categories", category_lines),
        ("All rules", table(("Code", "Rule", "Severity", "Detection", "Safe fix"), rows) if rows else ["No rule yet."]),
        ("Severity and detection", legend_lines()),
    ]
    summary: str = f"Every rule of the {ruleset.title} ruleset ({code(ruleset.qualified)}), grouped by category. {ruleset.summary}"
    breadcrumb: list[tuple[str, str | None]] = [
        ("Documentation", "../../../README.md"), ("Reference", None), ("Rules", "../README.md"), (ruleset.title, None),
    ]
    see_also: list[tuple[str, str, str]] = [
        ("Rules", "../README.md", "every ruleset of every language"),
        ("Selecting rules", "../../../guides/selecting-rules.md", "choose a ruleset, run only some rules, or tune them"),
        (code("jccs rule"), "../../cli/rule.md", "manage rules from the command line"),
    ]
    return Page(f"reference/rules/{ruleset.name}/README.md", page(ruleset.title, breadcrumb, summary, sections, see_also))


def rules_index(catalog: RuleCatalog) -> Page:
    """
        Index of the rulesets: one row per ruleset of every language, then how rules are named and tuned.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.

        Returns
        ----------
        Page
            The page.
    """
    rows: list[tuple[str, ...]] = []
    for ruleset in catalog.rulesets.rulesets.values():
        count: int = sum(1 for rule in catalog.rules.values() if rule.qualified_set == ruleset.qualified)
        rows.append((
            f"[{ruleset.title}]({ruleset.name}/README.md)",
            code(ruleset.qualified),
            code(ruleset.language),
            code(ruleset.code_prefix),
            str(count),
            "Yes" if ruleset.default else "No",
        ))
    naming: list[str] = wrap(
        "A rule has a qualified ID, `<package>:<set>/<category>/<name>` (`jccs:epitech/functions/number_of_lines`), "
        "and a code that starts with the prefix of its ruleset (`C-F4`). Reports show the code; selectors accept both, "
        "plus groups such as `jccs:epitech/functions/*` and code patterns such as `C-F*`. Custom rules of a project are "
        "`project:<category>/<name>`."
    )
    tuning: list[str] = wrap(
        "Each language uses one ruleset per run: the one of `--ruleset`, else `[rulesets]` of `.JCCS/jccs.ini`, else "
        "the default ruleset of the language. Change an argument for one run with "
        "`jccs check --override <rule> <arg> <value>`, or keep the change with `jccs rule --set <rule> <arg> <value>`, "
        "where `<rule>` is a code or a qualified ID. `jccs rule --list` prints the rules of the running version, "
        "custom rules included, and `jccs rule --list-rulesets` the rulesets."
    )
    sections: list[tuple[str, list[str]]] = [
        ("Rulesets", table(("Ruleset", "ID", "Language", "Prefix", "Rules", "Default"), rows, numeric=(4,))),
        ("Rule IDs and codes", naming),
        ("Select and tune", tuning),
    ]
    summary: str = ("Every ruleset of JCCS: the conventions each language can be checked against. Results are "
                    "advisory: JCCS is not the official checker of any of them.")
    breadcrumb: list[tuple[str, str | None]] = [("Documentation", "../../README.md"), ("Reference", None), ("Rules", None)]
    see_also: list[tuple[str, str, str]] = [
        (code("jccs rule"), "../cli/rule.md", "manage rules from the command line"),
        (code("jccs check"), "../cli/check.md", "select a ruleset and rules for one run"),
        ("Selecting rules", "../../guides/selecting-rules.md", "choose a ruleset, run only some rules, or tune them"),
        ("Custom rules", "../../guides/custom-rules.md", "write your own rules"),
        ("Rule file format", "../rule-file-format.md", "the schema of rule and ruleset files"),
    ]
    return Page("reference/rules/README.md", page("Rules", breadcrumb, summary, sections, see_also))
