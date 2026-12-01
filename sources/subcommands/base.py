from abc import ABC, abstractmethod
from typing import ClassVar

from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.enums import ExitCode
from sources.services import Services


class Command(ABC):
    """
        A subcommand: its specification and its handler. Handlers return an exit code or raise a JccsError;
        they never print errors themselves and never exit (plan 01, section 7.1).
        (ABC)

        Attributes
        ----------
        spec : CommandSpec
            Specification of the subcommand (from sources.constants).
    """

    spec: ClassVar[CommandSpec]

    @abstractmethod
    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the subcommand.

            Parameters
            ----------
            arguments : ParsedArguments
                Parsed command line (global flags and subcommand flags).
            services : Services
                Process seams (streams, environment, working directory).

            Returns
            ----------
            ExitCode
                The exit code.

            Raises
            ----------
            JccsError
                Any error to report to the user.
        """
