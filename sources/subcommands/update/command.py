from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import UPDATE_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class UpdateCommand(Command):
    """
        `jccs update`: update JCCS itself (plan 02 section 7, plan 12).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            UPDATE_COMMAND.
    """

    spec: CommandSpec = UPDATE_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.update.handler).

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
        from sources.subcommands.update.handler import run_update

        return run_update(arguments, services)
