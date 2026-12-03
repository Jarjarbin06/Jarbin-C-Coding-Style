from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import INFO_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class InfoCommand(Command):
    """
        `jccs info`: program and environment information (plan 02, section 6).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            INFO_COMMAND.
    """

    spec: CommandSpec = INFO_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.info.handler).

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
        from sources.subcommands.info.handler import run_info

        return run_info(arguments, services)
