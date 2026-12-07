import difflib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.editor import IniEditor
from sources.configs.ini import IniDocument, parse_ini
from sources.configs.project import (
    ProjectConfig,
    RuleSettings,
    ensure_project_directory,
    find_project_root,
    load_project_config,
)
from sources.constants import CHECK_SETTING_KEYS, CONFIG_FILE_NAME, IDENTIFIER_PATTERN, RULE_SETTING_KEYS
from sources.engine.examples import ExampleResult, run_rule_examples
from sources.engine.plan import build_plan
from sources.enums import ExitCode
from sources.errors.base import JccsError
from sources.errors.config import IniSyntaxError, RuleDefinitionError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UnknownRuleError, UsageError, ValueConversionError
from sources.outputs.report import write_atomically
from sources.outputs.terminal.style import Style
from sources.rules.arguments import ArgumentSpec
from sources.rules.catalog import BUILTIN_RULES_DIRECTORY, RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from sources.rules.template import render_rule_skeleton
from sources.services import Services
from sources.subcommands.rule.render import (
    RuleState,
    argument_text,
    render_rule_json,
    render_rule_text,
    render_rules_json,
    render_rules_text,
)


# Action flags of `rule`, at most one per run; `list` is the default (plan 02, section 5).
ACTIONS: tuple[str, ...] = (
    "list", "create", "show", "set", "enable", "disable", "delete", "validate", "reset", "duplicate", "export",
    "import_rule", "search",
)

# Actions that accept `--category`.
CATEGORY_ACTIONS: frozenset[str] = frozenset({"list", "search"})

# Actions that accept `--json`.
JSON_ACTIONS: frozenset[str] = frozenset({"list", "show", "search", "validate"})

# Prefix of per-rule sections of the project config.
RULE_SECTION: str = "rule:"


@dataclass(frozen=True, slots=True)
class Workspace:
    """
        The project the `rule` subcommand works on.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        config_file : Path
            Project config file (`.JCCS/.jccs.ini`).
        config : ProjectConfig
            Loaded project config.
        rules_directory : Path
            Directory of the custom rules.
    """

    root: Path
    config_file: Path
    config: ProjectConfig
    rules_directory: Path

    def custom_file(self, category: str, name: str) -> Path:
        """
            Location of a custom rule file.

            Parameters
            ----------
            category : str
                Category of the rule.
            name : str
                Name of the rule.

            Returns
            ----------
            Path
                The file path.
        """
        return self.rules_directory / category / f"{name}.ini"


def _open_workspace(services: Services) -> Workspace:
    """
        Find the project of the working directory, create `.JCCS` when missing and load its config.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        Workspace
            The workspace.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
        ProjectEnvironmentError
            `.JCCS` cannot be created.
    """
    root: Path = find_project_root(services.cwd)
    builtin: RuleCatalog = RuleCatalog.load()
    directory: Path = ensure_project_directory(root, builtin.rules.values())
    config: ProjectConfig = load_project_config(directory)
    rules_directory: Path = config.custom_rules_directory or directory / "rules"
    return Workspace(root, directory / CONFIG_FILE_NAME, config, rules_directory)


def _catalog(workspace: Workspace) -> RuleCatalog:
    """
        Built-in and custom rules of the project.

        Parameters
        ----------
        workspace : Workspace
            The project.

        Returns
        ----------
        RuleCatalog
            The catalog.

        Raises
        ----------
        RuleDefinitionError
            A rule file is invalid.
        IniSyntaxError
            A rule file breaks the INI dialect.
    """
    return RuleCatalog.load([workspace.rules_directory])


def _find(catalog: RuleCatalog, category: str, name: str) -> RuleDefinition:
    """
        Rule named by a `<category> <rule>` pair.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        UnknownRuleError
            No rule has this ID.
    """
    rule_id: str = f"{category}/{name}"
    rule: RuleDefinition | None = catalog.rules.get(rule_id)
    if rule is None:
        raise UnknownRuleError(rule_id, difflib.get_close_matches(rule_id, list(catalog.rules), n=2))
    return rule


def _check_identifier(value: str, what: str) -> None:
    """
        Require a snake_case category or rule name.

        Parameters
        ----------
        value : str
            The name.
        what : str
            "category" or "rule name".

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            The name is not snake_case.
    """
    if not IDENTIFIER_PATTERN.fullmatch(value):
        raise UsageError(f"Invalid {what} '{value}'.", "Use snake_case: lowercase letters, digits and underscores, starting with a letter.")


def _builtin_names() -> frozenset[str]:
    """
        Names of the built-in rules (custom rules may not reuse them, RULE-10).

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return frozenset(path.stem for path in BUILTIN_RULES_DIRECTORY.glob("*/*.ini"))


def _configured(config: ProjectConfig, rule: RuleDefinition) -> dict[str, str]:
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
    settings: RuleSettings | None = _settings(config, rule)
    if settings is None:
        return {}
    values: dict[str, str] = dict(settings.arguments)
    if settings.enabled is not None:
        values["enabled"] = "true" if settings.enabled else "false"
    if settings.severity is not None:
        values["severity"] = settings.severity.value
    if settings.include:
        values["include"] = ", ".join(settings.include)
    if settings.exclude:
        values["exclude"] = ", ".join(settings.exclude)
    for check_id, enabled in settings.check_enabled.items():
        values[f"check.{check_id}.enabled"] = "true" if enabled else "false"
    for check_id, severity in settings.check_severity.items():
        values[f"check.{check_id}.severity"] = severity.value
    return values


def _settings(config: ProjectConfig, rule: RuleDefinition) -> RuleSettings | None:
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


def _section_name(config: ProjectConfig, rule: RuleDefinition) -> str:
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


def _states(workspace: Workspace, catalog: RuleCatalog) -> list[RuleState]:
    """
        Every rule with its state in the project.

        Parameters
        ----------
        workspace : Workspace
            The project.
        catalog : RuleCatalog
            Known rules.

        Returns
        ----------
        list[RuleState]
            The states, sorted by rule ID.
    """
    active: set[str] = {bound.rule.id for bound in build_plan(catalog, workspace.config).rules}
    return [RuleState(rule, rule.id in active, _configured(workspace.config, rule)) for rule in catalog.rules.values()]


def _edit_config(workspace: Workspace, change: Any) -> None:
    """
        Apply a change to the project config with the line editor, then reload it; the file is restored when
        the result is invalid.

        Parameters
        ----------
        workspace : Workspace
            The project.
        change : Any
            Callable receiving the IniEditor.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ConfigError
            The edited config is invalid (the file is left unchanged).
        ProjectEnvironmentError
            The config file cannot be read or written.
    """
    try:
        original: str = workspace.config_file.read_text(encoding="utf-8")
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot read '{workspace.config_file}': {error.strerror}.") from None
    editor: IniEditor = IniEditor(original)
    change(editor)
    write_atomically(workspace.config_file, editor.text())
    try:
        load_project_config(workspace.config_file.parent)
    except JccsError:
        write_atomically(workspace.config_file, original)
        raise


def _validate_setting(rule: RuleDefinition, key: str, value: str) -> None:
    """
        Check that a key can be set for a rule and that its value is valid.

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
    try:
        spec.coerce(value)
    except ValueConversionError as error:
        raise UsageError(f"Invalid value '{error.raw}' for '{key}' of rule '{rule.id}': {error.reason}.") from None


def _fixture_paths(text: str, display: str) -> list[str]:
    """
        Fixture files referenced by a rule file.

        Parameters
        ----------
        text : str
            Rule file content.
        display : str
            File name for error messages.

        Returns
        ----------
        list[str]
            Relative fixture paths.

        Raises
        ----------
        IniSyntaxError
            The text breaks the INI dialect.
    """
    document: IniDocument = parse_ini(text, display)
    return [section.text("fixture") for section in document.sections.values() if section.text("fixture")]  # type: ignore[misc]


def _install_rule(text: str, source_directory: Path, target: Path) -> None:
    """
        Write a custom rule file and copy the fixtures it references.

        Parameters
        ----------
        text : str
            Rule file content.
        source_directory : Path
            Directory the fixtures are read from.
        target : Path
            Destination rule file.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            A file cannot be read or written.
    """
    write_atomically(target, text)
    for fixture in _fixture_paths(text, str(target)):
        source: Path = source_directory / fixture
        destination: Path = target.parent / fixture
        if source.resolve() == destination.resolve():
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot copy fixture '{source}': {error.strerror}.") from None


def _require_new(path: Path) -> None:
    """
        Refuse to overwrite an existing file (exit 4, plan 02 section 5).

        Parameters
        ----------
        path : Path
            Destination.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            The file exists.
    """
    if path.exists():
        raise ProjectEnvironmentError(f"'{path}' already exists.", "Delete it first, or choose another name.")


def _read_rule_file(path: Path) -> tuple[str, str, str]:
    """
        Read a rule file and find its category and name from its `id`.

        Parameters
        ----------
        path : Path
            The rule file.

        Returns
        ----------
        tuple[str, str, str]
            (content, category, name).

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be read.
        RuleDefinitionError
            The file has no valid `id`.
        IniSyntaxError
            The file breaks the INI dialect.
    """
    try:
        text: str = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectEnvironmentError(f"Cannot read '{path}': {error}.") from None
    document: IniDocument = parse_ini(text, str(path))
    section = document.sections.get("rule")
    rule_id: str = (section.text("id") if section is not None else None) or ""
    category, _, name = rule_id.partition("/")
    if not IDENTIFIER_PATTERN.fullmatch(category) or not IDENTIFIER_PATTERN.fullmatch(name):
        raise RuleDefinitionError(f"Invalid or missing rule id '{rule_id}'.", "Expected 'id = <category>/<name>' in [rule].", path=str(path))
    return text, category, name


def _section_names(editor: IniEditor) -> list[str]:
    """
        Names of the sections of an edited document.

        Parameters
        ----------
        editor : IniEditor
            The editor.

        Returns
        ----------
        list[str]
            The section names, in order.
    """
    return [line.strip()[1:-1].strip() for line in editor.lines if line.startswith("[") and line.strip().endswith("]")]


class RuleActions:
    """
        Implementation of the actions of `jccs rule` (plan 02, section 5; plan 03, sections 11-13).

        Attributes
        ----------
        services : Services
            Process seams.
        flags : CommandArguments
            Parsed `rule` flags.
        style : Style
            Colour adapter of stdout.
    """

    def __init__(self, services: Services, flags: CommandArguments, style: Style) -> None:
        """
            Prepare the actions.

            Parameters
            ----------
            services : Services
                Process seams.
            flags : CommandArguments
                Parsed `rule` flags.
            style : Style
                Colour adapter of stdout.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.flags: CommandArguments = flags
        self.style: Style = style

    def _out(self, text: str) -> None:
        """
            Print the result of the action on stdout.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            None
                Nothing.
        """
        self.services.stdout.write(text if text.endswith("\n") else text + "\n")

    def _path(self, value: Any) -> Path:
        """
            Path argument resolved against the working directory.

            Parameters
            ----------
            value : Any
                Path value of a flag.

            Returns
            ----------
            Path
                The resolved path.
        """
        return self.services.cwd / Path(value)

    def list(self, workspace: Workspace, keyword: str | None = None) -> ExitCode:
        """
            `--list` / `--search`: rules of the project, optionally filtered by category and keyword.

            Parameters
            ----------
            workspace : Workspace
                The project.
            keyword : str | None
                Search keyword (case-insensitive, in ID, code, aliases, title, summary and tags).

            Returns
            ----------
            ExitCode
                Always OK.
        """
        catalog: RuleCatalog = _catalog(workspace)
        category: str | None = self.flags["category"].value
        if category is not None and category not in catalog.categories:
            raise UsageError(f"Unknown category '{category}'.", "Categories: " + ", ".join(catalog.categories) + ".")
        states: list[RuleState] = []
        for state in _states(workspace, catalog):
            rule: RuleDefinition = state.rule
            if category is not None and rule.category != category:
                continue
            if keyword is not None:
                haystack: str = " ".join((*rule.selectors, rule.title, rule.summary, *rule.tags)).lower()
                if keyword.lower() not in haystack:
                    continue
            states.append(state)
        if self.flags["json"].is_called:
            self._out(render_rules_json(states))
        else:
            self._out(render_rules_text(states, self.style, with_arguments=keyword is None))
        return ExitCode.OK

    def show(self, workspace: Workspace, category: str, name: str) -> ExitCode:
        """
            `--show`: everything about one rule.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        catalog: RuleCatalog = _catalog(workspace)
        rule: RuleDefinition = _find(catalog, category, name)
        state: RuleState = next(item for item in _states(workspace, catalog) if item.rule.id == rule.id)
        self._out(render_rule_json(state) if self.flags["json"].is_called else render_rule_text(state, self.style))
        return ExitCode.OK

    def create(self, workspace: Workspace, category: str, name: str) -> ExitCode:
        """
            `--create`: write a new custom rule skeleton (valid, in preview) and print its path.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        _check_identifier(category, "category")
        _check_identifier(name, "rule name")
        if name in _builtin_names():
            raise UsageError(f"'{name}' is the name of a built-in rule.", "Custom rules cannot reuse built-in rule names; choose another name.")
        target: Path = workspace.custom_file(category, name)
        _require_new(target)
        write_atomically(target, render_rule_skeleton(category, name))
        self._out(str(target))
        return ExitCode.OK

    def set(self, workspace: Workspace, category: str, name: str, key: str, value: str) -> ExitCode:
        """
            `--set`: persist a rule argument (or universal key) in the project config.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.
            key : str
                Argument or key.
            value : str
                Raw value.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        rule: RuleDefinition = _find(_catalog(workspace), category, name)
        _validate_setting(rule, key, value)
        section: str = _section_name(workspace.config, rule)
        _edit_config(workspace, lambda editor: editor.set(section, key, value))
        self._out(f"[{section}] {key} = {value}  ({workspace.config_file})")
        return ExitCode.OK

    def toggle(self, workspace: Workspace, category: str, name: str, enabled: bool) -> ExitCode:
        """
            `--enable` / `--disable`: turn a rule on or off for the project.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.
            enabled : bool
                New state.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        return self.set(workspace, category, name, "enabled", "true" if enabled else "false")

    def delete(self, workspace: Workspace, category: str, name: str) -> ExitCode:
        """
            `--delete`: remove a custom rule file and its project settings.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        target: Path = workspace.custom_file(category, name)
        if not target.is_file():
            if (BUILTIN_RULES_DIRECTORY / category / f"{name}.ini").is_file():
                raise UsageError(f"'{category}/{name}' is a built-in rule and cannot be deleted.", f"Turn it off with: rule --disable {category} {name}")
            raise UnknownRuleError(f"{category}/{name}")
        try:
            target.unlink()
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot delete '{target}': {error.strerror}.") from None
        self._remove_settings(workspace, f"{category}/{name}")
        self._out(f"deleted {target}")
        return ExitCode.OK

    def _remove_settings(self, workspace: Workspace, rule_id: str) -> None:
        """
            Remove the config section of a rule (written with its ID).

            Parameters
            ----------
            workspace : Workspace
                The project.
            rule_id : str
                Rule ID.

            Returns
            ----------
            None
                Nothing.
        """
        sections: list[str] = [RULE_SECTION + written for written in workspace.config.rules if written == rule_id]
        if sections:
            _edit_config(workspace, lambda editor: [editor.remove_section(section) for section in sections])

    def reset(self, workspace: Workspace, category: str, name: str) -> ExitCode:
        """
            `--reset`: bring a rule back to what `--create` produced (custom rule file re-rendered) and remove
            every value set for it in the project config.

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        target: Path = workspace.custom_file(category, name)
        builtin: bool = (BUILTIN_RULES_DIRECTORY / category / f"{name}.ini").is_file()
        if not target.is_file() and not builtin:
            raise UnknownRuleError(f"{category}/{name}")
        rule_id: str = f"{category}/{name}"
        selectors: tuple[str, ...] = (rule_id,)
        if builtin:
            selectors = RuleCatalog.load().get(rule_id).selectors
        if target.is_file():
            write_atomically(target, render_rule_skeleton(category, name))
        sections: list[str] = [RULE_SECTION + written for written in workspace.config.rules if written in selectors]
        if sections:
            _edit_config(workspace, lambda editor: [editor.remove_section(section) for section in sections])
        self._out(f"reset {rule_id}" + (f" ({target} re-rendered)" if target.is_file() else ""))
        return ExitCode.OK

    def duplicate(self, workspace: Workspace, category: str, name: str, new_name: str) -> ExitCode:
        """
            `--duplicate`: copy a rule under a new name in the same category, as a custom rule (its Epitech
            reference, code and aliases are cleared so that selectors stay unique).

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.
            new_name : str
                Name of the copy.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        _check_identifier(new_name, "rule name")
        if new_name in _builtin_names():
            raise UsageError(f"'{new_name}' is the name of a built-in rule.", "Choose another name.")
        rule: RuleDefinition = _find(_catalog(workspace), category, name)
        target: Path = workspace.custom_file(category, new_name)
        _require_new(target)
        source: Path = Path(rule.source)
        editor: IniEditor = IniEditor(source.read_text(encoding="utf-8"))
        editor.set("rule", "id", f"{category}/{new_name}")
        editor.set("rule", "code", "")
        editor.set("rule", "aliases", "")
        if editor.has_section("epitech"):
            editor.set("epitech", "ref", "")
        text: str = editor.text()
        load_rule_text(text, category, new_name, base_directory=source.parent.parent)
        _install_rule(text, source.parent, target)
        self._out(str(target))
        return ExitCode.OK

    def export(self, workspace: Workspace, category: str, name: str, destination: Any) -> ExitCode:
        """
            `--export`: write the rule definition with its effective argument values (project config applied).

            Parameters
            ----------
            workspace : Workspace
                The project.
            category : str
                Category.
            name : str
                Rule name.
            destination : Any
                Destination path.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        rule: RuleDefinition = _find(_catalog(workspace), category, name)
        target: Path = self._path(destination)
        _require_new(target)
        editor: IniEditor = IniEditor(Path(rule.source).read_text(encoding="utf-8"))
        configured: dict[str, str] = _configured(workspace.config, rule)
        for argument in rule.arguments:
            if argument in configured:
                editor.set(f"argument:{argument}", "default", configured[argument])
        header: list[str] = [f"# Exported by jccs from {rule.source}", f"# with the argument values of {workspace.config_file}."]
        exported: RuleDefinition = load_rule_text(editor.text(), category, name, base_directory=Path(rule.source).parent.parent)
        failing: list[str] = [result.example_id for result in run_rule_examples(exported) if not result.passed]
        for example_id in failing:
            for section in [section for section in list(_section_names(editor)) if section == f"example:{example_id}" or section.startswith(f"example:{example_id}:")]:
                editor.remove_section(section)
            header.append(f"# Example '{example_id}' was removed: it does not match the exported values.")
        kinds: set[str] = {example.kind.value for example in exported.examples if example.id not in failing}
        if failing and exported.status.value == "stable" and kinds != {"good", "bad"}:
            editor.set("rule", "status", "preview")
            header.append("# Status set to preview: a stable rule needs a good and a bad example.")
        editor.lines[0:0] = [*header, ""]
        write_atomically(target, editor.text())
        self._out(str(target))
        return ExitCode.OK

    def import_rule(self, workspace: Workspace, source_value: Any) -> ExitCode:
        """
            `--import`: validate an external rule file and install it as a custom rule (with its fixtures).

            Parameters
            ----------
            workspace : Workspace
                The project.
            source_value : Any
                Path of the rule file.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        source: Path = self._path(source_value)
        text, category, name = _read_rule_file(source)
        if name in _builtin_names():
            raise UsageError(f"'{name}' is the name of a built-in rule.", "Rename the rule (id) before importing it.")
        imported: RuleDefinition = load_rule_text(text, category, name, base_directory=source.parent.parent)
        target: Path = workspace.custom_file(category, name)
        _require_new(target)
        RuleCatalog([*_catalog(workspace).rules.values(), imported])
        _install_rule(text, source.parent, target)
        self._out(str(target))
        return ExitCode.OK

    def validate(self, path_value: Any) -> ExitCode:
        """
            `--validate`: check a rule file (schema 2) and run its examples. Prints "path: valid", or one
            "path:line: message" per problem.

            Parameters
            ----------
            path_value : Any
                Path of the rule file.

            Returns
            ----------
            ExitCode
                OK when valid, CONFIG when invalid.
        """
        path: Path = self._path(path_value)
        problems: list[dict[str, Any]] = []
        try:
            text, category, name = _read_rule_file(path)
            if path.stem != name:
                problems.append({"line": None, "message": f"the file must be named {name}.ini to match id {category}/{name}", "hint": None})
            rule: RuleDefinition = load_rule_text(text, category, name, base_directory=path.parent.parent)
            results: list[ExampleResult] = run_rule_examples(rule)
            for result in results:
                for problem in result.problems:
                    problems.append({"line": None, "message": f"example '{result.example_id}': {problem}", "hint": None})
        except (RuleDefinitionError, IniSyntaxError) as error:
            problems.append({"line": error.line, "message": str(error.args[0]) if error.args else "invalid rule", "hint": error.hint})
        if self.flags["json"].is_called:
            self._out(json.dumps({"schema_version": 1, "path": str(path), "valid": not problems, "problems": problems}, indent=2))
        elif not problems:
            self._out(f"{path}: valid")
        else:
            for problem in problems:
                location: str = f"{path}:{problem['line']}" if problem["line"] else str(path)
                self._out(f"{location}: {problem['message']}" + (f" ({problem['hint']})" if problem["hint"] else ""))
        return ExitCode.OK if not problems else ExitCode.CONFIG


def _selected_action(flags: CommandArguments) -> str:
    """
        The action of the command line (`list` when none is given), after checking the modifiers.

        Parameters
        ----------
        flags : CommandArguments
            Parsed `rule` flags.

        Returns
        ----------
        str
            The action name.

        Raises
        ----------
        UsageError
            `--category` or `--json` used with an action that does not accept it.
    """
    action: str = next((name for name in ACTIONS if flags[name].is_called), "list")
    if flags["category"].is_called and action not in CATEGORY_ACTIONS:
        raise UsageError("--category only applies to --list and --search.")
    if flags["json"].is_called and action not in JSON_ACTIONS:
        raise UsageError("--json only applies to --list, --show, --search and --validate.")
    return action


def run_rule(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs rule`: run the selected action on the project of the working directory.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            The exit code.

        Raises
        ----------
        JccsError
            Usage, configuration or environment errors.
    """
    flags: CommandArguments = arguments.command
    action: str = _selected_action(flags)
    style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    actions: RuleActions = RuleActions(services, flags, style)
    if action == "validate":
        return actions.validate(flags["validate"].value[0] if isinstance(flags["validate"].value, tuple) else flags["validate"].value)
    workspace: Workspace = _open_workspace(services)
    value: Any = flags[action].value
    match action:
        case "list":
            return actions.list(workspace)
        case "search":
            return actions.list(workspace, value)
        case "show":
            return actions.show(workspace, *value)
        case "create":
            return actions.create(workspace, *value)
        case "set":
            return actions.set(workspace, *value)
        case "enable" | "disable":
            return actions.toggle(workspace, *value, enabled=action == "enable")
        case "delete":
            return actions.delete(workspace, *value)
        case "reset":
            return actions.reset(workspace, *value)
        case "duplicate":
            return actions.duplicate(workspace, *value)
        case "export":
            return actions.export(workspace, *value)
        case "import_rule":
            return actions.import_rule(workspace, value[0] if isinstance(value, tuple) else value)
    raise UsageError(f"Unknown action '{action}'.")
