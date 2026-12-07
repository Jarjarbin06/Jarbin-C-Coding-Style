from pathlib import Path
from typing import TextIO

from sources.cli.context import ParsedArguments
from sources.configs.cleanup import (
    ProjectBackup,
    backup_keys_to_remove,
    backup_project,
    clean_generated,
    count_backups,
    find_backup,
    remove_backups,
    remove_project_directory,
    restore_project,
)
from sources.configs.project import find_project_root
from sources.constants import ALL_BACKUPS, CONFIRMATIONS, PROJECT_BACKUPS_DIRECTORY_NAME, PROJECT_DIRECTORY_NAME
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.insights.store import global_directory
from sources.services import Services


def _target_root(arguments: ParsedArguments, services: Services) -> Path:
    """
        Project the clean flags act on: the project of the subcommand's `--root` when it is given, else the
        project of the working directory.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        Path
            The project root.
    """
    command = arguments.command
    start: Path = services.cwd
    if arguments.path and "root" in command and command["root"].is_called:
        start = services.cwd / Path(command["root"].value)
    return find_project_root(start)


def _display(path: Path, root: Path) -> str:
    """
        Path of an entry for a message: relative to the project root when it is inside.

        Parameters
        ----------
        path : Path
            The entry.
        root : Path
            Project root.

        Returns
        ----------
        str
            The path to show.
    """
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def _global_directory(services: Services, action: str) -> Path:
    """
        Global directory that holds the backups.

        Parameters
        ----------
        services : Services
            Process seams.
        action : str
            Flag being run, for the message.

        Returns
        ----------
        Path
            The directory.

        Raises
        ----------
        ProjectEnvironmentError
            Neither HOME nor JCCS_GLOBAL_DIR gives one.
        HistoryStoreError
            JCCS_GLOBAL_DIR is not an absolute path.
    """
    directory: Path | None = global_directory(services.env)
    if directory is None:
        raise ProjectEnvironmentError(
            f"{action} needs the global directory, and neither HOME nor JCCS_GLOBAL_DIR is set.",
            "Set JCCS_GLOBAL_DIR to an absolute path.",
        )
    return directory


def _plural(count: int, word: str) -> str:
    """
        A count and its noun, plural when the count is not 1.

        Parameters
        ----------
        count : int
            The count.
        word : str
            The singular noun.

        Returns
        ----------
        str
            E.g. "1 backup", "3 backups".
    """
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _confirm(services: Services, question: str) -> bool:
    """
        Ask a yes/no question on the terminal; the question goes to stderr so that stdout stays the payload of
        the subcommand.

        Parameters
        ----------
        services : Services
            Process seams.
        question : str
            The question, ending with "[y/N] ".

        Returns
        ----------
        bool
            True when the answer is in CONFIRMATIONS.
    """
    services.stderr.write(question)
    services.stderr.flush()
    return services.stdin.readline().strip().lower() in CONFIRMATIONS


def run_clean(arguments: ParsedArguments, services: Services) -> bool:
    """
        `--clean` and `--clean-all` (plan 05, section 10), run before the subcommand when one is given. Messages
        go to stdout when the flag is alone, to stderr before a subcommand (stdout is then its payload).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        bool
            False when the user declined `--clean-all` (the subcommand must not run), else True.

        Raises
        ----------
        UsageError
            `--clean-all` has no terminal to ask for the confirmation.
        ProjectEnvironmentError
            A file cannot be removed or backed up, or there is no global directory.
    """
    root: Path = _target_root(arguments, services)
    out: TextIO = services.stderr if arguments.path else services.stdout
    if arguments.is_called("clean"):
        removed: list[Path] = clean_generated(root)
        if removed:
            out.write(f"cleaned {root}: {', '.join(_display(path, root) for path in removed)}\n")
        else:
            out.write(f"nothing to clean in {root}\n")
        return True
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not directory.exists() and not directory.is_symlink():
        out.write(f"nothing to clean in {root}\n")
        return True
    folder: Path = _global_directory(services, "--clean-all")
    if not (services.is_tty(services.stdin) and services.is_tty(services.stderr)):
        raise UsageError(
            "--clean-all asks for a confirmation and needs a terminal.",
            "Run it in a terminal, or use --clean to remove the generated files only.",
        )
    if not _confirm(services, f"Remove {directory} (config and custom rules saved in {folder} first)? [y/N] "):
        out.write("nothing removed\n")
        return False
    backup: ProjectBackup | None = backup_project(root, folder)
    if backup is not None:
        out.write(f"saved {directory} to {backup.path}\n")
    remove_project_directory(root)
    out.write(f"removed {directory}\n")
    if backup is not None:
        out.write(f"restore it with: jccs --restore {backup.key.rsplit('-', 1)[0]}\n")
    return True


def run_restore(arguments: ParsedArguments, services: Services) -> None:
    """
        `--restore <project>` (plan 05, section 10): copy the latest backup of a project into the `.JCCS` of the
        project of the working directory.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            No backup has this name, or the name is ambiguous.
        ProjectEnvironmentError
            The files cannot be copied, or there is no global directory.
    """
    folder: Path = _global_directory(services, "--restore")
    backup: ProjectBackup = find_backup(folder, arguments.value("restore"))
    root: Path = find_project_root(services.cwd)
    restored: list[Path] = restore_project(backup, root)
    services.stdout.write(f"restored {', '.join(_display(path, root) for path in restored)} from {backup.path}\n")
    if backup.origin and Path(backup.origin) != root.resolve():
        services.stdout.write(f"note: the backup was made from {backup.origin}\n")


def run_clean_backups(arguments: ParsedArguments, services: Services) -> None:
    """
        `--clean-backups <project|all>` (plan 05, section 10.1): remove the `--clean-all` backups of one project, or
        of every project, after a confirmation on a terminal. The rest of the global directory stays.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            No backup has this name, the name is ambiguous, or there is no terminal to ask.
        ProjectEnvironmentError
            A backup cannot be removed, or there is no global directory.
    """
    folder: Path = _global_directory(services, "--clean-backups")
    name: str = arguments.value("clean_backups")
    keys: list[str] = backup_keys_to_remove(folder, name)
    if not keys:
        services.stdout.write("no backup to remove\n")
        return
    count: int = count_backups(folder, keys)
    if not (services.is_tty(services.stdin) and services.is_tty(services.stderr)):
        raise UsageError(
            "--clean-backups asks for a confirmation and needs a terminal.",
            f"Run it in a terminal, or remove {folder / PROJECT_BACKUPS_DIRECTORY_NAME} yourself.",
        )
    target: str = _plural(len(keys), "project") if name == ALL_BACKUPS else keys[0]
    if not _confirm(services, f"Remove {_plural(count, 'backup')} of {target}? [y/N] "):
        services.stdout.write("nothing removed\n")
        return
    remove_backups(folder, keys)
    services.stdout.write(f"removed {_plural(count, 'backup')} of {target}\n")
