from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import WATCH_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class WatchCommand(Command):
    """
        `jccs watch`: check the project again after every file change (plan 14, section 2).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            WATCH_COMMAND.
    """

    spec: CommandSpec = WATCH_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.watch.handler).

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
        from sources.subcommands.watch.handler import run_watch

        return run_watch(arguments, services)
