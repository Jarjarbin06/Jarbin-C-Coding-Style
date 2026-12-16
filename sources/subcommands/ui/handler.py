import importlib.util
import sys
import time
import traceback
from dataclasses import replace
from importlib import metadata
from pathlib import Path

from sources.cli.context import ParsedArguments
from sources.configs.project import (
    find_project_root,
    load_project_config,
    load_project_config_file,
    resolve_config_argument,
)
from sources.constants import (
    GIT_MARKER,
    INSTALL_ROOT,
    PROGRAM_NAME,
    PROJECT_DIRECTORY_NAME,
    UI_DEPENDENCIES,
    UI_EXTRA_MODULE,
)
from sources.enums import ExitCode, UiScreen
from sources.errors.base import JccsError, error_message
from sources.errors.environment import ProjectEnvironmentError, UiUnavailableError
from sources.errors.usage import UsageError
from sources.services import Services


# Terminal types that cannot draw a full-screen application (ui/10 E2, UIE-05).
DUMB_TERMINALS: frozenset[str] = frozenset({"", "dumb"})




def install_command() -> str:
    """
        Command that installs the `[ui]` extra for the running installation (plan 12 section 3.4). When the installer
        is unknown (a system Python, `pip install --user`), it installs textual for the Python that runs JCCS.

        Returns
        ----------
        str
            The command.
    """
    from sources.constants import INSTALLER_PIP, INSTALLER_PIPX, INSTALLER_UV
    from sources.integrations.update.installers import (
        METHOD_GIT,
        detect_install,
    )
    from sources.utils.build_info import collect_build_info

    pin: str = UI_DEPENDENCIES[UI_EXTRA_MODULE]
    unknown: str = f"{sys.executable} -m pip install {UI_EXTRA_MODULE}=={pin}"
    try:
        target = detect_install(collect_build_info().source, INSTALL_ROOT)
    except (OSError, ValueError):
        return unknown
    if target.method == METHOD_GIT:
        return f"uv sync --extra ui (in {target.location})"
    if target.installer == INSTALLER_UV:
        return "uv tool install --force \"jarbin-c-coding-style[ui]\""
    if target.installer == INSTALLER_PIP:
        return "python -m pip install \"jarbin-c-coding-style[ui]\""
    if target.installer == INSTALLER_PIPX:
        return f"pipx inject jarbin-c-coding-style {UI_EXTRA_MODULE}=={pin}"
    return unknown


def install_hint() -> str:
    """
        Hint of the error `jccs ui` gives without textual (IDEAS 8.3): the command of `install_command`, and, when
        the installer is unknown, why: another `jccs` on PATH may be the one that has textual.

        Returns
        ----------
        str
            The hint.
    """
    from sources.integrations.update.installers import METHOD_GIT, detect_install
    from sources.utils.build_info import collect_build_info

    command: str = install_command()
    try:
        target = detect_install(collect_build_info().source, INSTALL_ROOT)
    except (OSError, ValueError):
        target = None
    if target is not None and (target.method == METHOD_GIT or target.installer is not None):
        return command
    return (f"the installer of this JCCS is unknown. If you installed textual with pipx or uv, another {PROGRAM_NAME} is first on PATH: "
            f"run {PROGRAM_NAME} doctor. Otherwise install it for this Python: {command}")


def _check_terminal(services: Services) -> None:
    """
        Start-up checks 2 and 2b (plan 17 section 10, ui/10 E1 and E2): both standard streams are terminals with
        cursor control.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            A stream is not a terminal, or TERM cannot draw a full-screen application.
    """
    if not (services.is_tty(services.stdin) and services.is_tty(services.stdout)):
        raise UsageError("jccs ui needs a terminal: stdin or stdout is not a TTY.", "run jccs ui in a terminal; use jccs check in scripts and pipes.")
    term: str = services.env.get("TERM", "")
    if term in DUMB_TERMINALS:
        raise UsageError(f"jccs ui needs a terminal with cursor control: TERM={term or '(unset)'}.", "set TERM (for example TERM=xterm-256color), or use jccs check.")


def _check_textual(services: Services) -> str | None:
    """
        Start-up checks 3 and 4 (plan 17 section 10, ui/10 E3 and E4): Textual is importable, and its version is
        the pin (a different version is a warning).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        str | None
            The version warning, or None when the pin is installed.

        Raises
        ----------
        UiUnavailableError
            Textual is not installed.
    """
    if importlib.util.find_spec(UI_EXTRA_MODULE) is None:
        raise UiUnavailableError(f"jccs ui needs the optional package textual, which {sys.executable} cannot import.", install_hint())
    pin: str = UI_DEPENDENCIES[UI_EXTRA_MODULE]
    try:
        installed: str = metadata.version(UI_EXTRA_MODULE)
    except metadata.PackageNotFoundError:
        return None
    if installed == pin:
        return None
    warning: str = f"Textual {installed} is installed: jccs ui is tested with {pin}. Display problems can come from it; run {install_command()}."
    services.stderr.write(f"{PROGRAM_NAME}: warning: {warning}\n")
    return warning


def has_project(root: Path) -> bool:
    """
        Whether a discovered root is a project (plan 17 section 2): it holds `.JCCS/` or is a git work tree.

        Parameters
        ----------
        root : Path
            Root found by `find_project_root`.

        Returns
        ----------
        bool
            True for a project.
    """
    return (root / PROJECT_DIRECTORY_NAME).is_dir() or (root / GIT_MARKER).exists()


def _project_root(arguments: ParsedArguments, services: Services, config_file: Path | None) -> Path | None:
    """
        Project of the run (plan 17 section 2, U3, U4, U9): `PATH` or the current directory, upward; None when no
        project was found and no `-c` was given.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.
        config_file : Path | None
            Configuration given with `-c`.

        Returns
        ----------
        Path | None
            The project root.

        Raises
        ----------
        UsageError
            More than one PATH, or PATH is not a directory (U3, ui/10 E13).
    """
    operands: tuple[object, ...] = arguments.operands
    if len(operands) > 1:
        raise UsageError("jccs ui takes at most one PATH.", f"Run '{PROGRAM_NAME} ui <project>'.")
    if operands:
        start: Path = services.cwd / Path(str(operands[0]))
        if not start.is_dir():
            raise UsageError(f"Root directory '{start}' does not exist.", "Give the directory of a project.")
        return find_project_root(start)
    root: Path = find_project_root(services.cwd)
    if has_project(root) or config_file is not None:
        return root
    return None


def _configuration_error(root: Path, config_file: Path | None) -> str | None:
    """
        Start-up check 5, changed by UIE-04: an invalid project configuration does not stop the UI; its message is
        shown on Project > Configuration.

        Parameters
        ----------
        root : Path
            Project root.
        config_file : Path | None
            Configuration given with `-c`.

        Returns
        ----------
        str | None
            The loader message, or None when the configuration is valid.
    """
    try:
        if config_file is not None:
            load_project_config_file(config_file)
        else:
            load_project_config(root / PROJECT_DIRECTORY_NAME)
    except JccsError as error:
        hint: str | None = error.hint
        return error_message(error) + (f" ({hint})" if hint else "")
    return None


def _crash_log(services: Services, text: str) -> Path | None:
    """
        Write the traceback of a crash to `<global dir>/logs/ui-<UTC timestamp>.log` (plan 17 section 10), or to the
        temporary directory without a writable global directory (UIE-09).

        Parameters
        ----------
        services : Services
            Process seams.
        text : str
            The traceback.

        Returns
        ----------
        Path | None
            The log file, or None when nothing could be written.
    """
    import tempfile

    from sources.insights.store import global_directory

    name: str = time.strftime("ui-%Y%m%dT%H%M%SZ.log", time.gmtime())
    directories: list[Path] = []
    directory: Path | None = global_directory(services.env)
    if directory is not None:
        directories.append(directory / "logs")
    directories.append(Path(tempfile.gettempdir()))
    for candidate in directories:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            (candidate / name).write_text(text, encoding="utf-8")
        except OSError:
            continue
        return candidate / name
    return None


def start_check_workers(services: Services) -> str | None:
    """
        Start the forkserver of the check workers of the UI (plan 26, section 5.3), before Textual starts its
        threads: it imports the JCCS modules of FORKSERVER_PRELOAD and the manifests of the installed addons (none
        with JCCS_DISABLE_ADDONS), so the UI checks never fork from a job thread. Without it, the UI checks run
        serial.

        Parameters
        ----------
        services : Services
            Process seams (environment of the addon discovery).

        Returns
        ----------
        str | None
            None when the server runs, else the warning the UI shows at start.
    """
    from sources.addons.discovery import addons_disabled
    from sources.constants import FORKSERVER_PRELOAD
    from sources.engine.pool import start_forkserver

    modules: list[str] = list(FORKSERVER_PRELOAD)
    if not addons_disabled(services.env):
        try:
            modules.extend(candidate.module for candidate in services.candidates() if candidate.problem is None)
        except Exception:
            pass
    problem: str | None = start_forkserver(modules)
    if problem is None:
        return None
    return f"Checks run on one core: the check workers could not start ({problem})."


def run_ui(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs ui`: run the start-up checks of plan 17 section 10 (extended by ui/10 UIE-04 and UIE-05), then the
        Textual application. Only this function imports `sources.ui` (plan 17 INVARIANT).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK on quit, INTERNAL after a crash (the log path is printed).

        Raises
        ----------
        UsageError
            No terminal, bad PATH, `--screen` without a project, unknown theme.
        UiUnavailableError
            Textual is missing or cannot be imported.
    """
    flags = arguments.command
    config_file: Path | None = None
    if flags["config"].is_called:
        config_file = resolve_config_argument(services.cwd / Path(str(flags["config"].value)))
        if not config_file.exists():
            raise ProjectEnvironmentError(f"Configuration file '{config_file}' does not exist.")
    root: Path | None = _project_root(arguments, services, config_file)
    screen: UiScreen | None = flags["screen"].value if flags["screen"].is_called else None
    if root is None and screen not in (None, UiScreen.PROJECTS):
        raise UsageError(f"--screen {screen} needs a project.", f"Run it inside a project, or give its directory: {PROGRAM_NAME} ui <project> --screen {screen}.")
    _check_terminal(services)
    pin_warning: str | None = _check_textual(services)
    try:
        from sources.ui.app import run_app
        from sources.ui.themes import theme_names
    except Exception as error:
        raise UiUnavailableError(f"cannot load textual: {type(error).__name__}: {error}.", f"reinstall it: {install_command()}") from error
    theme: str | None = flags["theme"].value if flags["theme"].is_called else None
    if theme is not None and theme not in theme_names():
        raise UsageError(f"Unknown theme '{theme}'.", "Expected one of: " + ", ".join(theme_names()) + ".")
    from sources.ui.options import UiOptions

    rulesets: tuple[str, ...] = tuple(str(value) for value in flags["ruleset"].value)
    if rulesets:
        from sources.rules.rulesets import RulesetRegistry, parse_ruleset_values

        _, problems = parse_ruleset_values(RulesetRegistry.builtin(), rulesets)
        if problems:
            message, hint = problems[0]
            raise UsageError(f"--ruleset: {message}", hint)

    options: UiOptions = UiOptions(
        root=root,
        config_file=config_file,
        screen=screen,
        watch=bool(flags["watch"].value),
        theme=theme,
        mouse=not flags["no_mouse"].value,
        monochrome=bool(arguments.value("no_color")) or "NO_COLOR" in services.env or "JCCS_NO_COLOR" in services.env,
        config_error=_configuration_error(root, config_file) if root is not None else None,
        pin_warning=pin_warning,
        rulesets=rulesets,
        no_suppressions=bool(flags["no_suppressions"].value),
    )
    if arguments.value("no_addons"):
        from types import MappingProxyType

        from sources.constants import DISABLE_ADDONS_VARIABLE

        services = replace(services, env=MappingProxyType({**services.env, DISABLE_ADDONS_VARIABLE: "1"}))
    options = replace(options, pool_warning=start_check_workers(services))
    try:
        return run_app(options, services)
    except Exception:
        log: Path | None = _crash_log(services, traceback.format_exc())
        services.stderr.write(f"{PROGRAM_NAME}: internal error" + (f": the traceback is in {log}\n" if log else "\n"))
        return ExitCode.INTERNAL
