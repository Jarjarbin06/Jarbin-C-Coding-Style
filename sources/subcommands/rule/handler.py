import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs import custom_rules, rule_settings
from sources.configs.editor import edit_config_file
from sources.configs.project import ProjectConfig, ensure_project_directory, find_project_root, load_project_config
from sources.constants import CONFIG_FILE_NAME
from sources.engine.plan import build_plan
from sources.enums import ExitCode
from sources.errors.usage import UsageError
from sources.outputs.terminal.style import Style
from sources.rules.catalog import RuleCatalog, matches_keyword
from sources.rules.definition import RuleDefinition
from sources.rules.validation import RuleValidation, validate_rule_file
from sources.services import Services
from sources.subcommands.rule.render import RuleState, render_rule_json, render_rule_text, render_rules_json, render_rules_text


# Action flags of `rule`, at most one per run; `list` is the default (plan 02, section 5).
ACTIONS: tuple[str, ...] = (
    "list", "create", "show", "set", "enable", "disable", "delete", "validate", "reset", "duplicate", "export",
    "import_rule", "search",
)

# Actions that accept `--category`.
CATEGORY_ACTIONS: frozenset[str] = frozenset({"list", "search"})

# Actions that accept `--json`.
JSON_ACTIONS: frozenset[str] = frozenset({"list", "show", "search", "validate"})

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
    active: list[str] = [bound.rule.id for bound in build_plan(catalog, workspace.config).rules]
    return rule_settings.rule_states(catalog, workspace.config, active)


def _edit_config(workspace: Workspace, change: Any) -> None:
    """
        Apply a change to the project config (sources/configs/editor.py:edit_config_file).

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
    edit_config_file(workspace.config_file, change)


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
        states: list[RuleState] = [
            state for state in _states(workspace, catalog)
            if (category is None or state.rule.category == category) and (keyword is None or matches_keyword(state.rule, keyword))
        ]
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
        rule: RuleDefinition = custom_rules.find_rule(catalog, category, name)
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
        self._out(str(custom_rules.create_rule(workspace.rules_directory, category, name)))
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
        rule: RuleDefinition = custom_rules.find_rule(_catalog(workspace), category, name)
        rule_settings.validate_setting(rule, key, value)
        section: str = rule_settings.section_name(workspace.config, rule)
        _edit_config(workspace, lambda editor: rule_settings.set_setting(editor, workspace.config, rule, key, value))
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
        target: Path = custom_rules.delete_rule(workspace.rules_directory, category, name)
        self._remove_settings(workspace, (f"{category}/{name}",))
        self._out(f"deleted {target}")
        return ExitCode.OK

    def _remove_settings(self, workspace: Workspace, selectors: tuple[str, ...]) -> None:
        """
            Remove the config sections of a rule written with one of some selectors.

            Parameters
            ----------
            workspace : Workspace
                The project.
            selectors : tuple[str, ...]
                The selectors (the rule ID, plus the aliases of a built-in rule).

            Returns
            ----------
            None
                Nothing.
        """
        if rule_settings.rule_sections(workspace.config, selectors):
            _edit_config(workspace, lambda editor: rule_settings.reset_rule(editor, workspace.config, selectors))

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
        selectors: tuple[str, ...] = custom_rules.reset_selectors(workspace.rules_directory, category, name)
        target: Path | None = custom_rules.reset_rule_file(workspace.rules_directory, category, name)
        self._remove_settings(workspace, selectors)
        self._out(f"reset {category}/{name}" + (f" ({target} re-rendered)" if target is not None else ""))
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
        self._out(str(custom_rules.duplicate_rule(workspace.rules_directory, lambda: _catalog(workspace), category, name, new_name)))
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
        catalog: RuleCatalog = _catalog(workspace)
        rule: RuleDefinition = custom_rules.find_rule(catalog, category, name)
        configured: dict[str, str] = rule_settings.configured_values(workspace.config, rule)
        self._out(str(custom_rules.export_rule(catalog, category, name, configured, workspace.config_file, self._path(destination))))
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
        self._out(str(custom_rules.import_rule(workspace.rules_directory, lambda: _catalog(workspace), self._path(source_value))))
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
        result: RuleValidation = validate_rule_file(self._path(path_value))
        path: Path = result.path
        if self.flags["json"].is_called:
            self._out(json.dumps(result.payload(), indent=2))
        elif result.valid:
            self._out(f"{path}: valid")
        else:
            for problem in result.problems:
                location: str = f"{path}:{problem['line']}" if problem["line"] else str(path)
                self._out(f"{location}: {problem['message']}" + (f" ({problem['hint']})" if problem["hint"] else ""))
        return ExitCode.OK if result.valid else ExitCode.CONFIG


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
