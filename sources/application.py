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
    try:
        from sources.subcommands.runner import dispatch

        return int(dispatch(ArgumentParser(ROOT_COMMAND).parse(tokens), services))
    except JccsError as error:
        report_error(services, error)
        return int(error.exit_code)
    except KeyboardInterrupt:
        services.stderr.write(f"{PROGRAM_NAME}: interrupted\n")
        return int(ExitCode.INTERRUPTED)
    except Exception as error:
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
