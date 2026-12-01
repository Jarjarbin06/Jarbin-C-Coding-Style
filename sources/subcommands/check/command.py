from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import CHECK_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class CheckCommand(Command):
    """
        `jccs check`: scan the project against the active rules.
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            CHECK_COMMAND.
    """

    spec: CommandSpec = CHECK_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the check (see sources.subcommands.check.handler).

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
        from sources.subcommands.check.handler import run_check

        return run_check(arguments, services)
