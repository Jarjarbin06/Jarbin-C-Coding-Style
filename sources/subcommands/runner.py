from pathlib import Path

from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.cli.help import command_chain, render_help, render_usage
from sources.constants import PROGRAM_AUTHOR, PROGRAM_NAME, PROGRAM_VERSION, ROOT_COMMAND
from sources.enums import ExitCode
from sources.errors.exceptions import FeatureUnavailableError, MissingCommandError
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


def project_paths(cwd: Path) -> list[tuple[str, Path]]:
    """
        Directories and files JCCS uses for the project of a directory (`--paths`, `info --config-path`).

        Parameters
        ----------
        cwd : Path
            Directory inside the project.

        Returns
        ----------
        list[tuple[str, Path]]
            (name, path) entries.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
    """
    from sources.configs.project import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME, find_project_root, load_project_config
    from sources.rules.catalog import BUILTIN_RULES_DIRECTORY

    root: Path = find_project_root(cwd)
    directory: Path = root / PROJECT_DIRECTORY_NAME
    config = load_project_config(directory if directory.is_dir() else None)
    custom: Path = config.custom_rules_directory or directory / "rules"
    return [
        ("root", root),
        ("jccs_directory", directory),
        ("config", directory / CONFIG_FILE_NAME),
        ("custom_rules", custom),
        ("builtin_rules", BUILTIN_RULES_DIRECTORY),
        ("logs", directory / "logs"),
        ("fix_journal", directory / "fix-journal"),
    ]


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
    if arguments.flag("completion").is_called:
        from sources.cli.completion import generate_completion
        from sources.enums import Shell

        services.stdout.write(generate_completion(ROOT_COMMAND, Shell(arguments.value("completion"))))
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
    if not arguments.path:
        return _global_action(arguments, services)
    command: Command | None = load_command(arguments.path[0])
    if command is None:
        raise FeatureUnavailableError(f"{PROGRAM_NAME} {arguments.path[0]}")
    return command.run(arguments, services)
