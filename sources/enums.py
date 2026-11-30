from enum import Enum, IntEnum, StrEnum, auto


class ExitCode(IntEnum):
    """
        Process exit codes returned by JCCS (see docs/plans/02-cli-specification.md, section 8).
        (IntEnum)

        Attributes
        ----------
        OK : int
            Run completed and nothing blocking was found.
        INTERNAL : int
            Unexpected internal failure (bug in JCCS or in a flag/rule definition).
        USAGE : int
            Invalid command line (unknown flag, bad value, conflicting flags...).
        CONFIG : int
            Invalid configuration or rule file content.
        ENVIRONMENT : int
            Environment problem (filesystem, git, network, missing dependency).
        TIMEOUT : int
            The run exceeded its time budget.
        FINDINGS : int
            Coding style violations were found (Epitech convention).
        INTERRUPTED : int
            The run was interrupted by the user (SIGINT).
    """

    # Run completed and nothing blocking was found.
    OK = 0
    # Unexpected internal failure.
    INTERNAL = 1
    # Invalid command line.
    USAGE = 2
    # Invalid configuration or rule file content.
    CONFIG = 3
    # Environment problem (filesystem, git, network, dependency).
    ENVIRONMENT = 4
    # Time budget exceeded.
    TIMEOUT = 5
    # Coding style violations found (Epitech convention).
    FINDINGS = 84
    # Interrupted by the user (128 + SIGINT).
    INTERRUPTED = 130


class RepeatPolicy(Enum):
    """
        Behaviour of a flag when it appears more than once on the command line.
        (Enum)

        Attributes
        ----------
        FORBID : RepeatPolicy
            A second occurrence is a usage error.
        LAST_WINS : RepeatPolicy
            Each occurrence replaces the previous value.
        ACCUMULATE : RepeatPolicy
            Values of every occurrence are collected into one tuple (not allowed for switches).
    """

    # A second occurrence is a usage error.
    FORBID = auto()
    # Each occurrence replaces the previous value.
    LAST_WINS = auto()
    # Values of every occurrence are collected into one tuple.
    ACCUMULATE = auto()


class OutputFormat(StrEnum):
    """
        Report formats available for `check --format`.
        (StrEnum)

        Attributes
        ----------
        TEXT : str
            Human-readable terminal output.
        JSON : str
            JSON report (contract v1, plan 08).
        JUNIT : str
            JUnit XML report.
        SARIF : str
            SARIF 2.1.0 report.
        GITHUB : str
            GitHub Actions workflow annotations.
    """

    # Human-readable terminal output.
    TEXT = "text"
    # JSON report.
    JSON = "json"
    # JUnit XML report.
    JUNIT = "junit"
    # SARIF 2.1.0 report.
    SARIF = "sarif"
    # GitHub Actions workflow annotations.
    GITHUB = "github"


class SelfTestFormat(StrEnum):
    """
        Report formats available for `test --format`.
        (StrEnum)

        Attributes
        ----------
        TEXT : str
            Human-readable terminal output.
        JSON : str
            JSON report.
        JUNIT : str
            JUnit XML report.
    """

    # Human-readable terminal output.
    TEXT = "text"
    # JSON report.
    JSON = "json"
    # JUnit XML report.
    JUNIT = "junit"


class Shell(StrEnum):
    """
        Shells supported by `--completion`.
        (StrEnum)

        Attributes
        ----------
        BASH : str
            GNU Bash.
        ZSH : str
            Z shell.
        FISH : str
            Fish shell.
    """

    # GNU Bash.
    BASH = "bash"
    # Z shell.
    ZSH = "zsh"
    # Fish shell.
    FISH = "fish"


class SeverityLevel(StrEnum):
    """
        Diagnostic severity levels, from least to most severe (plan 03, section 4).
        (StrEnum)

        Attributes
        ----------
        INFO : str
            Advisory, never fails by default.
        MINOR : str
            Style deviation.
        MAJOR : str
            Clear violation of a mandatory rule.
        FATAL : str
            Hard constraint, or the code cannot be meaningfully checked.
    """

    # Advisory, never fails by default.
    INFO = "info"
    # Style deviation.
    MINOR = "minor"
    # Clear violation of a mandatory rule.
    MAJOR = "major"
    # Hard constraint, or the code cannot be meaningfully checked.
    FATAL = "fatal"


class UpdateChannel(StrEnum):
    """
        Release channels available for `update --channel`.
        (StrEnum)

        Attributes
        ----------
        STABLE : str
            Stable releases only.
        BETA : str
            Pre-releases included.
    """

    # Stable releases only.
    STABLE = "stable"
    # Pre-releases included.
    BETA = "beta"
