from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from sources.configs.project import PathOverride, ProjectConfig, RuleSettings
from sources.constants import PROGRAM_VERSION
from sources.enums import Detection, FileKind, Layer, RuleStatus, SeverityLevel
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError, ProjectConfigError
from sources.errors.usage import UsageError, ValueConversionError
from sources.rules.arguments import ArgumentSpec
from sources.rules.catalog import RuleCatalog, SelectedRule, rule_in_scope
from sources.rules.rulesets import RulesetSelection, parse_ruleset_values
from sources.rules.definition import CheckDefinition, RuleDefinition
from sources.rules.loader import bind_parameters
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES
from sources.utils.globs import match_any_glob, match_glob
from sources.utils.versions import check_constraint


@dataclass(frozen=True, slots=True)
class BoundCheck:
    """
        A check ready to run: primitive, bound parameters and effective settings.
        (dataclass)

        Attributes
        ----------
        rule : RuleDefinition
            Its rule.
        check : CheckDefinition
            Its definition.
        primitive : Primitive
            The primitive running it.
        parameters : Mapping[str, Any]
            Bound parameter values.
        severity : SeverityLevel
            Effective severity.
        detection : Detection
            Effective detection level.
        file_kinds : frozenset[FileKind]
            Kinds of the files it analyses.
    """

    rule: RuleDefinition
    check: CheckDefinition
    primitive: Primitive
    parameters: Mapping[str, Any]
    severity: SeverityLevel
    detection: Detection
    file_kinds: frozenset[FileKind]


@dataclass(frozen=True, slots=True)
class BoundRule:
    """
        An active rule with its effective arguments and checks.
        (dataclass)

        Attributes
        ----------
        rule : RuleDefinition
            The rule.
        arguments : Mapping[str, Any]
            Effective argument values.
        checks : tuple[BoundCheck, ...]
            Active checks.
        include : tuple[str, ...]
            Only check files matching these globs (empty: every file).
        exclude : tuple[str, ...]
            Never check files matching these globs.
    """

    rule: RuleDefinition
    arguments: Mapping[str, Any]
    checks: tuple[BoundCheck, ...]
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    def accepts(self, path: str) -> bool:
        """
            Whether the rule checks a file, according to its include/exclude globs.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            bool
                True when the file is checked.
        """
        if self.include and not match_any_glob(path, self.include):
            return False
        return not match_any_glob(path, self.exclude)


@dataclass(frozen=True, slots=True)
class ResolvedOverride:
    """
        A path-scoped override with its selectors resolved.
        (dataclass)

        Attributes
        ----------
        glob : str
            Files it applies to.
        enable : frozenset[SelectedRule]
            Rules/checks enabled for those files.
        disable : frozenset[SelectedRule]
            Rules/checks disabled for those files.
    """

    glob: str
    enable: frozenset[SelectedRule]
    disable: frozenset[SelectedRule]


@dataclass(frozen=True, slots=True)
class ActivePlan:
    """
        What a run executes: the bound rules, path overrides and run settings.
        (dataclass)

        Attributes
        ----------
        rules : tuple[BoundRule, ...]
            Rules that run on every file they accept.
        dormant : tuple[BoundRule, ...]
            Rules that are off by default but enabled by an override for some paths.
        overrides : tuple[ResolvedOverride, ...]
            Path-scoped overrides, in config order.
        layer : Layer
            Highest analysis layer needed.
        warnings : tuple[str, ...]
            Non-fatal remarks (skipped rules...).
        rulesets : RulesetSelection | None
            Set of each language for the run (None for a plan built by hand).
    """

    rules: tuple[BoundRule, ...]
    dormant: tuple[BoundRule, ...] = ()
    overrides: tuple[ResolvedOverride, ...] = ()
    layer: Layer = Layer.REPOSITORY
    warnings: tuple[str, ...] = field(default=())
    rulesets: RulesetSelection | None = None

    def check_enabled_for(self, bound: BoundCheck, path: str, active_by_default: bool) -> bool:
        """
            Whether a check runs on a file once path overrides are applied (later overrides win).

            Parameters
            ----------
            bound : BoundCheck
                The check.
            path : str
                Relative POSIX path.
            active_by_default : bool
                Whether the check is active without overrides.

            Returns
            ----------
            bool
                True when the check runs on the file.
        """
        state: bool = active_by_default
        whole: SelectedRule = SelectedRule(bound.rule.id)
        single: SelectedRule = SelectedRule(bound.rule.id, bound.check.id)
        for override in self.overrides:
            if not match_glob(path, override.glob):
                continue
            if whole in override.enable or single in override.enable:
                state = True
            if whole in override.disable or single in override.disable:
                state = False
        return state


def _qualified(rule: RuleDefinition, name: str) -> str:
    """
        Qualified ID of a rule named by another rule (`supersedes`, `conflicts_with`): a `<category>/<name>` is a
        rule of the same set (or of the project, for a custom rule).

        Parameters
        ----------
        rule : RuleDefinition
            The rule that names it.
        name : str
            The name as written.

        Returns
        ----------
        str
            The qualified ID.
    """
    if ":" in name:
        return name
    return rule.id[:-len(rule.local_id)] + name


def config_rulesets(catalog: RuleCatalog, config: ProjectConfig) -> RulesetSelection:
    """
        The set of each language for a run: `[rulesets]` of the config (where `--ruleset` values were merged by
        `with_ruleset_flags`), else the default set of the language (plan 22, SET-13).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules and sets.
        config : ProjectConfig
            Project config.

        Returns
        ----------
        RulesetSelection
            The selection.

        Raises
        ----------
        ProjectConfigError
            `[rulesets]` names an unknown set, or a set of another language.
    """
    chosen: dict[str, str] = {}
    for language, value in config.rulesets.items():
        found, problems = parse_ruleset_values(catalog.rulesets, [f"{language}={value}"])
        if problems:
            message, hint = problems[0]
            raise ProjectConfigError(message.replace(f"'{language}={value}'", f"'{value}' for {language} in [rulesets]"), hint, path=config.source)
        chosen.update(found)
    return catalog.selection(chosen)


def with_ruleset_flags(config: ProjectConfig, catalog: RuleCatalog, values: Iterable[str]) -> ProjectConfig:
    """
        Merge `--ruleset <[language=]set>` values into a config: they win over `[rulesets]` (SET-13).

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        catalog : RuleCatalog
            Known rules and sets.
        values : Iterable[str]
            The flag values.

        Returns
        ----------
        ProjectConfig
            The config with the qualified sets of the flags.

        Raises
        ----------
        UsageError
            A value names an unknown set or language, or a bare set several languages have.
    """
    items: tuple[str, ...] = tuple(values)
    if not items:
        return config
    chosen, problems = parse_ruleset_values(catalog.rulesets, items)
    if problems:
        message, hint = problems[0]
        raise UsageError(f"--ruleset: {message}", hint)
    return replace(config, rulesets=MappingProxyType({**config.rulesets, **chosen}))


def _resolve_all(catalog: RuleCatalog, selectors: Iterable[str], source: str | None, selection: RulesetSelection | None = None) -> set[SelectedRule]:
    """
        Resolve several selectors.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        selectors : Iterable[str]
            The selectors.
        source : str | None
            File the selectors come from.
        selection : RulesetSelection | None
            Selected sets (`*` and suggestions).

        Returns
        ----------
        set[SelectedRule]
            Everything selected.

        Raises
        ----------
        UnknownSelectorError
            A selector matches nothing.
    """
    selected: set[SelectedRule] = set()
    for selector in selectors:
        selected.update(catalog.resolve(selector, source=source, selection=selection))
    return selected


def _effective_arguments(rule: RuleDefinition, settings: RuleSettings | None, overrides: Mapping[str, str], config: ProjectConfig) -> dict[str, Any]:
    """
        Effective argument values: rule defaults, then the project config, then command-line overrides.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        settings : RuleSettings | None
            Its `[rule:<id>]` section, if any.
        overrides : Mapping[str, str]
            Raw command-line overrides of its arguments.
        config : ProjectConfig
            Project config (for messages and relative paths).

        Returns
        ----------
        dict[str, Any]
            Values by argument name.

        Raises
        ----------
        ProjectConfigError
            An argument is unknown to the rule or has an invalid value.
    """
    values: dict[str, Any] = {name: spec.default for name, spec in rule.arguments.items()}
    layers: list[tuple[Mapping[str, str], str]] = [
        (settings.arguments if settings is not None else {}, f"[rule:{rule.id}]"),
        (overrides, "--override"),
    ]
    for raw_values, origin in layers:
        for name, raw in raw_values.items():
            spec: ArgumentSpec | None = rule.arguments.get(name)
            if spec is None:
                known: str = ", ".join(rule.arguments) or "none"
                raise ProjectConfigError(f"Unknown argument '{name}' for rule '{rule.id}' in {origin}.", f"Arguments of this rule: {known}.", path=config.source)
            try:
                values[name] = spec.coerce(raw, config.directory)
            except ValueConversionError as error:
                raise ProjectConfigError(f"Invalid value '{error.raw}' for '{name}' of rule '{rule.id}' in {origin}: {error.reason}.", path=config.source) from None
    return values


def _bind_rule(rule: RuleDefinition, settings: RuleSettings | None, overrides: Mapping[str, str], config: ProjectConfig, check_filter: set[str] | None, disabled_checks: set[str]) -> BoundRule:
    """
        Bind a rule: effective arguments, then every active check with its parameters and settings.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        settings : RuleSettings | None
            Its `[rule:<id>]` section, if any.
        overrides : Mapping[str, str]
            Raw command-line overrides of its arguments.
        config : ProjectConfig
            Project config.
        check_filter : set[str] | None
            Only these checks run (None: every check).
        disabled_checks : set[str]
            Checks disabled by selectors.

        Returns
        ----------
        BoundRule
            The bound rule.

        Raises
        ----------
        ProjectConfigError
            A setting is invalid for this rule.
    """
    arguments: dict[str, Any] = _effective_arguments(rule, settings, overrides, config)
    check_ids: set[str] = {check.id for check in rule.checks}
    if settings is not None:
        for check_id in (*settings.check_enabled, *settings.check_severity):
            if check_id not in check_ids:
                raise ProjectConfigError(f"Rule '{rule.id}' has no check '{check_id}'.", "Checks: " + ", ".join(sorted(check_ids)) + ".", path=config.source)
    checks: list[BoundCheck] = []
    for check in rule.checks:
        enabled: bool = check.id not in disabled_checks and (check_filter is None or check.id in check_filter)
        if settings is not None and check.id in settings.check_enabled:
            enabled = settings.check_enabled[check.id]
        if not enabled:
            continue
        primitive: Primitive = PRIMITIVES[check.kind]
        try:
            parameters: dict[str, Any] = bind_parameters(primitive, check, arguments)
        except ValueError as error:
            raise ProjectConfigError(f"Invalid arguments for check '{check.id}' of rule '{rule.id}': {error}.", path=config.source) from None
        severity: SeverityLevel = check.severity or rule.severity
        if settings is not None and settings.severity is not None:
            severity = settings.severity
        if settings is not None and check.id in settings.check_severity:
            severity = settings.check_severity[check.id]
        file_kinds: frozenset[FileKind] = check.applies_to or rule.applies_to
        if check.selection.file_kinds:
            file_kinds &= check.selection.file_kinds
        checks.append(BoundCheck(
            rule=rule,
            check=check,
            primitive=primitive,
            parameters=MappingProxyType(parameters),
            severity=severity,
            detection=check.detection or rule.detection,
            file_kinds=file_kinds,
        ))
    return BoundRule(
        rule=rule,
        arguments=MappingProxyType(arguments),
        checks=tuple(checks),
        include=settings.include if settings is not None else (),
        exclude=settings.exclude if settings is not None else (),
    )


def rule_settings(catalog: RuleCatalog, config: ProjectConfig, selection: RulesetSelection | None = None) -> dict[str, RuleSettings]:
    """
        `[rule:<id>]` sections keyed by resolved rule ID (qualified IDs, codes and aliases accepted).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        selection : RulesetSelection | None
            Selected sets (suggestions for 2.x IDs).

        Returns
        ----------
        dict[str, RuleSettings]
            Settings by rule ID.

        Raises
        ----------
        UnknownSelectorError
            A section names an unknown rule.
        ProjectConfigError
            Two sections name the same rule.
    """
    settings: dict[str, RuleSettings] = {}
    for written, value in config.rules.items():
        try:
            rule_id: str = catalog.get(written, source=config.source, selection=selection).id
        except BareRuleIdError as error:
            suggestion: str | None = catalog.qualified_suggestion(written, selection)
            section: str | None = f"[rule:{suggestion.split(' ')[0]}]" if suggestion else None
            raise ProjectConfigError(
                f"[rule:{written}] names a rule by its 2.x ID" + (f"; write {section}." if section else "."),
                error.hint, path=config.source,
            ) from None
        if rule_id in settings:
            raise ProjectConfigError(f"Rule '{rule_id}' is configured twice.", path=config.source)
        settings[rule_id] = value
    return settings


def build_plan(
        catalog: RuleCatalog,
        config: ProjectConfig,
        *,
        only: Iterable[str] = (),
        argument_overrides: Mapping[str, Mapping[str, str]] | None = None,
    ) -> ActivePlan:
    """
        Select the active rules and bind them (plan 01, phase 6). Without `only`, the active set is every
        non-preview rule, plus `[rules] enable`, minus `[rules] disable`, then `[rule:<id>] enabled`. With
        `only`, exactly the selected rules/checks run.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        only : Iterable[str]
            Selectors that replace the active set (command line `--only`).
        argument_overrides : Mapping[str, Mapping[str, str]] | None
            Raw argument values by rule ID or alias (command line `--override`).

        Returns
        ----------
        ActivePlan
            The plan.

        Raises
        ----------
        UnknownSelectorError
            A selector matches nothing.
        BareRuleIdError
            The config names a rule by its 2.x ID.
        UsageError
            `only` or `argument_overrides` (the `--only` and `--override` flags) name a rule by its 2.x ID.
        ProjectConfigError
            A setting is invalid, or two conflicting rules are active.
    """
    selection: RulesetSelection = config_rulesets(catalog, config)
    settings: dict[str, RuleSettings] = rule_settings(catalog, config, selection)
    try:
        overrides: dict[str, Mapping[str, str]] = {catalog.get(name, selection=selection).id: values for name, values in (argument_overrides or {}).items()}
    except BareRuleIdError as error:
        raise UsageError(f"--override: {error_message(error)}", error.hint) from None
    try:
        only_selected: set[SelectedRule] = _resolve_all(catalog, only, None, selection)
    except BareRuleIdError as error:
        raise UsageError(f"--only: {error_message(error)}", error.hint) from None
    enabled: set[SelectedRule] = _resolve_all(catalog, config.enable, config.source, selection)
    disabled: set[SelectedRule] = _resolve_all(catalog, config.disable, config.source, selection)
    resolved_overrides: tuple[ResolvedOverride, ...] = tuple(
        ResolvedOverride(item.glob, frozenset(_resolve_all(catalog, item.enable, config.source, selection)), frozenset(_resolve_all(catalog, item.disable, config.source, selection)))
        for item in config.overrides
    )
    warnings: list[str] = []
    active: list[BoundRule] = []
    dormant: list[BoundRule] = []
    override_enabled: set[str] = {selected.rule_id for item in resolved_overrides for selected in item.enable}
    for rule in catalog.rules.values():
        check_filter: set[str] | None = None
        disabled_checks: set[str] = {selected.check_id for selected in disabled if selected.rule_id == rule.id and selected.check_id}
        if only_selected:
            chosen: list[SelectedRule] = [selected for selected in only_selected if selected.rule_id == rule.id]
            is_active: bool = bool(chosen)
            if chosen and all(selected.check_id for selected in chosen):
                check_filter = {selected.check_id for selected in chosen if selected.check_id}
        else:
            is_active = (rule_in_scope(rule, selection) and rule.status is not RuleStatus.PREVIEW) or SelectedRule(rule.id) in enabled
            if SelectedRule(rule.id) in disabled:
                is_active = False
            if rule.id in settings and settings[rule.id].enabled is not None:
                is_active = bool(settings[rule.id].enabled)
        if not is_active and rule.id not in override_enabled:
            continue
        if rule.requires_jccs:
            try:
                compatible: bool = check_constraint(rule.requires_jccs, PROGRAM_VERSION)
            except ValueError as error:
                raise ProjectConfigError(f"Invalid requires_jccs of rule '{rule.id}': {error}.", path=rule.source) from None
            if not compatible:
                warnings.append(f"Rule '{rule.id}' needs JCCS {rule.requires_jccs}; skipped.")
                continue
        bound: BoundRule = _bind_rule(rule, settings.get(rule.id), overrides.get(rule.id, {}), config, check_filter, disabled_checks)
        (active if is_active else dormant).append(bound)
    active_ids: set[str] = {bound.rule.id for bound in active}
    for bound in list(active):
        for superseded in (_qualified(bound.rule, name) for name in bound.rule.supersedes):
            if superseded in active_ids:
                warnings.append(f"Rule '{superseded}' is superseded by '{bound.rule.id}'; disabled.")
                active_ids.discard(superseded)
    active = [bound for bound in active if bound.rule.id in active_ids]
    for bound in active:
        for conflict in (_qualified(bound.rule, name) for name in bound.rule.conflicts_with):
            if conflict in active_ids:
                raise ProjectConfigError(f"Rules '{bound.rule.id}' and '{conflict}' cannot be active together.", path=config.source)
    every: list[BoundRule] = active + dormant
    layer: Layer = max((check.primitive.layer for bound in every for check in bound.checks), default=Layer.REPOSITORY)
    return ActivePlan(tuple(active), tuple(dormant), resolved_overrides, layer, tuple(warnings), selection)
