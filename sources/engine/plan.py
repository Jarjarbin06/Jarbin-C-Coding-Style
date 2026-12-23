from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from sources.configs.project import PathOverride, ProjectConfig, RuleSettings, SeverityLimits
from sources.constants import DEFAULT_LIMITS_NAME, PROGRAM_VERSION, VANILLA_LANGUAGES
from sources.enums import Detection, Layer, RuleStatus, SeverityLevel
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError, ProjectConfigError, UnknownSelectorError
from sources.errors.usage import UsageError, ValueConversionError
from sources.rules.arguments import ArgumentSpec
from sources.rules.catalog import RuleCatalog, SelectedRule, rule_in_scope
from sources.rules.rulesets import RulesetSelection, parse_ruleset_values
from sources.rules.definition import CheckDefinition, RuleDefinition
from sources.rules.loader import bind_parameters
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVE_REGISTRY
from sources.registries.registry import Registry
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
        file_kinds : frozenset[str]
            Kinds of the files it analyses.
    """

    rule: RuleDefinition
    check: CheckDefinition
    primitive: Primitive
    parameters: Mapping[str, Any]
    severity: SeverityLevel
    detection: Detection
    file_kinds: frozenset[str]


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
        addon : str | None
            Name and version of the addon of the rule or of one of its primitives (`sample 0.1.0`, as
            `jccs/analysis-error` names it), named when a check crashes (plan 18, section 9.3); None for vanilla code.
        addon_issues : str | None
            Where to report a crash of that addon (`issues` of its manifest), or None.
    """

    rule: RuleDefinition
    arguments: Mapping[str, Any]
    checks: tuple[BoundCheck, ...]
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    addon: str | None = None
    addon_issues: str | None = None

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
        fixers : Mapping[str, Any]
            Fixers of the loaded addons by qualified name (`fix.kind = <addon>:<name>`).
        suppressions : SuppressionContext | None
            What the run needs to honour the inline directives of its files (plan 25); None for a plan built by hand
            (rule examples, tests), whose runs honour no directive.
        rename_public : bool
            Whether unsafe renames may change public names (`[jccs] rename_public`, plan 37 HARDEN-02); the fix engine
            passes it to every fixer as the `RENAME_PUBLIC_PARAMETER` of `FixContext.parameters`.
    """

    rules: tuple[BoundRule, ...]
    dormant: tuple[BoundRule, ...] = ()
    overrides: tuple[ResolvedOverride, ...] = ()
    layer: Layer = Layer.REPOSITORY
    warnings: tuple[str, ...] = field(default=())
    rulesets: RulesetSelection | None = None
    fixers: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    suppressions: Any = field(default=None, compare=False)
    rename_public: bool = False

    def language_layer(self, language: str) -> Layer:
        """
            Highest analysis layer the rules of one language need, active or dormant (plan 20, section 6.1): the gate
            of `jccs/syntax-error` on the files of that language.

            Parameters
            ----------
            language : str
                The language (`c`, `make`, an addon language).

            Returns
            ----------
            Layer
                The layer (REPOSITORY when the language has no rule).
        """
        return max((check.primitive.layer for bound in (*self.rules, *self.dormant) if bound.rule.language == language for check in bound.checks),
                   default=Layer.REPOSITORY)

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
        return _enabled(bound, (override for override in self.overrides if match_glob(path, override.glob)), active_by_default)


class CheckSelection:
    """
        Per-file selection of the checks of a plan (plan 26, SPEED-02): the checks are indexed by file kind, so a
        file only visits the checks of its kind, each rule's include/exclude globs and the path overrides are
        evaluated once per file, and the list of each file is memoised. Same filter as
        `source.kind in bound.file_kinds and rule.accepts(path) and plan.check_enabled_for(bound, path, active)`.
        (class)

        Attributes
        ----------
        plan : ActivePlan
            The plan.
        entries : tuple[tuple[BoundRule, BoundCheck, bool], ...]
            Every check of the plan with its rule and whether the rule is active by default, in run order (active
            rules, then dormant ones).
    """

    def __init__(self, plan: ActivePlan) -> None:
        """
            Index the checks of a plan by file kind.

            Parameters
            ----------
            plan : ActivePlan
                The plan.

            Returns
            ----------
            None
                Nothing.
        """
        self.plan: ActivePlan = plan
        self.entries: tuple[tuple[BoundRule, BoundCheck, bool], ...] = tuple(
            (rule, bound, active) for rules, active in ((plan.rules, True), (plan.dormant, False)) for rule in rules for bound in rule.checks
        )
        self._by_kind: dict[str, list[int]] = {}
        for index, (_, bound, _) in enumerate(self.entries):
            for kind in bound.file_kinds:
                self._by_kind.setdefault(kind, []).append(index)
        self._memo: dict[tuple[str, str], tuple[int, ...]] = {}

    def indexes(self, path: str, kind: str) -> tuple[int, ...]:
        """
            Checks that run on a file.

            Parameters
            ----------
            path : str
                Relative POSIX path.
            kind : str
                File kind of the file.

            Returns
            ----------
            tuple[int, ...]
                Their indexes in `entries`, in increasing order.
        """
        selected: tuple[int, ...] | None = self._memo.get((path, kind))
        if selected is not None:
            return selected
        overrides: list[ResolvedOverride] = [override for override in self.plan.overrides if match_glob(path, override.glob)]
        accepted: dict[int, bool] = {}
        chosen: list[int] = []
        for index in self._by_kind.get(kind, ()):
            rule, bound, active = self.entries[index]
            accepts: bool | None = accepted.get(id(rule))
            if accepts is None:
                accepts = accepted[id(rule)] = rule.accepts(path)
            if accepts and _enabled(bound, overrides, active):
                chosen.append(index)
        selected = self._memo[(path, kind)] = tuple(chosen)
        return selected


def _enabled(bound: BoundCheck, overrides: Iterable[ResolvedOverride], active_by_default: bool) -> bool:
    """
        Whether a check runs on a file once the overrides matching the file are applied (later overrides win).

        Parameters
        ----------
        bound : BoundCheck
            The check.
        overrides : Iterable[ResolvedOverride]
            Overrides whose glob matches the file, in config order.
        active_by_default : bool
            Whether the check is active without overrides.

        Returns
        ----------
        bool
            True when the check runs on the file.
    """
    state: bool = active_by_default
    whole: SelectedRule | None = None
    single: SelectedRule | None = None
    for override in overrides:
        if whole is None or single is None:
            whole, single = SelectedRule(bound.rule.id), SelectedRule(bound.rule.id, bound.check.id)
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
    known: frozenset[str] = frozenset((*VANILLA_LANGUAGES, *catalog.rulesets.languages))
    for language, value in config.rulesets.items():
        if language not in known:
            # A language of a disabled addon: the binding of the configuration refused every other unknown language.
            continue
        if _skipped(value, skipped_packages(catalog, config)):
            # A set of an addon that is not loaded (`make = fake:fakeset` with --no-addons): the default set applies.
            continue
        found, problems = parse_ruleset_values(catalog.rulesets, [f"{language}={value}"])
        if problems:
            message, hint = problems[0]
            raise ProjectConfigError(message.replace(f"'{language}={value}'", f"'{value}' for {language} in [rulesets]"), hint, path=config.source)
        chosen.update(found)
    return catalog.selection(chosen)


def limits_for_rulesets(written: ProjectConfig, effective: ProjectConfig, catalog: RuleCatalog) -> tuple[ProjectConfig, str | None]:
    """
        Keep the `[limits]` of the project only under the rulesets they were written for, those of the config file
        (plan 37, HARDEN-28): a `--ruleset` that changes a set (the Epitech TA limits under `c=gnu`) drops them, with
        one note.

        Parameters
        ----------
        written : ProjectConfig
            The config as read from the file.
        effective : ProjectConfig
            The config with the `--ruleset` flags merged (`with_ruleset_flags`).
        catalog : RuleCatalog
            Known rules and sets.

        Returns
        ----------
        tuple[ProjectConfig, str | None]
            The config to run with, and the note when the limits were dropped (None otherwise).
    """
    if written is effective or not effective.limits.active:
        return effective, None
    before: RulesetSelection = config_rulesets(catalog, written)
    after: RulesetSelection = config_rulesets(catalog, effective)
    if before.sets == after.sets:
        return effective, None
    label: str = effective.limits.name or DEFAULT_LIMITS_NAME
    note: str = f"[limits] ({label}) ignored: they were written for {before.text()}, this run uses {after.text()}"
    return replace(effective, limits=SeverityLimits()), note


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



def skipped_packages(catalog: RuleCatalog, config: ProjectConfig) -> frozenset[str]:
    """
        Addons the project enables that are not loaded in this run (`--no-addons`, global `[addons] disable`, or a
        command that loads no addon): their qualified selectors and `[rule:<addon>:...]` sections are ignored
        instead of refused (plan 18, section 6.1).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules (with the addons they were loaded with).
        config : ProjectConfig
            Project config.

        Returns
        ----------
        frozenset[str]
            Addon names.
    """
    from sources.constants import ADDON_REQUIREMENT_PATTERN

    enabled: set[str] = {match.group("name") for item in config.addons if (match := ADDON_REQUIREMENT_PATTERN.fullmatch(item))}
    loaded: set[str] = set(catalog.addons.names) if catalog.addons is not None else set()
    return frozenset(enabled - loaded)


def _skipped(selector: str, skipped: frozenset[str]) -> bool:
    """
        Whether a selector or rule ID belongs to an addon that is not loaded.

        Parameters
        ----------
        selector : str
            Selector, qualified ID or code.
        skipped : frozenset[str]
            Addons enabled but not loaded.

        Returns
        ----------
        bool
            True when it is qualified by one of them.
    """
    package, separator, _ = selector.partition(":")
    return bool(separator) and package in skipped

def _resolve_all(catalog: RuleCatalog, selectors: Iterable[str], source: str | None, selection: RulesetSelection | None = None,
                 ignored: frozenset[str] = frozenset(), unresolved: list[str] | None = None) -> set[SelectedRule]:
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
        ignored : frozenset[str]
            Addons enabled but not loaded: their qualified selectors are skipped, and an unknown unqualified selector
            (a code of one of their rules) is skipped too.
        unresolved : list[str] | None
            Receives the unqualified selectors skipped that way.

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
        if _skipped(selector, ignored) or selector in catalog.left_out:
            continue
        try:
            selected.update(catalog.resolve(selector, source=source, selection=selection))
        except BareRuleIdError:
            raise
        except UnknownSelectorError:
            if not ignored or ":" in selector:
                raise
            # A code or pattern of a rule of an addon that is not loaded (`FL-L1` with --no-addons): codes of
            # unloaded addons are unknown, so it is ignored with a warning instead of refused.
            if unresolved is not None:
                unresolved.append(selector)
    return selected


def _effective_arguments(rule: RuleDefinition, settings: RuleSettings | None, overrides: Mapping[str, str], config: ProjectConfig,
                         editorconfig: Mapping[str, str] | None = None) -> dict[str, Any]:
    """
        Effective argument values: rule defaults, then `.editorconfig` (plan 36, POLISH-04), then the project config,
        then command-line overrides.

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
        editorconfig : Mapping[str, str] | None
            Raw values `.editorconfig` gives to the arguments that declare a property (checked by
            `engine/editorconfig.py`), or None.

        Returns
        ----------
        dict[str, Any]
            Values by argument name.

        Raises
        ----------
        ProjectConfigError
            An argument of the config is unknown to the rule or has an invalid value.
        UsageError
            An argument of `--override` is unknown to the rule or has an invalid value.
    """
    values: dict[str, Any] = {name: spec.default for name, spec in rule.arguments.items()}
    layers: list[tuple[Mapping[str, str], str]] = [
        (editorconfig or {}, ".editorconfig"),
        (settings.arguments if settings is not None else {}, f"[rule:{rule.id}]"),
        (overrides, "--override"),
    ]
    for raw_values, origin in layers:
        for name, raw in raw_values.items():
            spec: ArgumentSpec | None = rule.arguments.get(name)
            if spec is None:
                known: str = ", ".join(rule.arguments) or "none"
                raise _argument_error(f"Unknown argument '{name}' for rule '{rule.id}' in {origin}.", f"Arguments of this rule: {known}.", origin, config)
            try:
                values[name] = spec.coerce(raw, config.directory)
            except ValueConversionError as error:
                raise _argument_error(f"Invalid value '{error.raw}' for '{name}' of rule '{rule.id}' in {origin}: {error.reason}.", None, origin, config) from None
    return values


def _argument_error(message: str, hint: str | None, origin: str, config: ProjectConfig) -> UsageError | ProjectConfigError:
    """
        The error for a bad rule argument: a usage error for `--override`, which the config file does not hold (plan
        37, HARDEN-27), else a config error that names the file.

        Parameters
        ----------
        message : str
            The message.
        hint : str | None
            The hint, if any.
        origin : str
            Where the value comes from (`--override`, `[rule:<id>]`, `.editorconfig`).
        config : ProjectConfig
            Project config (its file is named for a config error).

        Returns
        ----------
        UsageError | ProjectConfigError
            The error to raise.
    """
    if origin == "--override":
        return UsageError(message, hint)
    return ProjectConfigError(message, hint, path=config.source)


def _bind_rule(rule: RuleDefinition, settings: RuleSettings | None, overrides: Mapping[str, str], config: ProjectConfig, check_filter: set[str] | None, disabled_checks: set[str],
               primitives: Registry[Primitive] = PRIMITIVE_REGISTRY, editorconfig: Mapping[str, str] | None = None) -> BoundRule:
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
        primitives : Registry[Primitive]
            Primitives of the run.
        editorconfig : Mapping[str, str] | None
            Raw argument values from `.editorconfig` (plan 36, POLISH-04), or None.

        Returns
        ----------
        BoundRule
            The bound rule.

        Raises
        ----------
        ProjectConfigError
            A setting is invalid for this rule.
    """
    arguments: dict[str, Any] = _effective_arguments(rule, settings, overrides, config, editorconfig)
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
        primitive: Primitive = primitives.resolve(check.kind).item
        try:
            parameters: dict[str, Any] = bind_parameters(primitive, check, arguments)
        except ValueError as error:
            raise ProjectConfigError(f"Invalid arguments for check '{check.id}' of rule '{rule.id}': {error}.", path=config.source) from None
        severity: SeverityLevel = check.severity or rule.severity
        if settings is not None and settings.severity is not None:
            severity = settings.severity
        if settings is not None and check.id in settings.check_severity:
            severity = settings.check_severity[check.id]
        file_kinds: frozenset[str] = check.applies_to or rule.applies_to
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
    ignored: frozenset[str] = skipped_packages(catalog, config)
    for written, value in config.rules.items():
        if _skipped(written, ignored) or written in catalog.left_out:
            continue
        try:
            rule_id: str = catalog.get(written, source=config.source, selection=selection).id
        except BareRuleIdError as error:
            suggestion: str | None = catalog.qualified_suggestion(written, selection)
            section: str | None = f"[rule:{suggestion.split(' ')[0]}]" if suggestion else None
            raise ProjectConfigError(
                f"[rule:{written}] names a rule by its 2.x ID" + (f"; write {section}." if section else "."),
                error.hint, path=config.source,
            ) from None
        except UnknownSelectorError:
            if ignored and ":" not in written:
                # `[rule:<code>]` of a rule of an addon that is not loaded.
                continue
            raise
        if rule_id in settings:
            raise ProjectConfigError(f"Rule '{rule_id}' is configured twice.", path=config.source)
        settings[rule_id] = value
    return settings



def _with_addon(bound: BoundRule, catalog: RuleCatalog) -> BoundRule:
    """
        Name the addon of a bound rule: the package of an addon rule, else the package of the first qualified
        primitive of its checks (a custom rule using `kind = <addon>:<name>`).

        Parameters
        ----------
        bound : BoundRule
            The rule.
        catalog : RuleCatalog
            Known rules, with the addons they were loaded with.

        Returns
        ----------
        BoundRule
            The rule, with `addon` and `addon_issues` set when an addon is involved.
    """
    addons: Any = catalog.addons
    if addons is None or not len(addons):
        return bound
    names: list[str] = [bound.rule.package] + [check.check.kind.partition(":")[0] for check in bound.checks if ":" in check.check.kind]
    for name in names:
        addon: Any = addons.get(name)
        if addon is not None:
            return replace(bound, addon=f"{name} {addon.candidate.version}", addon_issues=addon.manifest.issues)
    return bound

def fixed_arguments(catalog: RuleCatalog, config: ProjectConfig, argument_overrides: Mapping[str, Mapping[str, str]] | None = None) -> dict[str, frozenset[str]]:
    """
        Arguments the project (`[rule:<id>]`) or the command line (`--override`) sets, by rule ID: `.editorconfig`
        never changes them (plan 36, POLISH-04).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        argument_overrides : Mapping[str, Mapping[str, str]] | None
            Raw argument values by rule ID or alias (`--override`).

        Returns
        ----------
        dict[str, frozenset[str]]
            Argument names by rule ID.
    """
    selection: RulesetSelection = config_rulesets(catalog, config)
    fixed: dict[str, set[str]] = {rule_id: set(settings.arguments) for rule_id, settings in rule_settings(catalog, config, selection).items()}
    for name, values in (argument_overrides or {}).items():
        try:
            fixed.setdefault(catalog.get(name, selection=selection).id, set()).update(values)
        except (BareRuleIdError, UnknownSelectorError):
            continue
    return {rule_id: frozenset(names) for rule_id, names in fixed.items()}


def build_plan(
        catalog: RuleCatalog,
        config: ProjectConfig,
        *,
        only: Iterable[str] = (),
        argument_overrides: Mapping[str, Mapping[str, str]] | None = None,
        primitives: Registry[Primitive] | None = None,
        languages: Iterable[str] | None = None,
        editorconfig: Mapping[str, Mapping[str, str]] | None = None,
        notices: Iterable[str] = (),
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
        primitives : Registry[Primitive] | None
            Primitives of the run (None: those of the addons the catalog was loaded with, else vanilla).
        languages : Iterable[str] | None
            Checked languages (`[jccs] languages`): the rules of the other languages are never bound, run nor counted
            (None: every language).
        editorconfig : Mapping[str, Mapping[str, str]] | None
            Raw argument values from `.editorconfig` by rule ID (`engine/editorconfig.py`, plan 36 POLISH-04), below
            `[rule:<id>]` and `--override`; None for none.
        notices : Iterable[str]
            Warnings of the steps before the plan (the `.editorconfig` notices), put first in `ActivePlan.warnings`.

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
    ignored: frozenset[str] = skipped_packages(catalog, config)
    if primitives is None:
        primitives = catalog.addons.primitives if catalog.addons is not None else PRIMITIVE_REGISTRY
    try:
        overrides: dict[str, Mapping[str, str]] = {catalog.get(name, selection=selection).id: values for name, values in (argument_overrides or {}).items()}
    except BareRuleIdError as error:
        raise UsageError(f"--override: {error_message(error)}", error.hint) from None
    try:
        only_selected: set[SelectedRule] = _resolve_all(catalog, only, None, selection)
    except BareRuleIdError as error:
        raise UsageError(f"--only: {error_message(error)}", error.hint) from None
    unresolved: list[str] = []
    enabled: set[SelectedRule] = _resolve_all(catalog, config.enable, config.source, selection, ignored, unresolved)
    disabled: set[SelectedRule] = _resolve_all(catalog, config.disable, config.source, selection, ignored, unresolved)
    resolved_overrides: tuple[ResolvedOverride, ...] = tuple(
        ResolvedOverride(item.glob, frozenset(_resolve_all(catalog, item.enable, config.source, selection, ignored, unresolved)),
                         frozenset(_resolve_all(catalog, item.disable, config.source, selection, ignored, unresolved)))
        for item in config.overrides
    )
    warnings: list[str] = [*notices, *(
        f"selector '{selector}' matches no loaded rule; ignored while the addon(s) {', '.join(sorted(ignored))} are not loaded"
        for selector in dict.fromkeys(unresolved)
    )]
    active: list[BoundRule] = []
    dormant: list[BoundRule] = []
    override_enabled: set[str] = {selected.rule_id for item in resolved_overrides for selected in item.enable}
    checked: frozenset[str] | None = frozenset(languages) if languages is not None else None
    for rule in catalog.rules.values():
        if checked is not None and rule.language not in checked:
            continue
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
        bound: BoundRule = _bind_rule(rule, settings.get(rule.id), overrides.get(rule.id, {}), config, check_filter, disabled_checks, primitives,
                                      (editorconfig or {}).get(rule.id))
        bound = _with_addon(bound, catalog)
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
    fixers: Mapping[str, Any] = catalog.addons.fixers if catalog.addons is not None and len(catalog.addons) else MappingProxyType({})
    return ActivePlan(tuple(active), tuple(dormant), resolved_overrides, layer, tuple(warnings), selection, fixers,
                      rename_public=config.rename_public)
