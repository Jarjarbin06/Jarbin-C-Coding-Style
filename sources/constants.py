from pathlib import Path

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.cli.converters import (
    non_empty_path,
    non_empty_str,
    non_negative_int,
    positive_float,
    positive_int_or_auto,
)
from sources.enums import HistoryMetric, OutputFormat, PromptShell, PromptSymbols, RepeatPolicy, SelfTestFormat, SeverityLevel, Shell, UpdateChannel


# ============================================================
# PROGRAM
# ============================================================

# Executable name, also the name of the root command.
PROGRAM_NAME: str = "jccs"

# One-line description of the program, used by help output.
PROGRAM_DESCRIPTION: str = "Check that C sources follow the Epitech C Coding Style (or your own rules)."

# Version of JCCS (keep in sync with pyproject.toml); used by `requires_jccs` and `min_jccs_version`.
PROGRAM_VERSION: str = "2.1.0"

# Author of JCCS, shown by `--version` (keep in sync with pyproject.toml).
PROGRAM_AUTHOR: str = "NathanAMARAGGI"

# Home page of the program (SARIF `informationUri`, plan 12).
PROGRAM_URL: str = "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style"

# Contact address of the program (pyproject.toml, authors).
PROGRAM_CONTACT: str = "nathan.amaraggi@epitech.eu"

# License of the program (SPDX identifier, pyproject.toml).
PROGRAM_LICENSE: str = "GPL-3.0-or-later"

# Full text of the license.
PROGRAM_LICENSE_URL: str = "https://www.gnu.org/licenses/gpl-3.0.html"

# Oldest supported Python version (pyproject.toml, requires-python).
MINIMUM_PYTHON: tuple[int, int] = (3, 12)

# Runtime dependencies and their pinned versions (pyproject.toml, dependencies), checked by `info --check-env`.
RUNTIME_DEPENDENCIES: dict[str, str] = {
    "jarbin-toolkit-error": "1.0.1.2",
    "jarbin-toolkit-config": "1.0.0.2",
    "jarbin-toolkit-time": "1.0.0.2",
    "jarbin-toolkit-log": "1.0.1.2",
    "jarbin-toolkit-console": "1.0.0.2",
}


# ============================================================
# REUSABLE FLAG VALUES
# ============================================================

# A filesystem path ("-" is accepted and means stdin/stdout where relevant).
VALUE_PATH: ValueSpec = ValueSpec("path", non_empty_path)

# A rule category name.
VALUE_CATEGORY: ValueSpec = ValueSpec("category", non_empty_str)

# A rule name inside a category.
VALUE_RULE: ValueSpec = ValueSpec("rule", non_empty_str)

# A rule argument name.
VALUE_RULE_ARGUMENT: ValueSpec = ValueSpec("arg", non_empty_str)

# A rule argument value (converted later by the rule's own argument type).
VALUE_RULE_ARGUMENT_VALUE: ValueSpec = ValueSpec("value", str)

# A duration in seconds, strictly positive.
VALUE_SECONDS: ValueSpec = ValueSpec("seconds", positive_float)


# ============================================================
# GLOBAL FLAGS (no subcommand)
# ============================================================

# Flags accepted before any subcommand; the ones marked `inherited` are also accepted after it.
GLOBAL_FLAGS: tuple[FlagSpec, ...] = (
    # Short usage line.
    FlagSpec(
        name="usage",
        short="-h",
        description="Print short usage line and exit.",
        inherited=True
    ),
    # Full help.
    FlagSpec(
        name="help",
        long="--help",
        description="Print full help documentation and exit.",
        inherited=True
    ),
    # Program version.
    FlagSpec(
        name="version",
        short="-v",
        long="--version",
        description="Print program name, version, author and exit."
    ),
    # Disable ANSI colors everywhere.
    FlagSpec(
        name="no_color",
        long="--no-color",
        description="Disable ANSI colors globally, inherited by every subcommand.",
        inherited=True,
    ),
    # Shell completion script.
    FlagSpec(
        name="completion",
        long="--completion",
        description="Print a shell completion script to stdout.",
        values=(ValueSpec("shell", Shell),),
    ),
    # Resolved directories.
    FlagSpec(
        name="paths",
        long="--paths",
        description="Print the resolved config, rule and log directories in use."
    ),
)

# Global flags that select an action, at most one per run.
GLOBAL_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("usage", "help", "version", "completion", "paths"),
)


# ============================================================
# `check` — scan the project against rules
# ============================================================

# Flags of the `check` subcommand.
CHECK_FLAGS: tuple[FlagSpec, ...] = (
    # Directory to analyze.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Root directory to analyze.",
        values=(VALUE_PATH,),
        default=Path("."),
    ),
    # Paths excluded from the scan.
    FlagSpec(
        name="exclude",
        short="-e",
        long="--exclude",
        description="Exclude one or more paths from scanning.",
        values=(VALUE_PATH,),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Rules selected for this run, as (category, rule) pairs.
    FlagSpec(
        name="only",
        short="-R",
        long="--only",
        description="Restrict this run to specific rule(s).",
        values=(VALUE_CATEGORY, VALUE_RULE),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Rule argument overrides, as (category, rule, arg, value) tuples.
    FlagSpec(
        name="override",
        short="-S",
        long="--override",
        description="Override a rule argument for this run only, not persisted.",
        values=(VALUE_CATEGORY, VALUE_RULE, VALUE_RULE_ARGUMENT, VALUE_RULE_ARGUMENT_VALUE),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Console level 1.
    FlagSpec(
        name="silent",
        short="-s",
        long="--silent",
        description="Minimal output (summaries only)."
    ),
    # Console level 2.
    FlagSpec(
        name="super_silent",
        long="--super-silent",
        description="Only the final result."
    ),
    # Console level 3.
    FlagSpec(
        name="extreme_silent",
        long="--extreme-silent",
        description="No output at all."
    ),
    # Debug output.
    FlagSpec(
        name="verbose",
        short="-V",
        long="--verbose",
        description="Debug-level execution output."
    ),
    # Full trace.
    FlagSpec(
        name="super_verbose",
        long="--super-verbose",
        description="Full execution trace with timings."
    ),
    # JSON log file.
    FlagSpec(
        name="json_log",
        short="-j",
        long="--json-log",
        description="Write the run log in JSON instead of JAR-LOG."
    ),
    # No log file.
    FlagSpec(
        name="no_log",
        long="--no-log",
        description="Disable log file creation.",
        conflicts=("json_log", "show_log"),
    ),
    # Print the log at the end.
    FlagSpec(
        name="show_log",
        long="--show-log",
        description="Print the generated log at termination."
    ),
    # Explicit configuration file or directory.
    FlagSpec(
        name="config",
        short="-c",
        long="--config",
        description="Use a specific .ini rule config file/dir instead of defaults.",
        values=(VALUE_PATH,),
    ),
    # Report format.
    FlagSpec(
        name="format",
        short="-f",
        long="--format",
        description="Report format written to stdout or to --output.",
        values=(ValueSpec("format", OutputFormat),),
        default=OutputFormat.TEXT,
    ),
    # Report destination.
    FlagSpec(
        name="output",
        short="-o",
        long="--output",
        description="Write the report to a file instead of stdout.",
        values=(VALUE_PATH,),
    ),
    # Extra report artifacts.
    FlagSpec(
        name="report",
        long="--report",
        description="Write an extra report file, [FORMAT:]PATH; without FORMAT, the extension decides (.txt, .json, .xml, .sarif, .html).",
        values=(VALUE_PATH,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # CI bundle.
    FlagSpec(
        name="ci",
        long="--ci",
        description="Bundle: no-color, non-interactive, deterministic exit codes."
    ),
    # Failure threshold.
    FlagSpec(
        name="fail_on",
        long="--fail-on",
        description="Fail only on findings at or above this severity.",
        values=(ValueSpec("level", SeverityLevel),),
        default=SeverityLevel.MINOR,
    ),
    # Lowest severity shown in the output and the reports.
    FlagSpec(
        name="min_severity",
        long="--min-severity",
        description="Hide diagnostics below this severity from the output and the reports (counted findings stay shown).",
        values=(ValueSpec("level", SeverityLevel),),
        default=SeverityLevel.MINOR,
        since="2.1.0",
    ),
    # Error budget.
    FlagSpec(
        name="max_errors",
        long="--max-errors",
        description="Allow up to N counted findings before failing (progressive adoption).",
        values=(ValueSpec("n", non_negative_int),),
        default=0,
    ),
    # Scan only files changed since a git ref.
    FlagSpec(
        name="changed_only",
        long="--changed-only",
        description="Report only on files changed since a git ref, or ':staged' for the index (fast PR checks).",
        values=(ValueSpec("git-ref", non_empty_str),),
        conflicts=("stdin_filelist",),
    ),
    # Baseline of known violations.
    FlagSpec(
        name="baseline",
        long="--baseline",
        description="Ignore known findings listed in a baseline file.",
        values=(VALUE_PATH,),
    ),
    # Totals only.
    FlagSpec(
        name="summary_only",
        long="--summary-only",
        description="Print just the pass/fail summary line."
    ),
    # Warnings are errors.
    FlagSpec(
        name="strict",
        long="--strict",
        description="Count heuristic review items toward failure."
    ),
    # Files to scan.
    FlagSpec(
        name="include",
        long="--include",
        description="Only scan files matching the given glob(s).",
        values=(ValueSpec("glob", non_empty_str),),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Worker count (None = auto).
    FlagSpec(
        name="parallel",
        short="-p",
        long="--parallel",
        description="Number of worker threads/processes for scanning large projects ('auto' by default).",
        values=(ValueSpec("n", positive_int_or_auto),),
    ),
    # Whole-run time budget.
    FlagSpec(
        name="timeout",
        long="--timeout",
        description="Abort the scan if it exceeds this time budget (CI pipeline safety).",
        values=(VALUE_SECONDS,),
    ),
    # Result cache directory (plan 09, section 6).
    FlagSpec(
        name="cache",
        long="--cache",
        description="Reuse the results of unchanged files from this cache directory, relative to the current directory (default: the [jccs] cache_dir key, .JCCS/cache; turns the cache on under --ci).",
        values=(ValueSpec("dir", non_empty_path),),
        conflicts=("no_cache",),
        since="2.1.0",
    ),
    # Run without the result cache.
    FlagSpec(
        name="no_cache",
        long="--no-cache",
        description="Analyse every file again, without reading or writing the result cache.",
        conflicts=("cache",),
        since="2.1.0",
    ),
    # Run not recorded in the history (plan 13, section 4.1).
    FlagSpec(
        name="no_history",
        long="--no-history",
        description="Do not record this run in the history of ~/.JCCS-global.",
        since="2.2.0",
    ),
    # File list from stdin.
    FlagSpec(
        name="stdin_filelist",
        long="--stdin-filelist",
        description="Read the list of files to scan from stdin (one per line).",
    ),
    # NUL-separated file list.
    FlagSpec(
        name="null",
        long="--null",
        description="With --stdin-filelist, paths are separated by NUL characters (git -z, find -print0).",
        requires=("stdin_filelist",),
    ),
    # Analyse a buffer read from stdin.
    FlagSpec(
        name="stdin",
        long="--stdin",
        description="Analyse the content read from stdin as the file named by --stdin-filename (unsaved editor buffer).",
        requires=("stdin_filename",),
        conflicts=("stdin_filelist", "changed_only"),
    ),
    # Name of the stdin buffer.
    FlagSpec(
        name="stdin_filename",
        long="--stdin-filename",
        description="Path the --stdin content belongs to (decides the file kind, the rules and the reported path).",
        values=(VALUE_PATH,),
        requires=("stdin",),
    ),
    # GitHub annotation cap.
    FlagSpec(
        name="max_annotations",
        long="--max-annotations",
        description="With the github format, emit at most N annotations (most severe first).",
        values=(ValueSpec("n", non_negative_int),),
    ),
    # Never fail on findings.
    FlagSpec(
        name="exit_zero",
        long="--exit-zero",
        description="Always exit 0, whatever the findings."
    ),
    # Apply safe fixes.
    FlagSpec(
        name="fix",
        long="--fix",
        description="Apply the safe fixes (whitespace and layout only) and rewrite the files."
    ),
    # Show fixes as a diff.
    FlagSpec(
        name="diff",
        long="--diff",
        description="With --fix, print a unified diff instead of writing changes.",
        requires=("fix",),
    ),
    # Fix without saving the originals.
    FlagSpec(
        name="no_backup",
        long="--no-backup",
        description="With --fix, do not save the original files in a fix journal (.JCCS/fix-journal/).",
        requires=("fix",),
        conflicts=("diff",),
    ),
    # Undo a fixing run.
    FlagSpec(
        name="rollback",
        long="--rollback",
        description="Restore the files of a fix journal (an ID, or 'latest'); files edited since the fix are kept.",
        values=(ValueSpec("id", non_empty_str),),
        conflicts=("fix", "diff"),
    ),
)

# `check` flags of which at most one may be called (console verbosity levels).
CHECK_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("silent", "super_silent", "extreme_silent", "verbose", "super_verbose"),
)

# The `check` subcommand.
CHECK_COMMAND: CommandSpec = CommandSpec(
    name="check",
    description="Scan the project against rules.",
    flags=CHECK_FLAGS,
    exclusive_groups=CHECK_EXCLUSIVE_GROUPS,
    operands=VALUE_PATH,
)


# ============================================================
# `rule` — manage and inspect rules
# ============================================================

# Flags of the `rule` subcommand.
RULE_FLAGS: tuple[FlagSpec, ...] = (
    # List rules.
    FlagSpec(
        name="list",
        short="-l",
        long="--list",
        description="Show all categories, rules and configurable arguments."
    ),
    # Create a custom rule.
    FlagSpec(
        name="create",
        short="-c",
        long="--create",
        description="Generate a new custom rule .ini with every available customization field present.",
        values=(VALUE_CATEGORY, ValueSpec("name", non_empty_str)),
    ),
    # Show one rule.
    FlagSpec(
        name="show",
        long="--show",
        description="Display one rule's full config and metadata.",
        values=(VALUE_CATEGORY, VALUE_RULE),
    ),
    # Persist an argument value.
    FlagSpec(
        name="set",
        short="-s",
        long="--set",
        description="Persist an argument value into the rule's .ini.",
        values=(VALUE_CATEGORY, VALUE_RULE, VALUE_RULE_ARGUMENT, VALUE_RULE_ARGUMENT_VALUE),
    ),
    # Enable a rule.
    FlagSpec(
        name="enable",
        long="--enable",
        description="Turn a rule on by default.",
        values=(VALUE_CATEGORY, VALUE_RULE),
    ),
    # Disable a rule.
    FlagSpec(
        name="disable",
        long="--disable",
        description="Turn a rule off by default.",
        values=(VALUE_CATEGORY, VALUE_RULE),
    ),
    # Delete a custom rule.
    FlagSpec(
        name="delete",
        long="--delete",
        description="Remove a custom rule definition.",
        values=(VALUE_CATEGORY, VALUE_RULE),
    ),
    # Validate a rule file.
    FlagSpec(
        name="validate",
        long="--validate",
        description="Check a .ini rule file for schema/syntax errors.",
        values=(VALUE_PATH,),
    ),
    # Restrict listing to a category.
    FlagSpec(
        name="category",
        long="--category",
        description="Scope --list/--show to one category.",
        values=(ValueSpec("name", non_empty_str),),
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Emit rule listing/details as JSON."
    ),
    # Reset a rule.
    FlagSpec(
        name="reset",
        long="--reset",
        description="Restore a rule's .ini to its default template values.",
        values=(VALUE_CATEGORY, VALUE_RULE),
    ),
    # Clone a rule.
    FlagSpec(
        name="duplicate",
        long="--duplicate",
        description="Clone an existing rule under a new name as a starting point.",
        values=(VALUE_CATEGORY, VALUE_RULE, ValueSpec("new-name", non_empty_str)),
    ),
    # Export a rule.
    FlagSpec(
        name="export",
        long="--export",
        description="Write a rule's current config out to a given path.",
        values=(VALUE_CATEGORY, VALUE_RULE, VALUE_PATH),
    ),
    # Import a rule.
    FlagSpec(
        name="import_rule",
        long="--import",
        description="Add a rule from an external .ini file.",
        values=(VALUE_PATH,),
    ),
    # Search rules.
    FlagSpec(
        name="search",
        long="--search",
        description="Find rules by keyword in their name or description.",
        values=(ValueSpec("keyword", non_empty_str),),
    ),
)

# `rule` flags that select an action, at most one per run.
RULE_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    (
        "list", "create", "show", "set", "enable", "disable", "delete",
        "validate", "reset", "duplicate", "export", "import_rule", "search",
    ),
)

# The `rule` subcommand.
RULE_COMMAND: CommandSpec = CommandSpec(
    name="rule",
    description="Manage and inspect rules.",
    flags=RULE_FLAGS,
    exclusive_groups=RULE_EXCLUSIVE_GROUPS,
)


# ============================================================
# `info` — program and environment info
# ============================================================

# Flags of the `info` subcommand.
INFO_FLAGS: tuple[FlagSpec, ...] = (
    # Version only.
    FlagSpec(
        name="version",
        long="--version",
        description="Print program version."
    ),
    # Everything as JSON.
    FlagSpec(
        name="json",
        long="--json",
        description="Emit version, author, contact, build, rule counts as JSON."
    ),
    # Author only.
    FlagSpec(
        name="author",
        long="--author",
        description="Print author name only."
    ),
    # Contact only.
    FlagSpec(
        name="contact",
        long="--contact",
        description="Print contact email only."
    ),
    # Build information.
    FlagSpec(
        name="build",
        long="--build",
        description="Print build date, commit hash, compiler/runtime info."
    ),
    # Rule counts.
    FlagSpec(
        name="rules_count",
        long="--rules-count", description="Print number of available categories/rules."),
    # Plain output.
    FlagSpec(
        name="plain",
        long="--plain",
        description="Force uncolored single-line output for log scraping."
    ),
    # JSON report schema.
    FlagSpec(
        name="schema",
        long="--schema",
        description="Print the JSON schema used by `check --format json`."
    ),
    # Resolved config paths.
    FlagSpec(
        name="config_path",
        long="--config-path",
        description="Print the resolved config/rule path(s) in effect."
    ),
    # Environment preflight.
    FlagSpec(
        name="check_env",
        long="--check-env",
        description="Verify runtime dependencies and environment setup."
    ),
    # License.
    FlagSpec(
        name="license",
        long="--license",
        description="Print license information."
    ),
)

# `info` flags that select what to print, at most one per run; and output styles that cannot be combined.
INFO_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("version", "author", "contact", "build", "rules_count", "schema", "config_path", "check_env", "license"),
    ("json", "plain"),
)

# The `info` subcommand.
INFO_COMMAND: CommandSpec = CommandSpec(
    name="info",
    description="Program and environment info (CI-friendly).",
    flags=INFO_FLAGS,
    exclusive_groups=INFO_EXCLUSIVE_GROUPS,
)


# ============================================================
# `update` — update JCCS itself
# ============================================================

# Flags of the `update` subcommand.
UPDATE_FLAGS: tuple[FlagSpec, ...] = (
    # Check only.
    FlagSpec(
        name="check",
        long="--check",
        description="Check for an available update without installing."
    ),
    # Release channel.
    FlagSpec(
        name="channel",
        long="--channel",
        description="Choose the update channel.",
        values=(ValueSpec("channel", UpdateChannel),),
        default=UpdateChannel.STABLE,
    ),
    # Non-interactive.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Skip the confirmation prompt."
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Report update availability/result as JSON."
    ),
    # Pin a version.
    FlagSpec(
        name="pin",
        long="--pin",
        description="Lock the installation to a specific version.",
        values=(ValueSpec("version", non_empty_str),),
    ),
    # Roll back.
    FlagSpec(
        name="rollback",
        long="--rollback",
        description="Revert to the previously installed version.",
        conflicts=("pin", "channel"),
    ),
    # Release notes.
    FlagSpec(
        name="notes",
        long="--notes",
        description="Print the changelog for the latest (or --pin'd) version."
    ),
)

# `update` flags that select an action, at most one per run.
UPDATE_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("check", "rollback", "notes"),
)

# The `update` subcommand.
UPDATE_COMMAND: CommandSpec = CommandSpec(
    name="update",
    description="Update JCCS itself.",
    flags=UPDATE_FLAGS,
    exclusive_groups=UPDATE_EXCLUSIVE_GROUPS,
)


# ============================================================
# `test` — run JCCS's own internal test suite
# ============================================================

# Flags of the `test` subcommand.
TEST_FLAGS: tuple[FlagSpec, ...] = (
    # Test name filter.
    FlagSpec(
        name="filter",
        long="--filter",
        description="Run only tests matching a name pattern.",
        values=(ValueSpec("pattern", non_empty_str),),
    ),
    # Report format.
    FlagSpec(
        name="format",
        short="-f",
        long="--format",
        description="Choose test report format for CI dashboards.",
        values=(ValueSpec("format", SelfTestFormat),),
        default=SelfTestFormat.TEXT,
    ),
    # Report destination.
    FlagSpec(
        name="output",
        short="-o",
        long="--output",
        description="Write the test report to a file.",
        values=(VALUE_PATH,),
    ),
    # List suites only.
    FlagSpec(
        name="list",
        long="--list",
        description="List available internal test suites without running them.",
        conflicts=("seed", "timeout"),
    ),
    # Ordering seed.
    FlagSpec(
        name="seed",
        long="--seed",
        description="Seed for reproducible randomized test ordering.",
        values=(ValueSpec("n", int),),
    ),
    # Per-test time budget.
    FlagSpec(
        name="timeout",
        long="--timeout",
        description="Fail a test if it exceeds this duration.",
        values=(VALUE_SECONDS,),
    ),
)

# The `test` subcommand.
TEST_COMMAND: CommandSpec = CommandSpec(
    name="test",
    description="Run JCCS's own internal test suite.",
    flags=TEST_FLAGS,
)


# ============================================================
# `history` — recorded check runs
# ============================================================

# Flags of the `history` subcommand (plan 13, section 9).
HISTORY_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Project whose history is shown.",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Number of rows.
    FlagSpec(
        name="limit",
        long="--limit",
        description="Number of runs (or projects) shown, 0 for all (default 20; with --graph, the terminal width).",
        values=(ValueSpec("n", non_negative_int),),
        since="2.2.0",
    ),
    # Oldest run shown.
    FlagSpec(
        name="since",
        long="--since",
        description="Show the runs started since a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).",
        values=(ValueSpec("when", non_empty_str),),
        since="2.2.0",
    ),
    # Partial runs too.
    FlagSpec(
        name="all_scopes",
        long="--all-scopes",
        description="Include partial runs (paths, --changed-only, --only, --include) besides full runs.",
        since="2.2.0",
    ),
    # Chart instead of the table.
    FlagSpec(
        name="graph",
        long="--graph",
        description="Draw a terminal chart of the runs instead of the table.",
        conflicts=("json",),
        since="2.2.0",
    ),
    # Value drawn by the chart.
    FlagSpec(
        name="metric",
        long="--metric",
        description="Value drawn by --graph.",
        values=(ValueSpec("metric", HistoryMetric),),
        default=HistoryMetric.COUNTED,
        requires=("graph",),
        since="2.2.0",
    ),
    # Registry of the projects.
    FlagSpec(
        name="projects",
        long="--projects",
        description="List every recorded project with its last result.",
        conflicts=("graph", "since", "all_scopes"),
        since="2.2.0",
    ),
    # Remove recorded runs.
    FlagSpec(
        name="forget",
        long="--forget",
        description="Remove the history of the project (asks for confirmation).",
        conflicts=("graph", "projects", "limit", "since", "all_scopes"),
        since="2.2.0",
    ),
    # Every project.
    FlagSpec(
        name="all",
        long="--all",
        description="With --forget, remove the history of every project.",
        requires=("forget",),
        since="2.2.0",
    ),
    # No confirmation.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Do not ask for confirmation before --forget.",
        requires=("forget",),
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the runs, the projects or the forgotten projects as JSON.",
        since="2.2.0",
    ),
)

# The `history` subcommand.
HISTORY_COMMAND: CommandSpec = CommandSpec(
    name="history",
    description="Show the recorded check runs of the project.",
    flags=HISTORY_FLAGS,
)


# ============================================================
# `prompt` — shell prompt segment
# ============================================================

# Flags of the `prompt` subcommand (plan 14, section 5.11).
PROMPT_FLAGS: tuple[FlagSpec, ...] = (
    # Snippet of a shell.
    FlagSpec(
        name="shell",
        long="--shell",
        description="Print the prompt snippet of a shell, to source from its startup file.",
        values=(ValueSpec("shell", PromptShell),),
        since="2.2.0",
    ),
    # Segment of the current directory.
    FlagSpec(
        name="status",
        long="--status",
        description="Print the prompt segment of the project of the current directory.",
        since="2.2.0",
    ),
    # Symbol set.
    FlagSpec(
        name="symbols",
        long="--symbols",
        description="Symbols of the segment: ascii, unicode or nerd (Nerd Font icons).",
        values=(ValueSpec("symbols", PromptSymbols),),
        default=PromptSymbols.UNICODE,
        since="2.2.0",
    ),
)

# `prompt` flags that select an action, at most one per run.
PROMPT_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("shell", "status"),
)

# The `prompt` subcommand.
PROMPT_COMMAND: CommandSpec = CommandSpec(
    name="prompt",
    description="Show the last check result in the shell prompt.",
    flags=PROMPT_FLAGS,
    exclusive_groups=PROMPT_EXCLUSIVE_GROUPS,
)


# ============================================================
# COMMAND TREE
# ============================================================

# Root of the command tree: the program, its global flags and every subcommand. Give it to `ArgumentParser`.
ROOT_COMMAND: CommandSpec = CommandSpec(
    name=PROGRAM_NAME,
    description=PROGRAM_DESCRIPTION,
    flags=GLOBAL_FLAGS,
    subcommands=(CHECK_COMMAND, RULE_COMMAND, INFO_COMMAND, UPDATE_COMMAND, TEST_COMMAND, HISTORY_COMMAND, PROMPT_COMMAND),
    exclusive_groups=GLOBAL_EXCLUSIVE_GROUPS,
)
