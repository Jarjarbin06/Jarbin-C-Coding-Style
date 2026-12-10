import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sources.configs.project import GlobalConfig, find_project_root, load_global_config
from sources.constants import GLOBAL_CONFIG_FILE_NAME, MIGRATION_GUIDE, PROJECT_DIRECTORY_NAME
from sources.errors.base import JccsError, error_message
from sources.insights.store import global_directory
from sources.services import Services
from sources.ui.children import ChildLauncher
from sources.ui.jobs import JobContext, JobResult
from sources.ui.state import CONSOLE_HISTORY_FILE_NAME, STATE_FILE_NAME, UI_DIRECTORY_NAME


# Parts of the loader messages that refuse a configuration of JCCS 2.x: an old schema, or a bare 2.x rule ID
# (ui/10 E139, plan 22 SET-11).
MIGRATION_MARKERS: tuple[str, ...] = ("is from JCCS 2.x", "is not a rule ID in JCCS 3.0.0")

# Banner of a configuration of JCCS 2.x (ui/10 E139).
MIGRATION_BANNER: str = "Configuration from JCCS 2.x: rule IDs changed in 3.0.0. See the migration guide."

__all__ = ["MIGRATION_BANNER", "MIGRATION_GUIDE", "MIGRATION_MARKERS", "CoreBackend", "GlobalInfo", "from_jccs_2"]


def from_jccs_2(message: str | None) -> bool:
    """
        Whether a configuration error is the refusal of a JCCS 2.x configuration (ui/10 E139).

        Parameters
        ----------
        message : str | None
            Loader message of the configuration, None when valid.

        Returns
        ----------
        bool
            True for a schema 1 or 2 file, or a bare 2.x rule ID.
    """
    return message is not None and any(marker in message for marker in MIGRATION_MARKERS)


@dataclass(frozen=True, slots=True)
class GlobalInfo:
    """
        The global directory as the UI sees it (ui/10 E16 to E18, UIE-03).
        (dataclass)

        Attributes
        ----------
        directory : Path | None
            The global directory, None in degraded mode.
        problem : str | None
            Why the UI runs in degraded mode (banner text), None when the directory is usable.
        config : GlobalConfig
            Global configuration (defaults when invalid).
        config_problem : str | None
            Why the global configuration was ignored (ui/10 E21).
    """

    directory: Path | None
    problem: str | None
    config: GlobalConfig
    config_problem: str | None


class CoreBackend:
    """
        Calls of the shell to JCCS code (plan 17 section 3.1: only `sources/ui/backend/` calls JCCS code): global
        directory, global configuration, project discovery, command lines in process or in a child.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        launcher : ChildLauncher
            Starts child interpreters (UIJ-02).
    """

    def __init__(self, services: Services, launcher: ChildLauncher | None = None) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            launcher : ChildLauncher | None
                Child launcher (default: subprocess).

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.launcher: ChildLauncher = launcher or ChildLauncher()

    def global_info(self) -> GlobalInfo:
        """
            Global directory and configuration, with the degraded-mode reasons of ui/10 E16 to E18 and E21.

            Returns
            ----------
            GlobalInfo
                The information.
        """
        directory: Path | None
        problem: str | None = None
        try:
            directory = global_directory(self.services.env)
        except JccsError as error:
            return GlobalInfo(None, f"{error_message(error)} Set it to an absolute path and restart jccs ui.", GlobalConfig(), None)
        if directory is None:
            return GlobalInfo(None, "No global directory: HOME is not set. Set JCCS_GLOBAL_DIR to an absolute path to keep history and the project list.", GlobalConfig(), None)
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            writable: bool = directory.is_dir() and os.access(directory, os.W_OK)
        except OSError as error:
            writable = False
            problem = f"Cannot write {directory}: {error.strerror or error}. History, the project list and the UI state are not saved; set JCCS_GLOBAL_DIR to a writable directory."
        if not writable and problem is None:
            problem = f"Cannot write {directory}: permission denied. History, the project list and the UI state are not saved; set JCCS_GLOBAL_DIR to a writable directory."
        config: GlobalConfig = GlobalConfig()
        config_problem: str | None = None
        config_file: Path = directory / GLOBAL_CONFIG_FILE_NAME
        try:
            config = load_global_config(config_file)
        except JccsError as error:
            config_problem = f"Global configuration ignored: {error_message(error)} ({config_file}). Defaults are used; fix the file, then press Ctrl+R."
        return GlobalInfo(directory if writable else (directory if directory.is_dir() else None), problem, config, config_problem)

    def state_file(self, info: GlobalInfo) -> Path | None:
        """
            `<global>/ui/state.json`, None in degraded mode.

            Parameters
            ----------
            info : GlobalInfo
                Global directory information.

            Returns
            ----------
            Path | None
                The file.
        """
        if info.directory is None or info.problem is not None:
            return None
        return info.directory / UI_DIRECTORY_NAME / STATE_FILE_NAME

    def console_history_file(self, info: GlobalInfo) -> Path | None:
        """
            `<global>/ui/console-history`, None in degraded mode.

            Parameters
            ----------
            info : GlobalInfo
                Global directory information.

            Returns
            ----------
            Path | None
                The file.
        """
        if info.directory is None or info.problem is not None:
            return None
        return info.directory / UI_DIRECTORY_NAME / CONSOLE_HISTORY_FILE_NAME

    def discover(self, start: Path) -> tuple[Path, bool]:
        """
            Project root of a directory (plan 05 section 5).

            Parameters
            ----------
            start : Path
                Directory.

            Returns
            ----------
            tuple[Path, bool]
                The root, and whether it is a project (`.JCCS/` or git).
        """
        root: Path = find_project_root(start)
        return root, (root / PROJECT_DIRECTORY_NAME).is_dir() or (root / ".git").exists()

    def validate_config(self, root: Path, config_file: Path | None) -> str | None:
        """
            Message of an invalid project configuration (ui/10 E19, E20, E46, E139), None when valid: the file loads,
            and its rule selectors resolve (a bare 2.x rule ID is refused there).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Configuration given with `-c`.

            Returns
            ----------
            str | None
                The message.
        """
        from sources.configs.project import ProjectConfig, load_project_config, load_project_config_file
        from sources.engine.plan import build_plan
        from sources.errors.config import ProjectConfigError, UnknownSelectorError
        from sources.rules.catalog import RuleCatalog

        try:
            config: ProjectConfig = load_project_config_file(config_file) if config_file is not None else load_project_config(root / PROJECT_DIRECTORY_NAME)
        except JccsError as error:
            return error_message(error) + (f" ({error.hint})" if error.hint else "")
        try:
            custom: Path = config.custom_rules_directory or root / PROJECT_DIRECTORY_NAME / "rules"
            catalog: RuleCatalog = RuleCatalog.load([custom] if custom.is_dir() else [], custom_prefix=config.custom_prefix)
        except JccsError:
            return None
        try:
            build_plan(catalog, config)
        except (UnknownSelectorError, ProjectConfigError) as error:
            return error_message(error) + (f" ({error.hint})" if error.hint else "")
        return None

    def command_body(self, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
        """
            Body that runs `jccs <argv>` in the UI process with the job streams (UIC-06).

            Parameters
            ----------
            argv : Sequence[str]
                Arguments.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body.
        """
        from sources.ui.console.runner import in_process_body

        return in_process_body(argv)

    def child_body(self, argv: Sequence[str], on_line: Callable[[str, str], None] | None = None) -> Callable[[JobContext], JobResult]:
        """
            Body that runs `jccs <argv>` in a child interpreter (UIJ-02).

            Parameters
            ----------
            argv : Sequence[str]
                Arguments.
            on_line : Callable[[str, str], None] | None
                Called with each output line.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body.
        """
        from sources.ui.children import child_job_result, run_child

        def body(context: JobContext) -> JobResult:
            return child_job_result(run_child(context, self.launcher, argv, on_line=on_line))
        return body
