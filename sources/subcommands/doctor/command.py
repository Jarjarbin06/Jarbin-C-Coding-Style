from sources.cli.arguments import CommandSpec
from sources.cli.context import ParsedArguments
from sources.constants import DOCTOR_COMMAND
from sources.enums import ExitCode
from sources.services import Services
from sources.subcommands.base import Command


class DoctorCommand(Command):
    """
        `jccs doctor`: health of the installation and the project (plan 16, section 4).
        (ABC -> Command)

        Attributes
        ----------
        spec : CommandSpec
            DOCTOR_COMMAND.
    """

    spec: CommandSpec = DOCTOR_COMMAND

    def run(self, arguments: ParsedArguments, services: Services) -> ExitCode:
        """
            Run the command (see sources.subcommands.doctor.handler).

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
        from sources.subcommands.doctor.handler import run_doctor

        return run_doctor(arguments, services)
