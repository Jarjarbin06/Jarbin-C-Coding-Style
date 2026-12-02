from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import TEST_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class TestCommand(Command):
    """
        `jccs test`: run the self-test and the development test suite (plan 11, section 8).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            TEST_COMMAND.
    """

    spec: CommandSpec = TEST_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.test.handler).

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
        from sources.subcommands.test.handler import run_test

        return run_test(arguments, services)
