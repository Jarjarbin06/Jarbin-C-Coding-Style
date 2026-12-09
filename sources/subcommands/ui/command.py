from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import UI_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class UiCommand(Command):
    """
        `jccs ui`: the terminal user interface (plan 17, ui/ plans).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            UI_COMMAND.
    """

    spec: CommandSpec = UI_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.ui.handler).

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
        from sources.subcommands.ui.handler import run_ui

        return run_ui(arguments, services)
