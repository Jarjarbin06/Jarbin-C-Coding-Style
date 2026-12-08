from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import SCORE_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class ScoreCommand(Command):
    """
        `jccs score`: score of the last check (plan 13, section 7).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            SCORE_COMMAND.
    """

    spec: CommandSpec = SCORE_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.score.handler).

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
        from sources.subcommands.score.handler import run_score

        return run_score(arguments, services)
