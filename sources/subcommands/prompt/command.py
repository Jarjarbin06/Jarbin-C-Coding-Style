from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import PROMPT_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class PromptCommand(Command):
    """
        `jccs prompt`: shell prompt segment of the last check (plan 14, section 5).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            PROMPT_COMMAND.
    """

    spec: CommandSpec = PROMPT_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.prompt.handler).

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
        from sources.subcommands.prompt.handler import run_prompt

        return run_prompt(arguments, services)
