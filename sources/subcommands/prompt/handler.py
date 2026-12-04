import time

from sources.cli.context import CommandArguments, ParsedArguments
from sources.constants import PROGRAM_VERSION
from sources.enums import ExitCode, PromptShell, PromptSymbols
from sources.errors.exceptions import UsageError
from sources.integrations.shell.snippets import render_snippet
from sources.integrations.shell.status import read_segment
from sources.services import Services


def run_prompt(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs prompt`: print the prompt snippet of a shell (`--shell`) or the segment of the current directory
        (`--status`). Never writes a file (plan 14, section 5.11).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, also when there is no segment to print.

        Raises
        ----------
        UsageError
            Neither --shell nor --status is given.
    """
    flags: CommandArguments = arguments.command
    symbols: PromptSymbols = PromptSymbols(flags["symbols"].value)
    if flags["shell"].is_called:
        services.stdout.write(render_snippet(PromptShell(flags["shell"].value), symbols, PROGRAM_VERSION))
        return ExitCode.OK
    if flags["status"].is_called:
        segment: str | None = read_segment(services.cwd.resolve(), symbols, int(time.time()))
        if segment is not None:
            services.stdout.write(segment + "\n")
        return ExitCode.OK
    raise UsageError("jccs prompt needs --shell or --status.", "Print the snippet of your shell with: jccs prompt --shell zsh")
