import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs import custom_rules, rule_settings
from sources.configs.editor import edit_config_file
from sources.configs.project import ProjectConfig, ensure_project_directory, find_project_root
from sources.constants import CONFIG_FILE_NAME, PACKAGE_SEPARATOR, PROJECT_DIRECTORY_NAME, PROJECT_PACKAGE, RULESETS_JSON_SCHEMA_VERSION
from sources.engine.plan import ActivePlan, build_plan, with_ruleset_flags
from sources.enums import ExitCode
from sources.errors.config import ConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.outputs.terminal.style import Style
from sources.rules.catalog import RuleCatalog, matches_keyword
from sources.rules.definition import RuleDefinition
from sources.rules.rulesets import Ruleset, RulesetSelection
from sources.rules.suppressible import rule_suppressibility, tightened_rules
from sources.rules.validation import RuleValidation, validate_rule_file
from sources.addons.project import load_project
from sources.services import Services
from sources.subcommands.rule.render import RuleState, render_rule_json, render_rule_text, render_rules_json, render_rules_text


# Action flags of `rule`, at most one per run; `list` is the default (plan 02, section 5).
ACTIONS: tuple[str, ...] = (
    "list", "create", "show", "set", "enable", "disable", "delete", "validate", "reset", "duplicate", "export",
    "import_rule", "search", "list_rulesets",
)

# Actions that accept `--category`.
CATEGORY_ACTIONS: frozenset[str] = frozenset({"list", "search"})

# Actions that accept `--language`.
LANGUAGE_ACTIONS: frozenset[str] = frozenset({"create"})

# Actions that only read: outside a project they use the default config and create no `.JCCS` (plan 37, HARDEN-39).
READ_ONLY_ACTIONS: frozenset[str] = frozenset({"list", "show", "search", "export", "list_rulesets"})

# Actions that accept `--json`.
JSON_ACTIONS: frozenset[str] = frozenset({"list", "show", "search", "validate", "list_rulesets"})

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
            Project config file (`.JCCS/jccs.ini`).
        config : ProjectConfig
            Loaded project config.
        rules_directory : Path
            Directory of the custom rules.
        addons : Any
            `AddonSet` of the project (plan 18, section 11.2): its rules are listed and its primitives usable.
    """

    root: Path
    config_file: Path
    config: ProjectConfig
    rules_directory: Path
    addons: Any = None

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


def _open_workspace(services: Services, no_addons: bool = False, read_only: bool = False) -> Workspace:
    """
        Find the project of the working directory, create `.JCCS` when missing and load its config with its addons.
        A read-only action never creates `.JCCS`: without one it uses the default config (plan 37, HARDEN-39).

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.
        read_only : bool
            Whether the action only reads (READ_ONLY_ACTIONS).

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
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not (read_only and not directory.exists()):
        directory = ensure_project_directory(root, RuleCatalog.load().rules.values())
    config, addons = load_project(directory if directory.is_dir() else None, services, no_addons=no_addons)
    rules_directory: Path = config.custom_rules_directory or directory / "rules"
    return Workspace(root, directory / CONFIG_FILE_NAME, config, rules_directory, addons)


def _broken_rule_file(workspace: Workspace, reference: str, error: ConfigError) -> Path | None:
    """
        The custom rule file `rule --delete` names when that very file is the invalid one that stops the catalog from
        loading, so that a broken rule can still be deleted with the command.

        Parameters
        ----------
        workspace : Workspace
            The project.
        reference : str
            `project:<category>/<name>` or `<category>/<name>`.
        error : ConfigError
            Why the catalog did not load.

        Returns
        ----------
        Path | None
            The file, or None when the error is about another file or the reference names no rule file.
    """
    category, separator, name = reference.removeprefix(f"{PROJECT_PACKAGE}{PACKAGE_SEPARATOR}").partition("/")
    if not separator or not category or not name or error.path is None:
        return None
    target: Path = custom_rules.custom_file(workspace.rules_directory, category, name)
    try:
        return target if target.is_file() and Path(error.path).resolve() == target.resolve() else None
    except OSError:
        return None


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
    return RuleCatalog.load([workspace.rules_directory], custom_prefix=workspace.config.custom_prefix, addons=workspace.addons)


def _states(workspace: Workspace, catalog: RuleCatalog) -> list[RuleState]:
    """
        Every rule with its state in the project, whether inline directives may suppress it included (plan 25).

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
    plan: ActivePlan = build_plan(catalog, workspace.config)
    states: list[RuleState] = rule_settings.rule_states(catalog, workspace.config, [bound.rule.id for bound in plan.rules], plan.rulesets)
    tightened: frozenset[str] = tightened_rules(catalog, workspace.config.rules.values())
    return [replace(state, suppressibility=rule_suppressibility(state.rule, tightened, catalog.addons)) for state in states]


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

    def show(self, workspace: Workspace, reference: str) -> ExitCode:
        """
            `--show`: everything about one rule.

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        catalog: RuleCatalog = _catalog(workspace)
        rule: RuleDefinition = custom_rules.find_rule(catalog, reference)
        state: RuleState = next(item for item in _states(workspace, catalog) if item.rule.id == rule.id)
        self._out(render_rule_json(state) if self.flags["json"].is_called else render_rule_text(state, self.style))
        return ExitCode.OK

    def create(self, workspace: Workspace, category: str, name: str, language: str | None = None) -> ExitCode:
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
            language : str | None
                `--language`: language of the rule (None: unset, a C rule).

            Returns
            ----------
            ExitCode
                Always OK.
        """
        self._out(str(custom_rules.create_rule(workspace.rules_directory, category, name, language)))
        return ExitCode.OK

    def set(self, workspace: Workspace, reference: str, key: str, value: str) -> ExitCode:
        """
            `--set`: persist a rule argument (or universal key) in the project config.

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.
            key : str
                Argument or key.
            value : str
                Raw value.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        rule: RuleDefinition = custom_rules.find_rule(_catalog(workspace), reference)
        rule_settings.validate_setting(rule, key, value)
        section: str = rule_settings.section_name(workspace.config, rule)
        _edit_config(workspace, lambda editor: rule_settings.set_setting(editor, workspace.config, rule, key, value))
        self._out(f"[{section}] {key} = {value}  ({workspace.config_file})")
        return ExitCode.OK

    def toggle(self, workspace: Workspace, reference: str, enabled: bool) -> ExitCode:
        """
            `--enable` / `--disable`: turn a rule on or off for the project (a rule of a set that is not selected
            joins the run alone, SET-09).

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.
            enabled : bool
                New state.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        return self.set(workspace, reference, "enabled", "true" if enabled else "false")

    def delete(self, workspace: Workspace, reference: str) -> ExitCode:
        """
            `--delete`: remove a custom rule file and its project settings.

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        try:
            catalog: RuleCatalog = _catalog(workspace)
        except ConfigError as error:
            broken: Path | None = _broken_rule_file(workspace, reference, error)
            if broken is None:
                raise
            try:
                broken.unlink()
            except OSError as failure:
                raise ProjectEnvironmentError(f"Cannot delete '{broken}': {failure.strerror}.") from None
            self._out(f"deleted {broken} (it was invalid: {error.detail.rstrip('.')})")
            return ExitCode.OK
        rule: RuleDefinition = custom_rules.find_rule(catalog, reference)
        target: Path = custom_rules.delete_rule(workspace.rules_directory, catalog, reference)
        self._remove_settings(workspace, rule.selectors)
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
                The selectors (qualified ID, code and aliases).

            Returns
            ----------
            None
                Nothing.
        """
        if rule_settings.rule_sections(workspace.config, selectors):
            _edit_config(workspace, lambda editor: rule_settings.reset_rule(editor, workspace.config, selectors))

    def reset(self, workspace: Workspace, reference: str) -> ExitCode:
        """
            `--reset`: bring a rule back to what `--create` produced (custom rule file re-rendered) and remove
            every value set for it in the project config.

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        rule: RuleDefinition = custom_rules.find_rule(_catalog(workspace), reference)
        target: Path | None = custom_rules.reset_rule_file(workspace.rules_directory, rule)
        self._remove_settings(workspace, custom_rules.reset_selectors(rule))
        self._out(f"reset {rule.id}" + (f" ({target} re-rendered)" if target is not None else ""))
        return ExitCode.OK

    def duplicate(self, workspace: Workspace, reference: str) -> ExitCode:
        """
            `--duplicate`: copy a rule of any set into the project as `project:<category>/<name>`, code
            `PRJ-<code>`, the original code as alias (SET-14).

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        self._out(str(custom_rules.duplicate_rule(workspace.rules_directory, lambda: _catalog(workspace), reference, workspace.config.custom_prefix)))
        return ExitCode.OK

    def export(self, workspace: Workspace, reference: str, destination: Any) -> ExitCode:
        """
            `--export`: write the rule definition with its effective argument values (project config applied).

            Parameters
            ----------
            workspace : Workspace
                The project.
            reference : str
                Qualified ID or code.
            destination : Any
                Destination path.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        catalog: RuleCatalog = _catalog(workspace)
        rule: RuleDefinition = custom_rules.find_rule(catalog, reference)
        configured: dict[str, str] = rule_settings.configured_values(workspace.config, rule)
        self._out(str(custom_rules.export_rule(catalog, rule.id, configured, workspace.config_file, self._path(destination))))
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
        self._out(str(custom_rules.import_rule(workspace.rules_directory, lambda: _catalog(workspace), self._path(source_value), workspace.config.custom_prefix)))
        return ExitCode.OK

    def list_rulesets(self, workspace: Workspace) -> ExitCode:
        """
            `--list-rulesets`: every ruleset of every language, with its prefix, default and selected state, its
            number of rules and the categories its guide is silent on (plan 22, section 7).

            Parameters
            ----------
            workspace : Workspace
                The project.

            Returns
            ----------
            ExitCode
                Always OK.
        """
        catalog: RuleCatalog = _catalog(workspace)
        selection: RulesetSelection | None = build_plan(catalog, workspace.config).rulesets
        chosen: frozenset[str] = selection.qualified if selection is not None else frozenset()
        counts: dict[str, int] = {}
        for rule in catalog.rules.values():
            if rule.qualified_set is not None:
                counts[rule.qualified_set] = counts.get(rule.qualified_set, 0) + 1
        sets: list[Ruleset] = list(catalog.rulesets.rulesets.values())
        if self.flags["json"].is_called:
            self._out(json.dumps({"schema_version": RULESETS_JSON_SCHEMA_VERSION, "rulesets": [
                {
                    "id": ruleset.qualified, "package": ruleset.package, "name": ruleset.name, "language": ruleset.language,
                    "title": ruleset.title, "summary": ruleset.summary, "code_prefix": ruleset.code_prefix,
                    "default": ruleset.default, "selected": ruleset.qualified in chosen, "rules": counts.get(ruleset.qualified, 0),
                    "silent": list(ruleset.silent),
                    "standard": {"name": ruleset.standard.name, "version": ruleset.standard.version, "url": ruleset.standard.url},
                }
                for ruleset in sets
            ]}, indent=2, ensure_ascii=False))
            return ExitCode.OK
        id_width: int = max((len(ruleset.qualified) for ruleset in sets), default=len("RULESET"))
        language_width: int = max((len(ruleset.language) for ruleset in sets), default=0)
        language_width = max(language_width, len("LANGUAGE"))
        prefix_width: int = max(max((len(ruleset.code_prefix) for ruleset in sets), default=0), len("PREFIX"))
        lines: list[str] = [self.style.bold(f"{'RULESET':<{id_width}}  {'LANGUAGE':<{language_width}}  {'PREFIX':<{prefix_width}}  RULES  STATE")]
        for ruleset in sets:
            state: str = ("selected" if ruleset.qualified in chosen else "-") + (", default" if ruleset.default else "")
            lines.append(f"{ruleset.qualified:<{id_width}}  {ruleset.language:<{language_width}}  {ruleset.code_prefix:<{prefix_width}}  "
                         f"{counts.get(ruleset.qualified, 0):>5}  {state}")
            lines.append(f"{'':<{id_width}}  {self.style.dim(ruleset.title + (': ' + ruleset.summary if ruleset.summary else ''))}")
            if ruleset.silent:
                lines.append(f"{'':<{id_width}}  {self.style.dim('Not covered by its guide: ' + ', '.join(ruleset.silent))}")
        self._out("\n".join(lines))
        return ExitCode.OK

    def validate(self, path_value: Any) -> ExitCode:
        """
            `--validate`: every check of a rule file (sources/rules/validation.py): syntax, schema, location, code
            prefix, clashes with the other rules, references, binding, project settings and activity, examples. Prints
            "path: valid", or one "path:line: message" per problem, then one "path: note: ..." per note (notes never
            make the file invalid).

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
        else:
            if result.valid:
                self._out(f"{path}: valid")
            for problem in result.problems:
                location: str = f"{path}:{problem['line']}" if problem["line"] else str(path)
                self._out(f"{location}: {problem['message']}" + (f" ({problem['hint']})" if problem["hint"] else ""))
            for note in result.notes:
                self._out(f"{path}: note: {note['message']}" + (f" ({note['hint']})" if note["hint"] else ""))
        return ExitCode.OK if result.valid else ExitCode.CONFIG


def _one(value: Any) -> str:
    """
        The single value of a one-value flag (the parser gives a bare value or a 1-tuple).

        Parameters
        ----------
        value : Any
            Flag value.

        Returns
        ----------
        str
            The value.
    """
    return str(value[0] if isinstance(value, tuple) else value)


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
            `--category`, `--language` or `--json` used with an action that does not accept it, or an unknown
            `--language`.
    """
    action: str = next((name for name in ACTIONS if flags[name].is_called), "list")
    if flags["category"].is_called and action not in CATEGORY_ACTIONS:
        raise UsageError("--category only applies to --list and --search.")
    if flags["language"].is_called:
        if action not in LANGUAGE_ACTIONS:
            raise UsageError("--language only applies to --create.")
        custom_rules.check_language(_one(flags["language"].value))
    if flags["json"].is_called and action not in JSON_ACTIONS:
        raise UsageError("--json only applies to --list, --show, --search, --validate and --list-rulesets.")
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
    workspace: Workspace = _open_workspace(services, bool(arguments.value("no_addons")), action in READ_ONLY_ACTIONS)
    if flags["ruleset"].value:
        workspace = replace(workspace, config=with_ruleset_flags(workspace.config, _catalog(workspace), flags["ruleset"].value))
    value: Any = flags[action].value
    match action:
        case "list":
            return actions.list(workspace)
        case "list_rulesets":
            return actions.list_rulesets(workspace)
        case "search":
            return actions.list(workspace, value)
        case "show":
            return actions.show(workspace, _one(value))
        case "create":
            return actions.create(workspace, *value, language=_one(flags["language"].value) if flags["language"].is_called else None)
        case "set":
            return actions.set(workspace, *value)
        case "enable" | "disable":
            return actions.toggle(workspace, _one(value), enabled=action == "enable")
        case "delete":
            return actions.delete(workspace, _one(value))
        case "reset":
            return actions.reset(workspace, _one(value))
        case "duplicate":
            return actions.duplicate(workspace, _one(value))
        case "export":
            return actions.export(workspace, *value)
        case "import_rule":
            return actions.import_rule(workspace, value[0] if isinstance(value, tuple) else value)
    raise UsageError(f"Unknown action '{action}'.")
