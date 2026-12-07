import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import (
    ProjectConfig,
    find_project_root,
    load_project_config,
    load_project_config_file,
    resolve_config_argument,
)
from sources.constants import EXPLAIN_WRAP_WIDTH, PROJECT_DIRECTORY_NAME
from sources.enums import ExampleMode, ExitCode
from sources.errors.base import JccsError
from sources.errors.config import ConfigError
from sources.errors.usage import UsageError
from sources.explain.build import ProjectView, build_explanations, project_view
from sources.explain.internal import INTERNAL_CODES
from sources.explain.render import list_entries, render_json, render_list, render_text
from sources.explain.resolve import Resolution, resolve_identifier
from sources.outputs.terminal.style import Style
from sources.rules.catalog import RuleCatalog
from sources.services import Services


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
    """

    catalog: RuleCatalog
    view: ProjectView | None
    project: dict[str, Any] | None


def _warn(services: Services, error: JccsError) -> None:
    """
        Print the warning of an invalid configuration or invalid custom rules (plan 15, E9).

        Parameters
        ----------
        services : Services
            Process seams.
        error : JccsError
            The problem.

        Returns
        ----------
        None
            Nothing.
    """
    message: str = str(error.args[0]).split("\n", 1)[0].rstrip(".")
    services.stderr.write(f"jccs: warning: {message}; showing built-in values.\n")


def _context(flags: CommandArguments, services: Services) -> ExplainContext:
    """
        Load the rules and the configuration of the project, read-only: an invalid configuration or invalid custom
        rules give a warning and the built-in values, never an error.

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.

        Returns
        ----------
        ExplainContext
            The context.

        Raises
        ----------
        UsageError
            `-c` names no configuration file (plan 15, E8).
    """
    builtin: RuleCatalog = RuleCatalog.load()
    root: Path = find_project_root(services.cwd / Path(flags["root"].value))
    config_file: Path | None = None
    if flags["config"].is_called:
        try:
            config_file = resolve_config_argument(services.cwd / Path(flags["config"].value))
        except JccsError as error:
            raise UsageError(str(error.args[0]).split("\n", 1)[0], "Give a .jccs.ini file or a directory that holds one.") from None
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if config_file is None and not directory.is_dir():
        return ExplainContext(builtin, None, None)
    project: dict[str, Any] = {"root": str(root), "config": str(config_file or directory / ".jccs.ini"), "valid": True}
    try:
        config: ProjectConfig = load_project_config_file(config_file) if config_file is not None else load_project_config(directory)
    except JccsError as error:
        _warn(services, error)
        return ExplainContext(builtin, None, {**project, "valid": False})
    catalog: RuleCatalog = builtin
    custom: Path | None = config.custom_rules_directory
    try:
        if custom is not None and custom.is_dir():
            catalog = RuleCatalog.load([custom])
        view: ProjectView | None = project_view(catalog, config)
    except ConfigError as error:
        _warn(services, error)
        return ExplainContext(builtin, None, {**project, "valid": False})
    return ExplainContext(catalog, view, project)


def _columns(services: Services) -> int:
    """
        Width of the terminal: `COLUMNS`, else the size of the terminal, else the wrap width.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        int
            The number of columns.
    """
    columns: str = services.env.get("COLUMNS", "")
    if columns.isdigit() and int(columns) > 0:
        return int(columns)
    return shutil.get_terminal_size((EXPLAIN_WRAP_WIDTH, 24)).columns


def run_explain(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs explain`: explain a rule or an internal code, or list every code (plan 15). Read-only: nothing is
        created, the global directory is never read.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        UsageError
            No identifier, several identifiers, an identifier with --list, an unknown identifier, or a bad -c.
    """
    flags: CommandArguments = arguments.command
    codes: tuple[Any, ...] = arguments.operands
    listing: bool = flags["list"].is_called
    as_json: bool = flags["json"].is_called
    if listing and codes:
        raise UsageError("--list takes no code.", "Run 'jccs explain --list', or 'jccs explain <code>'.")
    if not listing and not codes:
        raise UsageError("explain needs a code or --list.", "Example: jccs explain C-F4")
    if len(codes) > 1:
        raise UsageError("explain takes one code.", f"Run 'jccs explain {codes[0]}', then the others one by one.")
    context: ExplainContext = _context(flags, services)
    if listing:
        services.stdout.write(render_list(list_entries(context.catalog, {code: entry.title for code, entry in INTERNAL_CODES.items()}), as_json))
        return ExitCode.OK
    mode: ExampleMode = ExampleMode.ALL if flags["examples"].is_called else ExampleMode.NONE if flags["no_examples"].is_called else ExampleMode.FIRST
    resolution: Resolution = resolve_identifier(context.catalog, str(codes[0]))
    explanations = build_explanations(context.catalog, resolution, context.view, mode)
    if as_json:
        services.stdout.write(render_json(str(codes[0]), resolution.matched_by, context.project, explanations))
        return ExitCode.OK
    style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    services.stdout.write(render_text(explanations, mode, style, _columns(services)))
    return ExitCode.OK
