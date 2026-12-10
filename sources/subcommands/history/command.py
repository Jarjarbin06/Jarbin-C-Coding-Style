from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import HISTORY_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class HistoryCommand(Command):
    """
        `jccs history`: recorded check runs of the project (plan 13, section 9).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            HISTORY_COMMAND.
    """

    spec: CommandSpec = HISTORY_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.history.handler).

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
        from sources.subcommands.history.handler import run_history

        return run_history(arguments, services)
