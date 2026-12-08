from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import INIT_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class InitCommand(Command):
    """
        `jccs init`: set up a project (plan 16, section 3).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            INIT_COMMAND.
    """

    spec: CommandSpec = INIT_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.init.handler).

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
        from sources.subcommands.init.handler import run_init

        return run_init(arguments, services)
