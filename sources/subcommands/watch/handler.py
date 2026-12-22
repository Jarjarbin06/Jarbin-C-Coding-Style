import signal
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import (
    GlobalConfig,
    ProjectConfig,
    WatchConfig,
    find_project_root,
    load_global_config,
    load_project_config,
    load_project_config_file,
    resolve_config_argument,
)
from sources.constants import (
    CONFIG_FILE_NAME,
    GLOBAL_CONFIG_FILE_NAME,
    LEVEL_NORMAL,
    LEVEL_SILENT,
    LOG_DIRECTORY_NAME,
    PROJECT_DIRECTORY_NAME,
    WATCH_DEFAULT_DEBOUNCE,
    WATCH_DEFAULT_INTERVAL,
    WATCH_FORMATS,
)
from sources.engine.api import CheckOptions
from sources.enums import ExitCode, GroupBy, NotifyOn, OutputFormat, SeverityLevel
from sources.errors.base import JccsError, error_message
from sources.errors.control import WatchStopped
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import ConflictingFlagsError, UsageError
from sources.insights.store import global_directory
from sources.integrations.notify.notifier import Notifier, select_backend
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.subcommands.check.handler import CheckSettings, check_text_layout, read_report_targets
from sources.utils.logging import RunLog
from sources.watch.loop import Keyboard, watch_loop
from sources.watch.poller import Poller
from sources.watch.screen import Screen
from sources.watch.session import WatchSession, WatchSettings



def _reject(flags: CommandArguments) -> None:
    """
        Refuse what watch cannot do (plan 14, section 4.3): report formats other than text and JSON lines, and the
        invalid combinations W5 and W18 (W4 and W6 are checked with the settings).

        Parameters
        ----------
        flags : CommandArguments
            Parsed `watch` flags.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            A refused flag or combination.
    """
    if flags["format"].value not in WATCH_FORMATS:
        raise UsageError(f"-f {flags['format'].value} is not available with watch.", "Use -f text or -f json, and --report FORMAT:PATH for other formats.")
    if flags["strict"].is_called and flags["fail_on"].is_called and flags["fail_on"].value is not SeverityLevel.INFO:
        raise ConflictingFlagsError(("--strict", str(flags["fail_on"].token)))
    if flags["on_change"].is_called and not str(flags["on_change"].value).strip():
        raise UsageError("--on-change needs a command.", "Example: --on-change 'make -s'")


def _configs(start: Path, flags: CommandArguments, services: Services) -> tuple[ProjectConfig, GlobalConfig]:
    """
        Load the project and global configs at start (W14: an invalid project config stops watch with exit 3). An
        invalid global config is ignored with a warning, as `check` does.

        Parameters
        ----------
        start : Path
            Directory the project is discovered from.
        flags : CommandArguments
            Parsed flags.
        services : Services
            Process seams.

        Returns
        ----------
        tuple[ProjectConfig, GlobalConfig]
            The configs.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
    """
    config_file: Path | None = services.cwd / Path(flags["config"].value) if flags["config"].value is not None else None
    return load_watch_configs(start, config_file, services)


def load_watch_configs(start: Path, config_file: Path | None, services: Services) -> tuple[ProjectConfig, GlobalConfig]:
    """
        Load the project config (the `-c` file, else the one of the project found from `start`) and the global config;
        an invalid global config is ignored with a warning on stderr, as `check` does. Shared by `jccs watch` and the
        live mode of `jccs ui` (ui/05, UIJ-07).

        Parameters
        ----------
        start : Path
            Directory the project is discovered from.
        config_file : Path | None
            Config file given with `-c`, already joined to the working directory.
        services : Services
            Process seams.

        Returns
        ----------
        tuple[ProjectConfig, GlobalConfig]
            The configs.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
    """
    if config_file is not None:
        project: ProjectConfig = load_project_config_file(resolve_config_argument(config_file))
    else:
        directory: Path = find_project_root(start) / PROJECT_DIRECTORY_NAME
        project = load_project_config(directory if directory.is_dir() else None)
    try:
        home: Path | None = global_directory(services.env)
        global_config: GlobalConfig = load_global_config(home / GLOBAL_CONFIG_FILE_NAME if home is not None else None)
    except JccsError as error:
        services.stderr.write(f"jccs: warning: global config ignored: {error_message(error).splitlines()[0]}\n")
        global_config = GlobalConfig()
    return project, global_config


def _setting(flag: Any, project: Any, global_value: Any, default: Any) -> Any:
    """
        First set value among flag, project config, global config and default (plan 14, section 4.1).

        Parameters
        ----------
        flag : Any
            Flag value, or None when not given.
        project : Any
            Project `[watch]` value, or None.
        global_value : Any
            Global `[watch]` value, or None.
        default : Any
            Default.

        Returns
        ----------
        Any
            The value.
    """
    return next((value for value in (flag, project, global_value) if value is not None), default)


def watch_settings(flags: CommandArguments, project: WatchConfig, global_config: WatchConfig) -> WatchSettings:
    """
        Merge the watch flags with the `[watch]` sections of the project and global configs.

        Parameters
        ----------
        flags : CommandArguments
            Parsed flags.
        project : WatchConfig
            Project `[watch]`.
        global_config : WatchConfig
            Global `[watch]`.

        Returns
        ----------
        WatchSettings
            The settings.

        Raises
        ----------
        UsageError
            `--notify-on` while notifications are off (W4).
    """
    notify: bool = bool(_setting(True if flags["notify"].is_called else None, project.notify, global_config.notify, False))
    if flags["notify_on"].is_called and not notify:
        raise UsageError("--notify-on needs --notify.", "Add --notify, or set notify = true in [watch].")
    return merge_watch_settings(
        project, global_config,
        interval=flags["interval"].value,
        debounce=flags["debounce"].value,
        clear=False if flags["no_clear"].is_called else None,
        notify=True if flags["notify"].is_called else None,
        notify_on=flags["notify_on"].value,
        on_change=str(flags["on_change"].value) if flags["on_change"].is_called else None,
        min_severity=SeverityLevel(flags["min_severity"].value),
    )


def merge_watch_settings(project: WatchConfig, global_config: WatchConfig, *, interval: float | None = None, debounce: float | None = None,
                         clear: bool | None = None, notify: bool | None = None, notify_on: str | None = None,
                         on_change: str | None = None, min_severity: SeverityLevel = SeverityLevel.INFO) -> WatchSettings:
    """
        Watch settings from given values (None: not given), then the project `[watch]`, then the global `[watch]`,
        then the defaults (plan 14, section 4.1). Shared by `jccs watch` and the live mode of `jccs ui` (ui/05 section
        4.4, UIJ-07).

        Parameters
        ----------
        project : WatchConfig
            Project `[watch]`.
        global_config : WatchConfig
            Global `[watch]`.
        interval : float | None
            `--interval`.
        debounce : float | None
            `--debounce`.
        clear : bool | None
            False for `--no-clear`.
        notify : bool | None
            True for `--notify`.
        notify_on : str | None
            `--notify-on`.
        on_change : str | None
            `--on-change`.
        min_severity : SeverityLevel
            `--min-severity`.

        Returns
        ----------
        WatchSettings
            The settings.
    """
    return WatchSettings(
        interval=float(_setting(interval, project.interval, global_config.interval, WATCH_DEFAULT_INTERVAL)),
        debounce=float(_setting(debounce, project.debounce, global_config.debounce, WATCH_DEFAULT_DEBOUNCE)),
        clear=bool(_setting(clear, project.clear, global_config.clear, True)),
        notify=bool(_setting(notify, project.notify, global_config.notify, False)),
        notify_on=NotifyOn(_setting(notify_on, project.notify_on, global_config.notify_on, NotifyOn.CHANGE.value)),
        on_change=on_change,
        min_severity=min_severity,
    )


def options_builder(arguments: ParsedArguments, services: Services) -> Callable[[], CheckOptions]:
    """
        Check options of each run, from the check flags watch accepts (plan 14, section 4.2). `--changed-only` is
        recomputed at each run.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        Callable[[], CheckOptions]
            Builds the options of one run.
    """
    flags: CommandArguments = arguments.command
    only: tuple[str, ...] = tuple(flags["only"].value)
    strict: bool = flags["strict"].is_called
    config: Any = flags["config"].value
    targets: tuple[Path, ...] = tuple(services.cwd / Path(operand) for operand in arguments.operands)
    use_cache: bool | None = False if flags["no_cache"].is_called else True if flags["cache"].is_called else None
    cache_directory: Path | None = services.cwd / Path(flags["cache"].value) if flags["cache"].is_called else None
    parallel: int | None = flags["parallel"].value

    def build() -> CheckOptions:
        """
            Options of one run.

            Returns
            ----------
            CheckOptions
                The options.

            Raises
            ----------
            JccsError
                `--changed-only` cannot be computed (not a git work tree, unknown ref).
        """
        restrict_to: tuple[Path, ...] | None = None
        if flags["changed_only"].is_called:
            from sources.integrations.git.repository import changed_files

            restrict_to = tuple(changed_files(services.cwd / Path(flags["root"].value), str(flags["changed_only"].value), services.env or None))
        return CheckOptions(
            targets=targets,
            restrict_to=restrict_to,
            only=only,
            config_file=services.cwd / Path(config) if config is not None else None,
            include=tuple(str(pattern) for pattern in flags["include"].value),
            exclude=tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value),
            fail_on=SeverityLevel.INFO if strict else (SeverityLevel(flags["fail_on"].value) if flags["fail_on"].is_called else None),
            max_errors=flags["max_errors"].value if flags["max_errors"].is_called else None,
            strict_heuristics=True if strict else None,
            use_cache=use_cache,
            cache_directory=cache_directory,
            rulesets=tuple(flags["ruleset"].value),
            no_addons=bool(arguments.value("no_addons")),
            parallel=parallel,
            services=services,
            no_suppressions=flags["no_suppressions"].is_called,
        )

    return build


def _poller(root: Path, arguments: ParsedArguments, services: Services, config: ProjectConfig) -> Poller:
    """
        What is polled (plan 14, section 2.2): sources under the root or the given paths, the project config, the custom
        rules, the global config, the root `.gitignore`, and with `--changed-only` the git HEAD and index.

        Parameters
        ----------
        root : Path
            Project root.
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.
        config : ProjectConfig
            Project config at start.

        Returns
        ----------
        Poller
            The poller.
    """
    flags: CommandArguments = arguments.command
    return build_poller(root, tuple(services.cwd / Path(operand) for operand in arguments.operands),
                        tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value), config, services,
                        git_state=flags["changed_only"].is_called, no_addons=bool(arguments.value("no_addons")))


def build_poller(root: Path, targets: tuple[Path, ...], exclude: tuple[str, ...], config: ProjectConfig, services: Services, *,
                 git_state: bool = False, no_addons: bool = False) -> Poller:
    """
        What is polled (plan 14, section 2.2): sources under the root or the targets, the project config, the custom
        rules, the global config, the root `.gitignore`, and with `git_state` the git HEAD and index. Shared by
        `jccs watch` and the live mode of `jccs ui` (ui/05 section 4.3, UIJ-07).

        Parameters
        ----------
        root : Path
            Project root.
        targets : tuple[Path, ...]
            Absolute paths given (empty: the root).
        exclude : tuple[str, ...]
            Exclude globs of the run (the config ones are added).
        config : ProjectConfig
            Project config.
        services : Services
            Process seams.
        git_state : bool
            Whether commits and staging are polled (`--changed-only`).
        no_addons : bool
            Whether addons are disabled (`--no-addons`): only the vanilla kinds are polled.

        Returns
        ----------
        Poller
            The poller.
    """
    inputs: list[Path] = [Path(config.source) if config.source else root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME, root / ".gitignore"]
    try:
        home: Path | None = global_directory(services.env)
    except JccsError:
        home = None
    if home is not None:
        inputs.append(home / GLOBAL_CONFIG_FILE_NAME)
    if git_state:
        inputs.extend(git_state_files(root, services))
    rules: Path | None = config.custom_rules_directory
    return Poller(
        root=root,
        targets=targets,
        exclude=exclude + config.exclude,
        inputs=tuple(inputs),
        input_directories=(rules,) if rules is not None else (),
        kinds=_project_kinds(config, services, no_addons),
        file_kinds=tuple(config.files),
    )


def _project_kinds(config: ProjectConfig, services: Services, no_addons: bool) -> Any:
    """
        File kinds of the project with its addons (plan 18), so that `watch` and the live mode of `jccs ui` poll the
        files of addon languages; None (the vanilla kinds) without addons or when they cannot be loaded (the run then
        reports why).

        Parameters
        ----------
        config : ProjectConfig
            Project config.
        services : Services
            Process seams.
        no_addons : bool
            Whether addons are disabled.

        Returns
        ----------
        Any
            The `KindRegistry`, or None.
    """
    from sources.addons.project import project_addons

    try:
        addons: Any = project_addons(config, services, no_addons=no_addons)
        return addons.languages.kinds if len(addons) else None
    except JccsError:
        return None


def git_state_files(root: Path, services: Services) -> list[Path]:
    """
        Files whose change means a commit or a change of the index (`--changed-only`), as git resolves them (linked
        worktrees, a root below the top of the work tree); `.git/HEAD` and `.git/index` of the root when git cannot tell.

        Parameters
        ----------
        root : Path
            Project root.
        services : Services
            Process seams.

        Returns
        ----------
        list[Path]
            The files.
    """
    from sources.utils.git import git_run

    files: list[Path] = []
    for name in ("HEAD", "index"):
        try:
            completed = git_run(root, "rev-parse", "--git-path", name, environment=services.env or None)
            text: str = completed.stdout.decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001 - git missing: fall back to the usual layout
            text = ""
        files.append(root / text if text else root / ".git" / name)
    return files


def _stop_on_sigterm(number: int, frame: FrameType | None) -> None:
    """
        SIGTERM handler: leave the loop like Ctrl-C.

        Parameters
        ----------
        number : int
            Signal number.
        frame : FrameType | None
            Current frame.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        WatchStopped
            Always.
    """
    raise WatchStopped


def build_session(arguments: ParsedArguments, services: Services) -> tuple[WatchSession, Poller, WatchSettings]:
    """
        STARTING (plan 14, section 2.1): validate the flags, load the configs, merge the watch settings, and build the
        session, its poller, screen, notifier and log. Nothing is written yet.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        tuple[WatchSession, Poller, WatchSettings]
            The session, what it polls, and its settings.

        Raises
        ----------
        UsageError
            Refused flag or combination (exit 2).
        ProjectConfigError
            Project config invalid at start (exit 3).
        ProjectEnvironmentError
            Root missing at start (exit 4).
    """
    flags: CommandArguments = arguments.command
    _reject(flags)
    start: Path = services.cwd / Path(flags["root"].value)
    if not start.is_dir():
        raise ProjectEnvironmentError(f"Root directory '{start}' does not exist.")
    project, global_config = _configs(start, flags, services)
    settings: WatchSettings = watch_settings(flags, project.watch, global_config.watch)
    output_format: OutputFormat = OutputFormat(flags["format"].value)
    level: int = LEVEL_SILENT if flags["silent"].is_called else LEVEL_NORMAL
    no_color: bool = bool(arguments.value("no_color"))
    reports = read_report_targets(flags, None, level, services.cwd)
    check_text_layout(flags, output_format, reports)
    check_settings: CheckSettings = CheckSettings(
        level=level, verbosity=0, output_format=output_format, output=None,
        reports=reports, ci=False, no_color=no_color,
        summary_only=flags["summary_only"].is_called, exit_zero=False, log_enabled=True, json_log=False, show_log=False,
        explain=flags["explain"].is_called,
        group_by=GroupBy(flags["group_by"].value) if flags["group_by"].is_called else None,
        top=int(flags["top"].value) if flags["top"].is_called else None,
    )
    root: Path = find_project_root(start)
    terminal: bool = services.is_tty(services.stdout)
    redraw: bool = terminal and settings.clear and output_format is OutputFormat.TEXT
    notifier: Notifier | None = None
    if settings.notify:
        backend, reason = select_backend(services.env)
        if backend is None:
            services.stderr.write(f"jccs: warning: --notify: {reason}; notifications disabled\n")
        else:
            notifier = Notifier(backend)
    poller: Poller = _poller(root, arguments, services, project)
    session: WatchSession = WatchSession(
        services=services, start=start, root=root, settings=settings, check_settings=check_settings,
        options=options_builder(arguments, services), screen=Screen(services.stdout, redraw),
        style=Style(services.color_enabled(services.stdout, disabled=no_color) and output_format is OutputFormat.TEXT),
        log=RunLog(root / PROJECT_DIRECTORY_NAME / LOG_DIRECTORY_NAME if (root / PROJECT_DIRECTORY_NAME).is_dir() else None),
        notifier=notifier, terminal=terminal and output_format is OutputFormat.TEXT,
        warn=lambda text: services.stderr.write(f"jccs: warning: {text}\n"),
    )
    return session, poller, settings


def run_watch(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs watch` (plan 14, section 2): check the project, then check it again after each change of a source file or
        a config input, until `q` + Enter, Ctrl-C or SIGTERM (exit 0). On a terminal the frames redraw the alternate
        screen; with `--no-clear`, a pipe or `-f json` they are printed one after the other.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK when stopped by the user.

        Raises
        ----------
        UsageError
            Refused flag or combination (exit 2).
        ProjectConfigError
            Project config invalid at start (exit 3).
        ProjectEnvironmentError
            Root missing at start (exit 4).
    """
    session, poller, settings = build_session(arguments, services)
    keyboard: Keyboard = Keyboard(services.stdin, services.is_tty(services.stdin))
    try:
        previous = signal.signal(signal.SIGTERM, _stop_on_sigterm)
    except ValueError:
        previous = None
    try:
        session.screen.start()
        session.watched = sum(1 for stamp in poller.snapshot().values() if stamp[0] >= 0)
        session.run()
        watch_loop(poller, session, keyboard, session.root, settings.interval, settings.debounce)
    except (KeyboardInterrupt, WatchStopped):
        pass
    finally:
        session.stop()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
    return ExitCode.OK
