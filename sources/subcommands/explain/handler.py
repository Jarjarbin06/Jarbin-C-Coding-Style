import shutil
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root, resolve_config_argument
from sources.constants import EXPLAIN_WRAP_WIDTH
from sources.enums import ExampleMode, ExitCode, MatchKind
from sources.errors.base import JccsError
from sources.errors.usage import UsageError
from sources.explain.build import ExplainContext, build_explanations, explain_context
from sources.explain.internal import INTERNAL_CODES
from sources.explain.render import list_entries, render_json, render_list, render_text
from sources.explain.resolve import Resolution, resolve_identifier
from sources.outputs.terminal.style import Style
from sources.services import Services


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


def _context(flags: CommandArguments, services: Services, no_addons: bool = False) -> ExplainContext:
    """
        Load the rules and the configuration of the project, read-only: an invalid configuration or invalid custom
        rules give a warning and the built-in values, never an error.

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        ExplainContext
            The context.

        Raises
        ----------
        UsageError
            `-c` names no configuration file (plan 15, E8), or `--ruleset` names an unknown set.
    """
    root: Path = find_project_root(services.cwd / Path(flags["root"].value))
    config_file: Path | None = None
    if flags["config"].is_called:
        try:
            config_file = resolve_config_argument(services.cwd / Path(flags["config"].value))
        except JccsError as error:
            raise UsageError(str(error.args[0]).split("\n", 1)[0], "Give a .jccs.ini file or a directory that holds one.") from None
    return explain_context(root, config_file, lambda error: _warn(services, error), tuple(flags["ruleset"].value), services, no_addons)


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
            No identifier, several identifiers, an identifier with --list, an unknown identifier, a 2.x rule ID, a
            bad -c, or an unknown --ruleset.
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
    context: ExplainContext = _context(flags, services, bool(arguments.value("no_addons")))
    if listing:
        internal: dict[str, str] = {code: entry.title for code, entry in INTERNAL_CODES.items()}
        services.stdout.write(render_list(list_entries(context.catalog, internal, context.selection, selected_only=context.chosen), as_json))
        return ExitCode.OK
    mode: ExampleMode = ExampleMode.ALL if flags["examples"].is_called else ExampleMode.NONE if flags["no_examples"].is_called else ExampleMode.FIRST
    try:
        resolution: Resolution = resolve_identifier(context.catalog, str(codes[0]), context.selection)
        explanations = build_explanations(context.catalog, resolution, context.view, mode)
        matched_by: Any = resolution.matched_by
    except UsageError:
        from sources.explain.addon_errors import explain_addon_error

        addon_error: Any = None if arguments.value("no_addons") else explain_addon_error(str(codes[0]), services, getattr(context.catalog, "addons", None))
        if addon_error is None:
            raise
        explanations, matched_by = (addon_error,), MatchKind.ADDON_ERROR
    if as_json:
        services.stdout.write(render_json(str(codes[0]), matched_by, context.project, explanations))
        return ExitCode.OK
    style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    services.stdout.write(render_text(explanations, mode, style, _columns(services)))
    return ExitCode.OK
