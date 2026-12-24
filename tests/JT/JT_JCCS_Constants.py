from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from .helpers import suite_exit_code

from sources.cli.arguments import CommandSpec, FlagSpec
from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import CHECK_FLAGS, PROGRAM_NAME, ROOT_COMMAND, WATCH_FIRST_VERSION, WATCH_FLAGS
from sources.enums import OutputFormat, SelfTestFormat, SeverityLevel, UpdateChannel
from sources.errors.usage import (
    ConflictingFlagsError,
    InvalidFlagValueError,
    MissingRequiredFlagError,
    UnexpectedArgumentError,
    UnknownFlagError,
)
from sources.utils.versions import parse_version
from tests.JT.helpers import expect_error


# Parser built on the real JCCS command tree.
JCCS_PARSER: ArgumentParser = ArgumentParser(ROOT_COMMAND)


def _parse(*argv: str) -> ParsedArguments:
    """
        Parse tokens with the real JCCS command tree.

        Parameters
        ----------
        *argv : str
            Tokens, without the program name.

        Returns
        ----------
        ParsedArguments
            The parse result.

        Raises
        ----------
        UsageError
            The command line is invalid.
    """
    return JCCS_PARSER.parse(argv)


# ---------------------------------------------------------------------------
# Tree shape
# ---------------------------------------------------------------------------

def JT_tree_root() -> None:
    """
        The root command is the program and owns the sixteen documented subcommands.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ROOT_COMMAND.name, PROGRAM_NAME, "root is not the program")
    Assertion.eq(PROGRAM_NAME, "jccs", "invalid program name")
    Assertion.eq(
        ROOT_COMMAND.subcommand_names,
        ("check", "watch", "format", "rule", "info", "update", "test", "explain", "stats", "score", "history", "doctor", "init", "prompt", "ui", "addons"),
        "invalid subcommands"
    )


def JT_tree_every_switch_parses_alone() -> None:
    """
        Every switch of every command parses on its own (except those requiring another flag).

        Returns
        ----------
        None
            Nothing.
    """
    for chain in ROOT_COMMAND.walk():
        command: CommandSpec = chain[-1]
        path: list[str] = [parent.name for parent in chain[1:]]

        for flag in command.flags:
            if not flag.is_switch or flag.requires:
                continue

            for token in flag.tokens:
                parsed: ParsedArguments = _parse(*path, token)

                Assertion(parsed.command[flag.name].is_called, f"'{' '.join([*path, token])}' not parsed")


def JT_tree_flags_documented() -> None:
    """
        Every flag description is a sentence ending with a period.

        Returns
        ----------
        None
            Nothing.
    """
    for chain in ROOT_COMMAND.walk():
        flag: FlagSpec

        for flag in chain[-1].flags:
            Assertion(flag.description.endswith("."), f"'{chain[-1].name} {flag.display_name}' description")


# ---------------------------------------------------------------------------
# Global flags
# ---------------------------------------------------------------------------

def JT_global_inherited_flags() -> None:
    """
        `--no-color`, `-h` and `--help` work before and after a subcommand.

        Returns
        ----------
        None
            Nothing.
    """
    for argv in (("--no-color", "check"), ("check", "--no-color"), ("info", "--no-color")):
        Assertion(_parse(*argv).root["no_color"].is_called, f"{argv}: --no-color not recorded")

    Assertion(_parse("rule", "-h").is_called("usage"), "-h not inherited")
    Assertion(_parse("update", "--help").is_called("help"), "--help not inherited")


def JT_global_actions_exclusive() -> None:
    """
        Global action flags cannot be combined.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(ConflictingFlagsError, _parse, "-h", "--help", message="-h --help accepted")
    expect_error(ConflictingFlagsError, _parse, "-v", "--paths", message="-v --paths accepted")
    expect_error(ConflictingFlagsError, _parse, "--help", "check", "-h", message="inherited duplicates accepted")


def JT_global_completion() -> None:
    """
        `--completion` takes a supported shell.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(str(_parse("--completion", "zsh").value("completion")), "zsh", "shell not parsed")

    error: InvalidFlagValueError | None = expect_error(InvalidFlagValueError, _parse, "--completion", "tcsh")

    if error is not None:
        Assertion.eq(error.hint, "Expected one of: bash, zsh, fish.", "invalid hint")


def JT_global_version_not_inherited() -> None:
    """
        `-v` is a root-only flag; inside `check` the close `-V` is suggested.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError | None = expect_error(UnknownFlagError, _parse, "check", "-v")

    Assertion(error is not None and error.hint is not None and "'-V'" in error.hint, "-V not suggested")


def JT_watch_flags_since() -> None:
    """
        A flag `watch` shares with `check` is in `watch` since 2.2.0 at the earliest (the release that added `watch`),
        and since its own release when `check` got it later; the flags of `watch` alone are 2.2.0 or later.

        Returns
        ----------
        None
            Nothing.
    """
    check: dict[str, str] = {flag.name: flag.since for flag in CHECK_FLAGS}
    for flag in WATCH_FLAGS:
        Assertion(parse_version(flag.since) >= parse_version(WATCH_FIRST_VERSION), f"watch {flag.long} since {flag.since}")
        if check.get(flag.name) and parse_version(check[flag.name]) > parse_version(WATCH_FIRST_VERSION):
            Assertion.eq(flag.since, check[flag.name], f"watch {flag.long} since")
    watch: dict[str, str] = {flag.name: flag.since for flag in WATCH_FLAGS}
    Assertion.eq((watch["min_severity"], watch["cache"], watch["parallel"]), ("2.2.0", "2.2.0", "3.3.0"), "watch since values")


def JT_version_flags_per_command() -> None:
    """
        `info --version` and the global `--version` are different flags.

        Returns
        ----------
        None
            Nothing.
    """
    info: ParsedArguments = _parse("info", "--version")
    root: ParsedArguments = _parse("--version", "info")

    Assertion(info.command["version"].is_called, "info --version not recorded on info")
    Assertion(not info.root["version"].is_called, "info --version recorded on the root")
    Assertion(root.root["version"].is_called, "global --version not recorded on the root")
    Assertion(root.is_called("version"), "global --version not visible from info")


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------

def JT_check_defaults() -> None:
    """
        `check` alone reports the documented defaults.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("check")

    Assertion.eq(parsed.value("root"), Path("."), "invalid root")
    Assertion.eq(parsed.value("format"), OutputFormat.TEXT, "invalid format")
    Assertion.eq(parsed.value("fail_on"), SeverityLevel.MINOR, "invalid fail-on")
    Assertion.eq(parsed.value("max_errors"), 0, "invalid max-errors")
    Assertion.eq(parsed.value("exclude"), (), "invalid exclude")
    Assertion.eq(parsed.value("only"), (), "invalid only")
    Assertion.eq(parsed.value("override"), (), "invalid override")
    Assertion(parsed.value("parallel") is None, "invalid parallel")


def JT_check_rule_selection() -> None:
    """
        `-R` collects selectors, `-S` (rule, arg, value) tuples and `--ruleset` sets.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse(
        "check",
        "-R", "C-F4", "jccs:epitech/functions/*",
        "--only", "C-L*:indent",
        "-S", "C-F4", "max_lines", "30",
        "--override", "jccs:linux/functions/line_length", "max_columns", "100",
        "--ruleset", "linux", "--ruleset", "c=gnu",
    )

    Assertion.eq(parsed.value("only"), ("C-F4", "jccs:epitech/functions/*", "C-L*:indent"), "invalid --only")
    Assertion.eq(
        parsed.value("override"),
        (("C-F4", "max_lines", "30"), ("jccs:linux/functions/line_length", "max_columns", "100")),
        "invalid --override"
    )
    Assertion.eq(parsed.value("ruleset"), ("linux", "c=gnu"), "invalid --ruleset")


def JT_check_paths() -> None:
    """
        Path flags convert to Path and `--exclude` accumulates.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("check", "-r", "src", "-e", "a", "b", "--exclude", "c", "-o", "-")

    Assertion.eq(parsed.value("root"), Path("src"), "invalid root")
    Assertion.eq(parsed.value("exclude"), (Path("a"), Path("b"), Path("c")), "invalid exclude")
    Assertion.eq(parsed.value("output"), Path("-"), "invalid output")


def JT_check_typed_values() -> None:
    """
        Typed `check` values are converted.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse(
        "check", "-f", "sarif", "--fail-on", "major", "--max-errors", "12", "--timeout", "1.5", "-p", "4"
    )

    Assertion.eq(parsed.value("format"), OutputFormat.SARIF, "invalid format")
    Assertion.eq(parsed.value("fail_on"), SeverityLevel.MAJOR, "invalid fail-on")
    Assertion.eq(parsed.value("max_errors"), 12, "invalid max-errors")
    Assertion.eq(parsed.value("timeout"), 1.5, "invalid timeout")
    Assertion.eq(parsed.value("parallel"), 4, "invalid parallel")
    Assertion(_parse("check", "--parallel", "auto").value("parallel") is None, "auto not mapped to None")


def JT_check_invalid_values() -> None:
    """
        Invalid `check` values are usage errors.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(InvalidFlagValueError, _parse, "check", "-f", "xml", message="unknown format accepted")
    expect_error(InvalidFlagValueError, _parse, "check", "--max-errors", "-1", message="negative budget accepted")
    expect_error(InvalidFlagValueError, _parse, "check", "-p", "0", message="zero workers accepted")
    expect_error(InvalidFlagValueError, _parse, "check", "--timeout", "0", message="zero timeout accepted")
    expect_error(InvalidFlagValueError, _parse, "check", "--root=", message="empty root accepted")


def JT_check_relations() -> None:
    """
        `check` conflicts, requirements and verbosity levels are enforced.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(MissingRequiredFlagError, _parse, "check", "--diff", message="--diff without --fix accepted")
    Assertion(_parse("check", "--fix", "--diff").is_called("diff"), "--fix --diff rejected")

    expect_error(ConflictingFlagsError, _parse, "check", "--no-log", "-j", message="--no-log --json-log accepted")
    expect_error(ConflictingFlagsError, _parse, "check", "--show-log", "--no-log", message="--no-log --show-log accepted")
    expect_error(ConflictingFlagsError, _parse, "check", "--cache", "c", "--no-cache", message="cache conflict accepted")
    expect_error(
        ConflictingFlagsError, _parse, "check", "--changed-only", "main", "--stdin-filelist",
        message="--changed-only --stdin-filelist accepted"
    )
    expect_error(ConflictingFlagsError, _parse, "check", "-s", "-V", message="-s -V accepted")
    expect_error(ConflictingFlagsError, _parse, "check", "-sV", message="-sV accepted")
    expect_error(
        ConflictingFlagsError, _parse, "check", "--super-silent", "--extreme-silent", message="silent levels accepted"
    )


# ---------------------------------------------------------------------------
# rule
# ---------------------------------------------------------------------------

def JT_rule_actions() -> None:
    """
        `rule` actions parse their values (one qualified ID or code per rule); their short tokens do not clash with
        `check`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_parse("rule", "-c", "custom", "my-rule").value("create"), ("custom", "my-rule"), "invalid create")
    Assertion.eq(_parse("rule", "-s", "C-F4", "max_lines", "20").value("set"), ("C-F4", "max_lines", "20"), "invalid set")
    Assertion.eq(_parse("rule", "--import", "a.ini").value("import_rule"), Path("a.ini"), "invalid import")
    Assertion.eq(
        _parse("rule", "--export", "jccs:epitech/functions/number_of_lines", "out.ini").value("export"),
        ("jccs:epitech/functions/number_of_lines", Path("out.ini")),
        "invalid export"
    )
    for action in ("show", "enable", "disable", "delete", "reset", "duplicate"):
        Assertion.eq(_parse("rule", f"--{action}", "CLINUX-G1").value(action), "CLINUX-G1", f"invalid {action}")
        expect_error(UnexpectedArgumentError, _parse, "rule", f"--{action}", "functions", "number_of_lines", message=f"2.x --{action} pair accepted")
    parsed: ParsedArguments = _parse("rule", "--list-rulesets", "--json", "--ruleset", "linux")
    Assertion(parsed.is_called("list_rulesets") and parsed.is_called("json"), "invalid list-rulesets")
    Assertion.eq(parsed.value("ruleset"), ("linux",), "invalid rule --ruleset")


def JT_rule_actions_exclusive() -> None:
    """
        Only one `rule` action per run; modifiers like `--json` and `--category` can be added.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(ConflictingFlagsError, _parse, "rule", "-l", "--show", "C-F4", message="two actions accepted")
    expect_error(ConflictingFlagsError, _parse, "rule", "--list-rulesets", "--show", "C-F4", message="--list-rulesets with another action accepted")

    parsed: ParsedArguments = _parse("rule", "--list", "--json", "--category", "functions")

    Assertion(parsed.is_called("list"), "--list lost")
    Assertion.eq(parsed.value("category"), "functions", "invalid category")


# ---------------------------------------------------------------------------
# info / update / test
# ---------------------------------------------------------------------------

def JT_info_exclusive() -> None:
    """
        `info` prints one thing at a time and `--json`/`--plain` cannot be combined.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(ConflictingFlagsError, _parse, "info", "--author", "--contact", message="two infos accepted")
    expect_error(ConflictingFlagsError, _parse, "info", "--json", "--plain", message="--json --plain accepted")
    Assertion(_parse("info", "--author", "--plain").is_called("plain"), "--author --plain rejected")


def JT_update_flags() -> None:
    """
        `update` parses its channel and rejects incompatible actions.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_parse("update").value("channel"), UpdateChannel.STABLE, "invalid default channel")
    Assertion.eq(_parse("update", "--channel", "beta").value("channel"), UpdateChannel.BETA, "invalid channel")

    expect_error(ConflictingFlagsError, _parse, "update", "--rollback", "--pin", "1.0", message="--rollback --pin")
    expect_error(ConflictingFlagsError, _parse, "update", "--rollback", "--channel", "beta", message="--rollback --channel")
    expect_error(ConflictingFlagsError, _parse, "update", "--check", "--notes", message="--check --notes accepted")


def JT_test_flags() -> None:
    """
        `test` parses its format, seed and timeout.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("test", "-f", "junit", "--seed", "-3", "--timeout", "2")

    Assertion.eq(parsed.value("format"), SelfTestFormat.JUNIT, "invalid format")
    Assertion.eq(parsed.value("seed"), -3, "negative seed rejected")
    Assertion.eq(parsed.value("timeout"), 2.0, "invalid timeout")

    expect_error(InvalidFlagValueError, _parse, "test", "-f", "sarif", message="check-only format accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/constants.py (the real command tree).
JTT_JCCS_Constants: JarTest = JarTest()
JTT_JCCS_Constants.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_Constants.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_Constants))
