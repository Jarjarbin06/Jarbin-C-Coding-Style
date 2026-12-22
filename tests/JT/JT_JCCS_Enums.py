from jarbin_toolkit_jartest import JarTest, Assertion

from .helpers import suite_exit_code

from sources.enums import ExitCode, OutputFormat, RepeatPolicy, SelfTestFormat, SeverityLevel, Shell, UpdateChannel


# ---------------------------------------------------------------------------
# ExitCode
# ---------------------------------------------------------------------------

def JT_exit_code_values() -> None:
    """
        Exit codes keep the values documented in the CLI specification.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(int(ExitCode.OK), 0, "invalid OK")
    Assertion.eq(int(ExitCode.INTERNAL), 1, "invalid INTERNAL")
    Assertion.eq(int(ExitCode.USAGE), 2, "invalid USAGE")
    Assertion.eq(int(ExitCode.CONFIG), 3, "invalid CONFIG")
    Assertion.eq(int(ExitCode.ENVIRONMENT), 4, "invalid ENVIRONMENT")
    Assertion.eq(int(ExitCode.TIMEOUT), 5, "invalid TIMEOUT")
    Assertion.eq(int(ExitCode.UPDATE_AVAILABLE), 10, "invalid UPDATE_AVAILABLE")
    Assertion.eq(int(ExitCode.FINDINGS), 84, "invalid FINDINGS")
    Assertion.eq(int(ExitCode.INTERRUPTED), 130, "invalid INTERRUPTED")


def JT_exit_code_unique() -> None:
    """
        No two exit codes share a value (an alias would silently merge two outcomes).

        Returns
        ----------
        None
            Nothing.
    """
    # Iterating an Enum skips aliases, so a duplicate value only shows as a member missing from the iteration.
    Assertion.eq(len(list(ExitCode)), len(ExitCode.__members__), "exit code alias found")


# ---------------------------------------------------------------------------
# RepeatPolicy
# ---------------------------------------------------------------------------

def JT_repeat_policy_members() -> None:
    """
        RepeatPolicy exposes exactly the three documented behaviours.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(
        [policy.name for policy in RepeatPolicy],
        ["FORBID", "LAST_WINS", "ACCUMULATE"],
        "invalid repeat policies"
    )


# ---------------------------------------------------------------------------
# String enums
# ---------------------------------------------------------------------------

def JT_output_format_values() -> None:
    """
        OutputFormat values are the ones typed after `check --format`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(
        [str(member) for member in OutputFormat],
        ["text", "json", "junit", "sarif", "github", "codeclimate", "checkstyle", "jsonl", "markdown"],
        "invalid output formats"
    )
    Assertion(OutputFormat("json") is OutputFormat.JSON, "lookup by value failed")


def JT_self_test_format_subset() -> None:
    """
        Every `test --format` value is also a `check --format` value.

        Returns
        ----------
        None
            Nothing.
    """
    for member in SelfTestFormat:
        Assertion.contain(
            [str(value) for value in OutputFormat],
            str(member),
            f"self-test format '{member}' unknown to OutputFormat"
        )


def JT_severity_level_order() -> None:
    """
        Severity levels are declared from least to most severe.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(
        list(SeverityLevel),
        [SeverityLevel.INFO, SeverityLevel.MINOR, SeverityLevel.MAJOR, SeverityLevel.FATAL],
        "invalid severity order"
    )
    Assertion.eq(
        [str(level) for level in SeverityLevel],
        ["info", "minor", "major", "fatal"],
        "invalid severity values"
    )


def JT_shell_values() -> None:
    """
        Shell values are the ones accepted by `--completion`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([str(shell) for shell in Shell], ["bash", "zsh", "fish"], "invalid shells")


def JT_update_channel_values() -> None:
    """
        UpdateChannel values are the ones accepted by `update --channel`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([str(channel) for channel in UpdateChannel], ["stable", "beta"], "invalid channels")


def JT_str_enum_compare_as_str() -> None:
    """
        String enums compare equal to their raw value, so they can be printed or serialised directly.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(OutputFormat.SARIF == "sarif", "OutputFormat is not a str")
    Assertion(SeverityLevel.FATAL == "fatal", "SeverityLevel is not a str")
    Assertion(f"{Shell.ZSH}" == "zsh", "Shell does not format as its value")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/enums.py.
JTT_JCCS_Enums: JarTest = JarTest()
JTT_JCCS_Enums.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_Enums.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_Enums))
