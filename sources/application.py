import dataclasses
import errno
import os
import sys
import traceback
from collections.abc import Sequence
from typing import NoReturn

from sources.cli.parser import ArgumentParser
from sources.constants import PROGRAM_NAME, ROOT_COMMAND
from sources.enums import ExitCode
from sources.errors.base import JccsError, error_message
from sources.services import Services


# Environment variable that makes internal errors print their Python traceback.
DEBUG_VARIABLE: str = "JCCS_DEBUG"

# Top-level packages of JCCS itself: a missing module of these is an internal error, any other is a broken install.
OWN_PACKAGES: tuple[str, ...] = ("sources", "jccs_api")

# Hint of a missing dependency module (plan 29 M5: `jccs doctor` cannot run either, so the hint names the installers).
MISSING_MODULE_HINT: str = ("Reinstall JCCS with its installer (pipx reinstall jarbin-c-coding-style, or uv sync in a checkout), "
                            "then run jccs doctor.")


# Errors of a write to standard output that end the run with a clean environment error (plan 37, HARDEN-10): full
# disk or device (`/dev/full`), quota, file too large. Only writes give them; any other OSError stays an internal error.
OUTPUT_ERRNOS: frozenset[int] = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EFBIG})

def _error_parts(error: JccsError) -> tuple[str, str | None]:
    """
        Description and hint of an error (JccsError stores them joined by a newline).

        Parameters
        ----------
        error : JccsError
            The error.

        Returns
        ----------
        tuple[str, str | None]
            The description and the hint.
    """
    message: str = error_message(error)
    hint: str | None = error.hint
    return message, hint


def report_error(services: Services, error: JccsError) -> None:
    """
        Print an error the way the CLI contract says (plan 02, section 8): `jccs: error: <message>`, then an
        optional `hint:` line, on stderr.

        Parameters
        ----------
        services : Services
            Process seams.
        error : JccsError
            The error.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.outputs.terminal.style import Style

    style: Style = Style(services.color_enabled(services.stderr))
    message, hint = _error_parts(error)
    services.stderr.write(f"{PROGRAM_NAME}: {style.error('error')}: {message}\n")
    if hint:
        for line in hint.split("\n"):
            services.stderr.write(f"{style.notice('hint')}: {line}\n")


def _report_renamed_configs(services: Services) -> None:
    """
        Print a notice on stderr for each project config file renamed from `.jccs.ini` to `jccs.ini` during the run
        (until 4.0.0).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.legacy import take_renamed_configs
    from sources.constants import LEGACY_CONFIG_FILE_NAME

    for path in take_renamed_configs():
        services.stderr.write(f"{PROGRAM_NAME}: notice: renamed {path.with_name(LEGACY_CONFIG_FILE_NAME)} to {path.name} (JCCS 3.2.0); commit the rename.\n")


def _after_command(services: Services, tokens: Sequence[str]) -> None:
    """
        End of a command of the real process: the update check, question and notice of plan 35
        (`sources/setup/update_notice.py:after_command`); nothing it does may change the exit code.

        Parameters
        ----------
        services : Services
            Process seams.
        tokens : Sequence[str]
            Arguments after the program name.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        from sources.setup.update_notice import after_command

        after_command(services, tokens)
    except (JccsError, OSError, ValueError):
        pass


def _silence_closed_stdout(services: Services) -> None:
    """
        The reader of standard output went away (`jccs ... | head`): point the process stdout at the null device, so
        that the final flush of the interpreter raises nothing, and print nothing.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.
    """
    if services.stdout is not sys.stdout:
        return
    try:
        devnull: int = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass


def main(argv: Sequence[str] | None = None, services: Services | None = None) -> int:
    """
        Process entry point: parse the command line, dispatch it, and turn every error into its exit code. This
        is the only place that translates exceptions (plan 01, ARCH-05); nothing below it prints errors or exits.

        Parameters
        ----------
        argv : Sequence[str] | None
            Command-line arguments without the program name (default: sys.argv[1:]).
        services : Services | None
            Process seams (default: the real process).

        Returns
        ----------
        int
            The exit code.
    """
    services = services or Services.from_process()
    tokens: Sequence[str] = sys.argv[1:] if argv is None else argv
    if services.stderr is None:
        services = dataclasses.replace(services, stderr=open(os.devnull, "w", encoding="utf-8"))
    if services.stdout is None:
        services.stderr.write(f"{PROGRAM_NAME}: error: standard output is closed.\n")
        services.stderr.write("hint: run jccs with an open standard output, or redirect it to a file or /dev/null.\n")
        return int(ExitCode.ENVIRONMENT)
    try:
        from sources.subcommands.runner import dispatch

        code: int = int(dispatch(ArgumentParser(ROOT_COMMAND).parse(tokens), services))
        if services.user_session:
            _after_command(services, tokens)
        services.stdout.flush()
        return code
    except JccsError as error:
        report_error(services, error)
        return int(error.exit_code)
    except KeyboardInterrupt:
        services.stderr.write(f"{PROGRAM_NAME}: interrupted\n")
        return int(ExitCode.INTERRUPTED)
    except BrokenPipeError:
        _silence_closed_stdout(services)
        return int(ExitCode.OK)
    except Exception as error:
        if isinstance(error, OSError) and error.errno in OUTPUT_ERRNOS:
            _silence_closed_stdout(services)
            services.stderr.write(f"{PROGRAM_NAME}: error: cannot write the output: {error.strerror or error}.\n")
            return int(ExitCode.ENVIRONMENT)
        if isinstance(error, ModuleNotFoundError) and error.name is not None and error.name.split(".")[0] not in OWN_PACKAGES:
            # Written without the style module: it may be the one missing.
            services.stderr.write(f"{PROGRAM_NAME}: error: the Python module '{error.name}' is missing: this installation of JCCS is incomplete.\n")
            services.stderr.write(f"hint: {MISSING_MODULE_HINT}\n")
            return int(ExitCode.ENVIRONMENT)
        services.stderr.write(f"{PROGRAM_NAME}: internal error: {type(error).__name__}: {error}\n")
        if services.env.get(DEBUG_VARIABLE):
            services.stderr.write(traceback.format_exc())
        else:
            services.stderr.write(f"hint: set {DEBUG_VARIABLE}=1 to print the traceback, and please report the issue.\n")
        return int(ExitCode.INTERNAL)
    finally:
        _report_renamed_configs(services)
        try:
            services.stdout.flush()
        except (OSError, ValueError):
            _silence_closed_stdout(services)
        try:
            services.stderr.flush()
        except (OSError, ValueError):
            pass


def run() -> NoReturn:
    """
        Run JCCS as a process: the single place that calls sys.exit.

        Returns
        ----------
        NoReturn
            Never returns.
    """
    sys.exit(main())
