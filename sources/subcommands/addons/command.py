from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import ADDONS_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class AddonsCommand(Command):
    """
        `jccs addons`: list, show and check the installed addons (plan 18, section 6.2).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            ADDONS_COMMAND.
    """

    spec: CommandSpec = ADDONS_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.addons.handler).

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
        from sources.subcommands.addons.handler import run_addons

        return run_addons(arguments, services)
