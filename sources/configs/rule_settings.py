import difflib
from collections.abc import Iterable

from sources.configs.editor import IniEditor
from sources.configs.project import ProjectConfig, RuleSettings
from sources.constants import CHECK_SETTING_KEYS, RULE_SETTING_KEYS
from sources.errors.usage import UsageError, ValueConversionError
from sources.rules.arguments import ArgumentSpec, split_list
from sources.rules.catalog import RuleCatalog, rule_in_scope
from sources.rules.definition import RuleDefinition
from sources.rules.payload import RuleState
from sources.rules.rulesets import RulesetSelection


# Prefix of per-rule sections of the project config.
RULE_SECTION: str = "rule:"

# Prefix of path-scoped override sections of the project config.
OVERRIDE_SECTION: str = "override:"

# Keys of an `[override:<glob>]` section that hold selectors.
OVERRIDE_LIST_KEYS: tuple[str, ...] = ("enable", "disable")

# Separator of the items of a list value written by the UI and `rule --set`.
LIST_SEPARATOR: str = ", "


def rule_settings_of(config: ProjectConfig, rule: RuleDefinition) -> RuleSettings | None:
    """
        `[rule:<id>]` section of a rule (written with its ID or one of its aliases).

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        RuleSettings | None
            The settings, or None when the rule is not configured.
    """
    for written, settings in config.rules.items():
        if written in rule.selectors:
            return settings
    return None


def configured_values(config: ProjectConfig, rule: RuleDefinition) -> dict[str, str]:
    """
        Raw values set for a rule in the project config, by key.

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        dict[str, str]
            The values (arguments and universal keys).
    """
    settings: RuleSettings | None = rule_settings_of(config, rule)
    if settings is None:
        return {}
    values: dict[str, str] = dict(settings.arguments)
    if settings.enabled is not None:
        values["enabled"] = "true" if settings.enabled else "false"
    if settings.severity is not None:
        values["severity"] = settings.severity.value
    if settings.include:
        values["include"] = LIST_SEPARATOR.join(settings.include)
    if settings.exclude:
        values["exclude"] = LIST_SEPARATOR.join(settings.exclude)
    for check_id, enabled in settings.check_enabled.items():
        values[f"check.{check_id}.enabled"] = "true" if enabled else "false"
    for check_id, severity in settings.check_severity.items():
        values[f"check.{check_id}.severity"] = severity.value
    return values


def rule_states(catalog: RuleCatalog, config: ProjectConfig, active: Iterable[str], selection: RulesetSelection | None = None) -> list[RuleState]:
    """
        Every rule of every set with its state in the project (`rule --list`).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        active : Iterable[str]
            IDs of the rules of the active plan (`build_plan(catalog, config).rules`).
        selection : RulesetSelection | None
            Selected sets (None: the default sets); rules of other sets are `not selected`.

        Returns
        ----------
        list[RuleState]
            The states, sorted by rule ID.
    """
    running: set[str] = set(active)
    chosen: RulesetSelection = selection or catalog.selection()
    return [RuleState(rule, rule.id in running, configured_values(config, rule), rule_in_scope(rule, chosen)) for rule in catalog.rules.values()]


def section_name(config: ProjectConfig, rule: RuleDefinition) -> str:
    """
        Name of the config section of a rule: the existing one, or `rule:<id>`.

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        str
            The section name.
    """
    for written in config.rules:
        if written in rule.selectors:
            return RULE_SECTION + written
    return RULE_SECTION + rule.id


def setting_spec(rule: RuleDefinition, key: str) -> ArgumentSpec:
    """
        Specification of a key of a `[rule:<id>]` section: an argument, a universal key or `check.<id>.<key>`.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        key : str
            The key.

        Returns
        ----------
        ArgumentSpec
            Its specification.

        Raises
        ----------
        UsageError
            Unknown key.
    """
    universal: dict[str, ArgumentSpec] = {spec.name: spec for spec in RULE_SETTING_KEYS}
    spec: ArgumentSpec | None = rule.arguments.get(key) or universal.get(key)
    if key.startswith("check."):
        parts: list[str] = key.split(".")
        check_specs: dict[str, ArgumentSpec] = {item.name: item for item in CHECK_SETTING_KEYS}
        if len(parts) != 3 or parts[1] not in {check.id for check in rule.checks} or parts[2] not in check_specs:
            checks: str = ", ".join(check.id for check in rule.checks)
            raise UsageError(f"Invalid key '{key}' for rule '{rule.id}'.", f"Expected check.<check_id>.enabled or check.<check_id>.severity; checks: {checks}.")
        spec = check_specs[parts[2]]
    if spec is None:
        known: list[str] = [*rule.arguments, *universal]
        matches: list[str] = difflib.get_close_matches(key, known, n=1)
        raise UsageError(f"Rule '{rule.id}' has no argument '{key}'.", f"Did you mean '{matches[0]}'?" if matches else f"Arguments: {', '.join(rule.arguments) or 'none'}.")
    return spec


def validate_setting(rule: RuleDefinition, key: str, value: str) -> None:
    """
        Check that a key can be set for a rule and that its value is valid (`rule --set`, the UI editor).

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        key : str
            Argument name, universal key (enabled, severity, include, exclude) or check.<id>.<key>.
        value : str
            Raw value.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            Unknown key or invalid value.
    """
    spec: ArgumentSpec = setting_spec(rule, key)
    try:
        spec.coerce(value)
    except ValueConversionError as error:
        raise UsageError(f"Invalid value '{error.raw}' for '{key}' of rule '{rule.id}': {error.reason}.") from None


def set_setting(editor: IniEditor, config: ProjectConfig, rule: RuleDefinition, key: str, value: str) -> str:
    """
        Write one key of the section of a rule, after validating it (`rule --set`).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        config : ProjectConfig
            Project config the text was loaded as.
        rule : RuleDefinition
            The rule.
        key : str
            Argument or key.
        value : str
            Raw value.

        Returns
        ----------
        str
            The section written.

        Raises
        ----------
        UsageError
            Unknown key or invalid value.
    """
    validate_setting(rule, key, value)
    section: str = section_name(config, rule)
    editor.set(section, key, value)
    return section


def toggle_rule(editor: IniEditor, config: ProjectConfig, rule: RuleDefinition, enabled: bool) -> str:
    """
        Turn a rule on or off for the project (`rule --enable`, `--disable`).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.
        enabled : bool
            New state.

        Returns
        ----------
        str
            The section written.
    """
    return set_setting(editor, config, rule, "enabled", "true" if enabled else "false")


def toggle_check(editor: IniEditor, config: ProjectConfig, rule: RuleDefinition, check_id: str, enabled: bool) -> str:
    """
        Turn one check of a rule on or off (`rule --set <c> <r> check.<id>.enabled <bool>`).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.
        check_id : str
            The check.
        enabled : bool
            New state.

        Returns
        ----------
        str
            The section written.

        Raises
        ----------
        UsageError
            The rule has no such check.
    """
    return set_setting(editor, config, rule, f"check.{check_id}.enabled", "true" if enabled else "false")


def unset_setting(editor: IniEditor, config: ProjectConfig, rule: RuleDefinition, key: str) -> bool:
    """
        Remove one key from the section of a rule, back to the inherited value (no `jccs rule` command, plan ui/06
        UIR-06); the section is removed when it becomes empty.

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        config : ProjectConfig
            Project config.
        rule : RuleDefinition
            The rule.
        key : str
            The key.

        Returns
        ----------
        bool
            True when the key existed.

        Raises
        ----------
        UsageError
            Unknown key.
    """
    setting_spec(rule, key)
    section: str = section_name(config, rule)
    removed: bool = editor.remove_key(section, key)
    if removed and _section_is_empty(editor, section):
        editor.remove_section(section)
    return removed


def reset_rule(editor: IniEditor, config: ProjectConfig, selectors: Iterable[str]) -> list[str]:
    """
        Remove every section of a rule written with one of its selectors (`rule --reset`, `rule --delete`).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        config : ProjectConfig
            Project config.
        selectors : Iterable[str]
            Names the sections may be written with (the rule ID, plus its aliases for a built-in rule).

        Returns
        ----------
        list[str]
            The sections removed.
    """
    names: set[str] = set(selectors)
    sections: list[str] = [RULE_SECTION + written for written in config.rules if written in names]
    for section in sections:
        editor.remove_section(section)
    return sections


def rule_sections(config: ProjectConfig, selectors: Iterable[str]) -> list[str]:
    """
        Sections of a rule written with one of its selectors (what `reset_rule` removes).

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        selectors : Iterable[str]
            Names the sections may be written with.

        Returns
        ----------
        list[str]
            The section names.
    """
    names: set[str] = set(selectors)
    return [RULE_SECTION + written for written in config.rules if written in names]


def override_selectors(editor: IniEditor, glob: str, key: str) -> list[str]:
    """
        Selectors of the `enable` or `disable` list of an `[override:<glob>]` section.

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        glob : str
            Glob of the section.
        key : str
            `enable` or `disable`.

        Returns
        ----------
        list[str]
            The selectors, empty when the section or the key is missing.
    """
    raw: str | None = editor.get(OVERRIDE_SECTION + glob, key)
    return split_list(raw) if raw else []


def add_override_selector(editor: IniEditor, glob: str, key: str, selector: str) -> bool:
    """
        Add a selector to the `enable` or `disable` list of `[override:<glob>]`, creating the section at the end of
        the file when it does not exist (no `jccs rule` command, plan ui/06 section 6.3).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        glob : str
            Files the override applies to.
        key : str
            `enable` or `disable`.
        selector : str
            Rule code, ID, alias or check selector.

        Returns
        ----------
        bool
            False when the selector was already listed.

        Raises
        ----------
        UsageError
            The key is not `enable` or `disable`, or the glob is empty.
    """
    _check_override(glob, key)
    selectors: list[str] = override_selectors(editor, glob, key)
    if selector in selectors:
        return False
    editor.set(OVERRIDE_SECTION + glob, key, LIST_SEPARATOR.join([*selectors, selector]))
    return True


def remove_override_selector(editor: IniEditor, glob: str, key: str, selector: str) -> bool:
    """
        Remove a selector from the `enable` or `disable` list of `[override:<glob>]`; the key is removed when the
        list becomes empty, and the section when nothing is left in it.

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        glob : str
            Files the override applies to.
        key : str
            `enable` or `disable`.
        selector : str
            The selector as written.

        Returns
        ----------
        bool
            True when the selector was listed.

        Raises
        ----------
        UsageError
            The key is not `enable` or `disable`, or the glob is empty.
    """
    _check_override(glob, key)
    section: str = OVERRIDE_SECTION + glob
    selectors: list[str] = override_selectors(editor, glob, key)
    if selector not in selectors:
        return False
    selectors.remove(selector)
    if selectors:
        editor.set(section, key, LIST_SEPARATOR.join(selectors))
    else:
        editor.remove_key(section, key)
        if _section_is_empty(editor, section):
            editor.remove_section(section)
    return True


def _check_override(glob: str, key: str) -> None:
    """
        Refuse an override key that is not a selector list, or an empty glob.

        Parameters
        ----------
        glob : str
            Glob of the section.
        key : str
            Key.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            Invalid glob or key.
    """
    if not glob.strip() or "[" in glob or "]" in glob:
        raise UsageError(f"Invalid override glob '{glob}'.", "Give a glob such as tests/** or src/gen/*.c.")
    if key not in OVERRIDE_LIST_KEYS:
        raise UsageError(f"Invalid override key '{key}'.", "Expected enable or disable.")


def _section_is_empty(editor: IniEditor, section: str) -> bool:
    """
        Whether a section holds no key (comments and blank lines only).

        Parameters
        ----------
        editor : IniEditor
            Editor of the config text.
        section : str
            Section name.

        Returns
        ----------
        bool
            True when the section has no key, False when it has one or does not exist.
    """
    inside: bool = False
    found: bool = False
    for line in editor.lines:
        stripped: str = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if inside:
                break
            inside = stripped[1:-1].strip() == section
            found = found or inside
            continue
        if inside and stripped and not stripped.startswith(("#", ";")):
            return False
    return found
