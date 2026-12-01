from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import RULE_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class RuleCommand(Command):
    """
        `jccs rule`: manage and inspect rules.
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            RULE_COMMAND.
    """

    spec: CommandSpec = RULE_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the selected action (see sources.subcommands.rule.handler).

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
        from sources.subcommands.rule.handler import run_rule

        return run_rule(arguments, services)
