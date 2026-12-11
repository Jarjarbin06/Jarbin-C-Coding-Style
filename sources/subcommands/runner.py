from pathlib import Path

from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.cli.help import command_chain, render_help, render_usage
from sources.constants import PROGRAM_AUTHOR, PROGRAM_NAME, PROGRAM_VERSION, ROOT_COMMAND
from sources.enums import ExitCode
from sources.errors.usage import FeatureUnavailableError, MissingCommandError, UsageError
from sources.services import Services
from sources.subcommands.base import Command
from sources.subcommands.registry import load_command


def _write(services: Services, text: str) -> None:
    """
        Write the primary payload on stdout, with a final newline.

        Parameters
        ----------
        services : Services
            Process seams.
        text : str
            The payload.

        Returns
        ----------
        None
            Nothing.
    """
    services.stdout.write(text if text.endswith("\n") else text + "\n")


def _paths(services: Services) -> str:
    """
        Directories and files JCCS uses for the project of the working directory (`--paths`).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        str
            One "name: path" line per entry.
    """
    from sources.configs.project import project_paths

    return "\n".join(f"{name}: {path}" for name, path in project_paths(services.cwd))


def _global_action(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        Run the action selected by the global flags when no subcommand is given.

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
        MissingCommandError
            No action and no subcommand were given.
        ProjectConfigError
            `--paths` met an invalid project config.
    """
    if arguments.value("version"):
        _write(services, f"{PROGRAM_NAME} {PROGRAM_VERSION}\nAuthor: {PROGRAM_AUTHOR}")
        return ExitCode.OK
    if arguments.value("paths"):
        _write(services, _paths(services))
        return ExitCode.OK
    if arguments.flag("restore").is_called:
        from sources.subcommands.clean import run_restore

        run_restore(arguments, services)
        return ExitCode.OK
    if arguments.flag("clean_backups").is_called:
        from sources.subcommands.clean import run_clean_backups

        run_clean_backups(arguments, services)
        return ExitCode.OK
    if arguments.is_called("clean") or arguments.is_called("clean_all"):
        return ExitCode.OK
    if arguments.flag("completion").is_called:
        from sources.cli.completion import generate_completion
        from sources.enums import Shell
        from sources.setup.addons import completion_addons

        addons = completion_addons(services, no_addons=bool(arguments.value("no_addons")))
        services.stdout.write(generate_completion(ROOT_COMMAND, Shell(arguments.value("completion")), addons))
        return ExitCode.OK
    raise MissingCommandError(f"{render_usage((ROOT_COMMAND,))}\nRun '{PROGRAM_NAME} --help' for the list of commands.")


def dispatch(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        Run what a parsed command line asks for: help or usage of the selected command, a global action, or
        the selected subcommand.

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
            Any error to report to the user.
    """
    chain: tuple[CommandSpec, ...] = command_chain(ROOT_COMMAND, arguments.path)
    if arguments.value("help"):
        _write(services, render_help(chain))
        return ExitCode.OK
    if arguments.value("usage"):
        _write(services, render_usage(chain))
        return ExitCode.OK
    for name in ("clean_all", "restore", "clean_backups"):
        if arguments.path and arguments.root[name].is_called:
            token: str = arguments.root[name].token or name
            alone: str = f"{PROGRAM_NAME} {token}" + ("" if name == "clean_all" else " <project>")
            raise UsageError(f"{token} cannot be combined with a subcommand.", f"Run '{alone}' alone.")
    if arguments.is_called("clean") or arguments.is_called("clean_all"):
        from sources.subcommands.clean import run_clean

        if not run_clean(arguments, services):
            return ExitCode.OK
    if not arguments.path:
        return _global_action(arguments, services)
    command: Command | None = load_command(arguments.path[0])
    if command is None:
        raise FeatureUnavailableError(f"{PROGRAM_NAME} {arguments.path[0]}")
    return command.run(arguments, services)
