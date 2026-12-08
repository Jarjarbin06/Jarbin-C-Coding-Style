from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import STATS_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class StatsCommand(Command):
    """
        `jccs stats`: statistics of the project (plan 13, section 8).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            STATS_COMMAND.
    """

    spec: CommandSpec = STATS_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.stats.handler).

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
        from sources.subcommands.stats.handler import run_stats

        return run_stats(arguments, services)
