from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import ROOT_COMMAND
from sources.engine.api import CheckReport
from sources.enums import ExitCode
from sources.services import Services
from sources.ui.jobs import JobContext, JobResult


@dataclass(frozen=True, slots=True)
class CheckRun:
    """
        Structured result of a check job: the reports of the same `run_check` call the command line makes.
        (dataclass)

        Attributes
        ----------
        analysed : CheckReport | None
            Report as analysed (every severity), None when the run failed before the analysis ended.
        report : CheckReport | None
            Report as shown (after `--min-severity` and `--since-last`).
    """

    analysed: CheckReport | None
    report: CheckReport | None


class CheckBackend:
    """
        Calls of the check, findings and fixes screens to JCCS code (ui/04, ui/02 section 10).

        Attributes
        ----------
        services : Services
            Seams of the UI process.
    """

    def __init__(self, services: Services) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services

    def check_body(self, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
        """
            Body of a check job: `run_check` on the parsed argv with the job streams, keeping the reports it
            builds (UIC-06: same code, same files, same exit code as `jccs <argv>`).

            Parameters
            ----------
            argv : Sequence[str]
                `check ...` arguments.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a CheckRun.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.errors.base import JccsError
            from sources.subcommands.check.handler import run_check

            reports: list[tuple[CheckReport, CheckReport]] = []
            try:
                arguments: ParsedArguments = ArgumentParser(ROOT_COMMAND).parse(list(argv))
                context.progress("analyze")
                code: ExitCode = run_check(arguments, context.services, observe=lambda analysed, shown: reports.append((analysed, shown)))
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, CheckRun(None, None))
            analysed, shown = reports[-1] if reports else (None, None)
            return JobResult(code, CheckRun(analysed, shown))
        return body
