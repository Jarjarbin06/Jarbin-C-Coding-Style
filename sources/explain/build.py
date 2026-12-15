from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.configs.project import ProjectConfig, RuleSettings, default_text, load_project_config, load_project_config_file
from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.plan import ActivePlan, BoundRule, build_plan, config_rulesets, rule_settings, with_ruleset_flags
from sources.enums import ExampleKind, ExampleMode, ExplanationKind, FixApplicability, SeverityLevel
from sources.errors.base import JccsError
from sources.errors.config import ConfigError
from sources.explain.internal import INTERNAL_CODES
from sources.explain.links import reference_link, repository_link
from sources.explain.model import (
    ArgumentValue,
    CheckExplanation,
    ExampleExcerpt,
    ExampleFileExcerpt,
    Explanation,
    ShortExplanation,
    TurnOff,
)
from sources.explain.resolve import Resolution
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import CheckDefinition, ExampleDefinition, RuleDefinition
from sources.rules.rulesets import RulesetSelection
from sources.rules.suppressible import INTERNAL_SUPPRESSIBILITY, rule_suppressibility, tightened_rules


# Why section of a rule that has neither a rationale nor a summary (a fresh `rule --create` skeleton).
NO_RATIONALE: str = "This rule has no rationale yet: add the rationale key to the [rule] section of its file."

# Page explaining the internal codes, linked by their explanations.
TROUBLESHOOTING_PAGE: str = "docs/troubleshooting.md"


@dataclass(frozen=True, slots=True)
class ProjectView:
    """
        Configuration of the project an explanation is computed for (plan 15, section 5).
        (dataclass)

        Attributes
        ----------
        config : ProjectConfig
            Project configuration.
        plan : ActivePlan
            Rules and checks it runs.
        settings : dict[str, RuleSettings]
            `[rule:<id>]` sections by rule ID.
    """

    config: ProjectConfig
    plan: ActivePlan
    settings: dict[str, RuleSettings]


def project_view(catalog: RuleCatalog, config: ProjectConfig, addons: Any = None) -> ProjectView:
    """
        Plan of a project configuration, built like `check` builds it (no `--only`, no file discovery).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project configuration.
        addons : Any
            `AddonSet` of the project (None: vanilla), whose primitives and languages the plan uses.

        Returns
        ----------
        ProjectView
            The view.

        Raises
        ----------
        ConfigError
            The configuration names an unknown rule or sets an invalid value.
    """
    if addons is None or not len(addons):
        return ProjectView(config, build_plan(catalog, config), rule_settings(catalog, config, config_rulesets(catalog, config)))
    from sources.addons.project import checked_languages

    plan: Any = build_plan(catalog, config, primitives=addons.primitives, languages=checked_languages(config, addons).checked)
    return ProjectView(config, plan, rule_settings(catalog, config, config_rulesets(catalog, config)))


@dataclass(frozen=True, slots=True)
class ExplainContext:
    """
        Rules and project configuration an explanation is computed with (plan 15, section 5).
        (dataclass)

        Attributes
        ----------
        catalog : RuleCatalog
            Built-in rules, plus the custom rules of the project when they load.
        view : ProjectView | None
            Project plan, or None for the built-in values.
        project : dict[str, Any] | None
            `root`, `config` and `valid` for the JSON output, or None outside a project.
        selection : RulesetSelection | None
            Set of each language (`--ruleset`, then `[rulesets]`, then the defaults); None for the defaults.
        chosen : bool
            Whether `--ruleset` chose the sets (`explain --list` then shows only the selected sets).
    """

    catalog: RuleCatalog
    view: ProjectView | None
    project: dict[str, Any] | None
    selection: RulesetSelection | None = None
    chosen: bool = False


def explain_context(root: Path, config_file: Path | None, warn: Callable[[JccsError], None] | None = None, rulesets: Iterable[str] = (),
                    services: Any = None, no_addons: bool = False) -> ExplainContext:
    """
        Load the rules and the configuration of a project, read-only (`jccs explain -r <root> -c <file>`, the Explain
        viewer of `jccs ui`): an invalid configuration or invalid custom rules give a warning and the built-in
        values, never an error.

        Parameters
        ----------
        root : Path
            Project root.
        config_file : Path | None
            Configuration file given with `-c` (already resolved), None for `.JCCS/jccs.ini`.
        warn : Callable[[JccsError], None] | None
            Called with the problem when the built-in values are used instead (plan 15, E9).
        rulesets : Iterable[str]
            `--ruleset` values (plan 22, SET-13), merged over `[rulesets]`.
        services : Any
            `Services` used to load the addons the project enables (None: no addon).
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        ExplainContext
            The context.

        Raises
        ----------
        UsageError
            A `--ruleset` value names an unknown set or language.
    """
    values: tuple[str, ...] = tuple(rulesets)
    builtin: RuleCatalog = RuleCatalog.load()
    flags: ProjectConfig = with_ruleset_flags(ProjectConfig(), builtin, values)
    default_selection: RulesetSelection = config_rulesets(builtin, flags)
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if config_file is None and not directory.is_dir():
        return ExplainContext(builtin, None, None, default_selection, bool(values))
    project: dict[str, Any] = {"root": str(root), "config": str(config_file or directory / CONFIG_FILE_NAME), "valid": True}
    try:
        addons: Any = None
        if services is not None:
            from sources.addons.project import load_project

            config, addons = load_project(directory if directory.is_dir() else None, services, config_file=config_file, no_addons=no_addons)
        else:
            config = load_project_config_file(config_file) if config_file is not None else load_project_config(directory)
    except JccsError as error:
        if warn is not None:
            warn(error)
        return ExplainContext(builtin, None, {**project, "valid": False}, default_selection, bool(values))
    catalog: RuleCatalog = builtin
    custom: Path | None = config.custom_rules_directory
    try:
        if (custom is not None and custom.is_dir()) or (addons is not None and len(addons)):
            catalog = RuleCatalog.load([custom] if custom is not None and custom.is_dir() else [], custom_prefix=config.custom_prefix, addons=addons)
        config = with_ruleset_flags(config, catalog, values)
        view: ProjectView | None = project_view(catalog, config, addons)
    except ConfigError as error:
        if warn is not None:
            warn(error)
        return ExplainContext(builtin, None, {**project, "valid": False}, default_selection, bool(values))
    return ExplainContext(catalog, view, project, view.plan.rulesets, bool(values))


def one_line(text: str) -> str:
    """
        Text with its line breaks and repeated white space turned into single spaces.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The text on one line.
    """
    return " ".join(text.split())


def lead_sentence(text: str) -> str:
    """
        First sentence of a text: up to the first ". " (period included), or the whole text.

        Parameters
        ----------
        text : str
            The text, on one line.

        Returns
        ----------
        str
            The lead.
    """
    end: int = text.find(". ")
    return text if end < 0 else text[:end + 1]


def _check_arguments(check: CheckDefinition) -> tuple[str, ...]:
    """
        Arguments a check references in its parameters (`@name`), in parameter order, without duplicates.

        Parameters
        ----------
        check : CheckDefinition
            The check.

        Returns
        ----------
        tuple[str, ...]
            The argument names.
    """
    names: list[str] = []
    for parameter in check.parameters.values():
        if parameter.reference and parameter.reference not in names:
            names.append(parameter.reference)
    return tuple(names)


def _examples(rule: RuleDefinition, mode: ExampleMode) -> tuple[ExampleExcerpt, ...]:
    """
        Examples of a rule shown by `explain` (plan 15, section 6.6), untruncated.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        mode : ExampleMode
            first (first bad then first good), all, or none.

        Returns
        ----------
        tuple[ExampleExcerpt, ...]
            The examples.
    """
    chosen: list[ExampleDefinition]
    if mode is ExampleMode.NONE:
        chosen = []
    elif mode is ExampleMode.ALL:
        chosen = list(rule.examples)
    else:
        chosen = [
            example for kind in (ExampleKind.BAD, ExampleKind.GOOD)
            for example in [next((item for item in rule.examples if item.kind is kind), None)] if example is not None
        ]
    excerpts: list[ExampleExcerpt] = []
    for example in chosen:
        files: tuple[ExampleFileExcerpt, ...] = tuple(
            ExampleFileExcerpt(
                path=item.path,
                lines=tuple(enumerate(item.content.decode("utf-8", "replace").rstrip("\n").split("\n"), start=1)),
                marks=tuple(mark for mark in example.expect if mark.path == item.path),
                elided=False,
            )
            for item in example.files
        )
        excerpts.append(ExampleExcerpt(example.id, example.kind, example.description, files))
    return tuple(excerpts)


def _selector_hits(catalog: RuleCatalog, selector: str, rule: RuleDefinition, check: str | None) -> bool:
    """
        Whether a config selector disables a rule (or the selected check of it).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        selector : str
            Selector as written in the config.
        rule : RuleDefinition
            The rule.
        check : str | None
            Selected check, or None for the whole rule.

        Returns
        ----------
        bool
            True when the selector covers it.
    """
    try:
        selected = catalog.resolve(selector)
    except ConfigError:
        return False
    return any(item.rule_id == rule.id and (item.check_id is None or item.check_id == check) for item in selected)


def _turn_off(catalog: RuleCatalog, rule: RuleDefinition, check: str | None, view: ProjectView | None) -> TurnOff:
    """
        Config snippets that disable a rule or a check, and the project entries that already do (section 6.7).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        rule : RuleDefinition
            The rule.
        check : str | None
            Selected check, or None for the whole rule.
        view : ProjectView | None
            Project, or None outside a project.

        Returns
        ----------
        TurnOff
            The snippets.
    """
    target: str = f"{rule.code}:{check}" if check else rule.code
    disabled_by: list[str] = []
    if view is not None:
        disabled_by.extend(f"[rules] disable = {selector}" for selector in view.config.disable if _selector_hits(catalog, selector, rule, check))
        for override in view.config.overrides:
            disabled_by.extend(
                f"[override:{override.glob}] disable = {selector}" for selector in override.disable if _selector_hits(catalog, selector, rule, check)
            )
        settings: RuleSettings | None = view.settings.get(rule.id)
        if settings is not None and settings.enabled is False:
            disabled_by.append(f"[rule:{settings.rule_id}] enabled = false")
        if settings is not None and check is not None and settings.check_enabled.get(check) is False:
            disabled_by.append(f"[rule:{settings.rule_id}] check.{check}.enabled = false")
    return TurnOff(f"[rules]\ndisable = {target}\n", f"[override:<glob>]\ndisable = {target}\n", tuple(disabled_by))


def _bound(view: ProjectView | None, rule: RuleDefinition) -> BoundRule | None:
    """
        The active bound rule of a project plan.

        Parameters
        ----------
        view : ProjectView | None
            Project.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        BoundRule | None
            Its bound rule, or None when it does not run (or outside a project).
    """
    if view is None:
        return None
    return next((bound for bound in view.plan.rules if bound.rule.id == rule.id), None)


def explain_rule(
        catalog: RuleCatalog,
        rule: RuleDefinition,
        view: ProjectView | None,
        *,
        check: str | None = None,
        examples: ExampleMode = ExampleMode.FIRST,
    ) -> Explanation:
    """
        Explanation of one rule with the effective values of a project (plan 15, sections 4 and 5).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        rule : RuleDefinition
            The rule.
        view : ProjectView | None
            Project, or None for the built-in values.
        check : str | None
            Check named by a check selector.
        examples : ExampleMode
            Examples to include.

        Returns
        ----------
        Explanation
            The explanation.
    """
    settings: RuleSettings | None = view.settings.get(rule.id) if view is not None else None
    bound: BoundRule | None = _bound(view, rule)
    severity: SeverityLevel = settings.severity if settings is not None and settings.severity is not None else rule.severity
    arguments: tuple[ArgumentValue, ...] = tuple(
        ArgumentValue(
            name=name,
            type=str(spec.type),
            default=default_text(spec),
            value=settings.arguments[name] if settings is not None and name in settings.arguments else default_text(spec),
            origin="project" if settings is not None and name in settings.arguments else "default",
            description=spec.description,
        )
        for name, spec in rule.arguments.items()
    )
    bound_checks = {item.check.id: item for item in bound.checks} if bound is not None else {}
    checks: list[CheckExplanation] = []
    for item in rule.checks:
        check_severity: SeverityLevel = item.severity or severity
        if settings is not None and item.id in settings.check_severity:
            check_severity = settings.check_severity[item.id]
        if item.id in bound_checks:
            check_severity = bound_checks[item.id].severity
        checks.append(CheckExplanation(
            id=item.id,
            description=item.description,
            severity=check_severity,
            detection=item.detection or rule.detection,
            enabled=None if view is None else item.id in bound_checks,
            safe_fix=item.fix is FixApplicability.SAFE,
            arguments=_check_arguments(item),
        ))
    rationale: str = one_line(rule.rationale)
    return Explanation(
        kind=ExplanationKind.RULE,
        code=rule.code,
        rule_id=rule.id,
        title=rule.title,
        severity=severity,
        default_severity=rule.severity,
        detection=rule.detection,
        status=rule.status,
        builtin=rule.builtin,
        source=rule.source,
        enabled=None if view is None else bound is not None,
        rationale=rationale or one_line(rule.summary) or NO_RATIONALE,
        rationale_origin="rationale" if rationale else "summary" if one_line(rule.summary) else "none",
        summary=one_line(rule.summary),
        advice=one_line(rule.advice),
        doc=reference_link(rule, catalog.addons),
        arguments=arguments,
        checks=tuple(checks),
        examples=_examples(rule, examples),
        selected_check=check,
        turn_off=_turn_off(catalog, rule, check, view),
        suppressibility=rule_suppressibility(rule, tightened_rules(catalog, view.config.rules.values()) if view is not None else frozenset(), catalog.addons),
    )


def explain_internal(code: str) -> Explanation:
    """
        Explanation of an internal diagnostic code (plan 15, section 10).

        Parameters
        ----------
        code : str
            The code, from INTERNAL_CODES.

        Returns
        ----------
        Explanation
            The explanation.
    """
    entry = INTERNAL_CODES[code]
    return Explanation(
        kind=ExplanationKind.INTERNAL, code=code, rule_id=None, title=entry.title, severity=None, default_severity=None,
        detection=None, status=None, builtin=True, source=None, enabled=None, rationale=entry.rationale,
        rationale_origin="rationale", summary="", advice=entry.advice, doc=repository_link(TROUBLESHOOTING_PAGE),
        arguments=(), checks=(), examples=(), selected_check=None, turn_off=None, suppressibility=INTERNAL_SUPPRESSIBILITY,
    )


def build_explanations(catalog: RuleCatalog, resolution: Resolution, view: ProjectView | None, examples: ExampleMode) -> tuple[Explanation, ...]:
    """
        Explanations of a resolved identifier, in resolution order.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        resolution : Resolution
            What the identifier names.
        view : ProjectView | None
            Project, or None for the built-in values.
        examples : ExampleMode
            Examples to include.

        Returns
        ----------
        tuple[Explanation, ...]
            The explanations.
    """
    if resolution.internal is not None:
        return (explain_internal(resolution.internal),)
    return tuple(explain_rule(catalog, rule, view, check=resolution.check, examples=examples) for rule in resolution.rules)


def short_explanations(catalog: RuleCatalog, rule_ids: Iterable[str]) -> dict[str, ShortExplanation]:
    """
        What `check --explain` prints under the diagnostics of some rules and internal codes (plan 15, section 9).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        rule_ids : Iterable[str]
            Rule IDs of the shown diagnostics (internal codes are their own rule IDs).

        Returns
        ----------
        dict[str, ShortExplanation]
            Short explanations by rule ID; IDs without any text are left out.
    """
    shorts: dict[str, ShortExplanation] = {}
    for rule_id in set(rule_ids):
        if rule_id in INTERNAL_CODES:
            entry = INTERNAL_CODES[rule_id]
            shorts[rule_id] = ShortExplanation(lead_sentence(entry.rationale), entry.rationale, entry.advice, repository_link(TROUBLESHOOTING_PAGE))
            continue
        rule: RuleDefinition | None = catalog.rules.get(rule_id)
        if rule is None:
            continue
        text: str = one_line(rule.rationale) or one_line(rule.summary)
        if text:
            shorts[rule_id] = ShortExplanation(lead_sentence(text), text, one_line(rule.advice), reference_link(rule, catalog.addons))
    return shorts
