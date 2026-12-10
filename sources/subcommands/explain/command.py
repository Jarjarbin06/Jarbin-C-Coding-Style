from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import EXPLAIN_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class ExplainCommand(Command):
    """
        `jccs explain`: why a rule exists (plan 15).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            EXPLAIN_COMMAND.
    """

    spec: CommandSpec = EXPLAIN_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.explain.handler).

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
        from sources.subcommands.explain.handler import run_explain

        return run_explain(arguments, services)
