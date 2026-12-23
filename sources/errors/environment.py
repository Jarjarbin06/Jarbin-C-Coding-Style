from sources.enums import ExitCode
from sources.errors.base import JccsError


class ProjectEnvironmentError(JccsError):
    """
        The project cannot be read or its JCCS directory cannot be created (filesystem, git...).
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT


class HistoryStoreError(JccsError):
    """
        The history store of the global directory (`~/.JCCS-global/history-3.sqlite`) cannot be used: unreadable,
        corrupt, locked or written by a newer JCCS (plan 13, section 2.5).
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT


class MemoryLimitError(ProjectEnvironmentError):
    """
        A check needs more memory than its budget (`[jccs] max_memory`, `--max-memory`; plan 38, MEM-08): a file whose
        estimate alone exceeds it, or a run the watchdog stopped near it. No report is written.
        (JException -> JccsError -> ProjectEnvironmentError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT


class UiUnavailableError(JccsError):
    """
        `jccs ui` cannot start in this installation: Textual is missing or broken (plan 17 U14, ui/10 E3 and E5).
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT
