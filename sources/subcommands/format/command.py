from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import FORMAT_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class FormatCommand(Command):
    """
        `jccs format`: apply the safe layout fixes of the active rules until none applies (plan 34).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            FORMAT_COMMAND.
    """

    spec: CommandSpec = FORMAT_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the format (see sources.subcommands.format.handler).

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
        from sources.subcommands.format.handler import run_format

        return run_format(arguments, services)
