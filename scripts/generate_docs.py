"""
    Generate the reference pages of the user documentation from the code (docs/STYLE.md, "Generated pages"):

        docs/reference/flags.md          every flag of every command, one table per command
        docs/reference/cli/<command>.md  one page per command, one section per flag
        docs/reference/rules/README.md   the rulesets of every language
        docs/reference/rules/<set>/*.md  per ruleset: the rule table and one page per rule category
        docs/reference/api/README.md     the modules of jccs_api, the public API of addons
        docs/reference/api/<module>.md   one page per jccs_api module, one section per public name

    Usage (from a checkout):

        python scripts/generate_docs.py            write the pages
        python scripts/generate_docs.py --check    exit 1 when a page is missing or out of date

    Every example command is parsed with the real command-line parser before a page is written.
"""
import argparse
import dataclasses
import importlib
import inspect
import re
import shlex
import sys
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import Any


REPOSITORY: Path = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))

from sources.cli.arguments import CommandSpec, FlagSpec  # noqa: E402
from sources.cli.help import render_usage  # noqa: E402
from sources.cli.parser import ArgumentParser  # noqa: E402
from sources.constants import FIRST_VERSION, GENERATED_MARKER, PROGRAM_NAME, ROOT_COMMAND, UNAVAILABLE_FLAGS
from sources.docs.markdown import Page, code, fenced, page, table, wrap  # noqa: E402
from sources.docs.rules import category_page_content, rules_index, ruleset_index, set_categories  # noqa: E402
from sources.enums import ExitCode, RepeatPolicy  # noqa: E402
from sources.errors.internal import GenerationError  # noqa: E402
from sources.explain.links import heading_anchor as anchor  # noqa: E402
from sources.rules.catalog import RuleCatalog  # noqa: E402
from sources.rules.definition import RuleDefinition  # noqa: E402


# ============================================================
# PAGE LAYOUT
# ============================================================

# Default documentation directory.
DOCS_DIRECTORY: Path = REPOSITORY / "docs"


# Directories, relative to the documentation directory, that hold generated pages only.
GENERATED_DIRECTORIES: tuple[str, ...] = ("reference/cli", "reference/rules", "reference/api")


# ============================================================
# COMMAND PAGES
# ============================================================

# Page name of the root command (its own flags are the global flags).
GLOBAL_PAGE: str = "global"

# Default shown for flags whose default value is None but means something (command, flag name).
DEFAULT_TEXTS: dict[tuple[str, str], str] = {
    ("check", "output"): "stdout",
    ("check", "parallel"): "auto",
    ("watch", "parallel"): "auto",
    ("init", "gitignore"): "on",
    ("check", "max_annotations"): "all",
    ("check", "config"): "auto",
    ("test", "output"): "stdout",
}

# Rule used by the examples that name a rule: code, qualified ID, argument and a value for it.
SAMPLE_RULE: tuple[str, str, str, str] = ("C-F4", "jccs:epitech/functions/number_of_lines", "max_lines", "25")

# Sample value of each flag value name, for the examples built automatically.
SAMPLE_VALUES: dict[str, str] = {
    "path": "src",
    "n": "10",
    "seconds": "30",
    "size": "1G",
    "git-ref": "origin/main",
    "glob": "'src/*.c'",
    "category": "functions",
    "rule": SAMPLE_RULE[0],
    "selector": SAMPLE_RULE[0],
    "[language=]set": "linux",
    "arg": SAMPLE_RULE[2],
    "value": SAMPLE_RULE[3],
    "name": "my_rule",
    "new-name": "long_functions",
    "keyword": "indent",
    "id": "latest",
    "version": "3.7.0",
    "pattern": "selftest",
    "when": "7d",
    "project": "my-project",
    "code": "C-F4",
    "preset": "epitech",
}

# Preferred sample of a flag that takes one of a fixed set of values (else the first non-default choice).
PREFERRED_CHOICE: str = "json"

# Guide of a command, listed first in the See also of its reference page: (label, link, why).
COMMAND_GUIDES: dict[str, tuple[str, str, str]] = {
    "explain": ("Understand a rule", "../../guides/explaining.md", "how to read an explanation and use check --explain"),
    "stats": ("Statistics", "../../guides/statistics.md", "how to read the statistics and the --graph bars"),
    "score": ("Score", "../../guides/score.md", "how the score is computed, the badge and the CI gate"),
    "doctor": ("Doctor", "../../guides/doctor.md", "what each check means and what --fix repairs"),
    "init": ("Set up a project", "../../guides/init.md", "the wizard, presets, hooks and what init writes"),
    "watch": ("Watch a project", "../../guides/watch.md", "the screen, the hook, notifications and JSON lines"),
    "history": ("History", "../../guides/history.md", "how to follow the findings and the score over time"),
    "ui": ("Use the terminal UI", "../../guides/ui.md", "the tabs, the keys, the console, jobs and live mode"),
    "addons": ("Use addons", "../../guides/addons.md", "install, enable, configure and turn off addons"),
    "format": ("Formatting", "../../guides/formatting.md", "when to format, the CI check, the hook and the undo"),
}

# Examples that cannot be built from the flag alone (command, flag name): full command lines.
EXAMPLE_OVERRIDES: dict[tuple[str, str], str] = {
    ("rule", "language"): "jccs rule --create build no_todo --language make",
    ("prompt", "symbols"): "jccs prompt --shell bash --symbols ascii",
    ("jccs", "clean"): "jccs check --clean",
    ("explain", "examples"): "jccs explain C-F4 --examples",
    ("stats", "by"): "jccs stats --by rule --by file",
    ("score", "badge"): "jccs score --badge docs/coding-style.svg",
    ("doctor", "only"): "jccs doctor --only shell --only project",
    ("doctor", "yes"): "jccs doctor --fix -y",
    ("check", "parallel"): "jccs check --parallel 4",
    ("check", "baseline_write"): "jccs check --baseline-write .JCCS/baseline.json",
    ("check", "changed_lines"): "jccs check --changed-lines origin/main",
    ("watch", "cache"): "jccs watch --cache .JCCS/cache",
    ("watch", "parallel"): "jccs watch -p 1",
    ("watch", "only"): "jccs watch -R C-F4 C-F5",
    ("watch", "format"): "jccs watch -f json",
    ("watch", "report"): "jccs watch --report html:report.html",
    ("watch", "group_by"): "jccs watch --group-by file",
    ("watch", "top"): "jccs watch --top 5",
    ("watch", "interval"): "jccs watch --interval 1",
    ("watch", "debounce"): "jccs watch --debounce 0.5",
    ("watch", "notify_on"): "jccs watch --notify --notify-on new",
    ("watch", "on_change"): "jccs watch --on-change 'make -s'",
    ("init", "hooks"): "jccs init --hooks git",
    ("init", "force"): "jccs init --preset epitech --force",
    ("init", "yes"): "jccs init -y --hooks pre-commit",
    ("init", "dry_run"): "jccs init --hooks git --install-completion --dry-run",
    ("score", "fail_under"): "jccs score --fail-under 80",
    ("stats", "fail_on"): "jccs stats --fail-on major",
    ("stats", "top"): "jccs stats --top 5",
    ("stats", "graph"): "jccs stats --graph --by rule",
    ("explain", "no_examples"): "jccs explain C-F4 --no-examples",
    ("explain", "json"): "jccs explain C-F4 --json",
    ("explain", "config"): "jccs explain C-F4 --config .JCCS/jccs.ini",
    ("explain", "root"): "jccs explain C-F4 --root ../other-project",
    ("jccs", "clean_backups"): "jccs --clean-backups all",
    ("history", "metric"): "jccs history --graph --metric score",
    ("history", "all"): "jccs history --forget --all",
    ("history", "yes"): "jccs history --forget -y",
    ("check", "exclude"): "jccs check --exclude tests build",
    ("check", "config"): "jccs check --config .JCCS/jccs.ini",
    ("check", "output"): "jccs check --format json --output jccs.json",
    ("check", "report"): "jccs check --report json:jccs.json --report sarif:jccs.sarif",
    ("check", "fail_on"): "jccs check --fail-on major",
    ("check", "baseline"): "jccs check --baseline .JCCS/baseline.json",
    ("check", "cache"): "jccs check --cache .JCCS/cache",
    ("check", "stdin_filelist"): "git ls-files '*.c' '*.h' | jccs check --stdin-filelist",
    ("check", "null"): "git ls-files -z '*.c' '*.h' | jccs check --stdin-filelist --null",
    ("check", "stdin"): "jccs check --stdin --stdin-filename src/main.c < src/main.c",
    ("check", "stdin_filename"): "jccs check --stdin --stdin-filename src/main.c < src/main.c",
    ("check", "max_annotations"): "jccs check --format github --max-annotations 50",
    ("format", "root"): "jccs format --root ../other-project",
    ("format", "exclude"): "jccs format --exclude tests build",
    ("format", "config"): "jccs format --config .JCCS/jccs.ini",
    ("format", "cache"): "jccs format --cache .JCCS/cache",
    ("format", "stdin"): "jccs format --stdin --stdin-filename src/main.c < src/main.c",
    ("format", "stdin_filename"): "jccs format --stdin --stdin-filename src/main.c < src/main.c",
    ("format", "select"): "jccs format --select C-L3 C-G7",
    ("format", "ignore"): "jccs format --ignore C-L6",
    ("rule", "create"): "jccs rule --create functions my_rule",
    ("rule", "delete"): "jccs rule --delete project:functions/my_rule",
    ("rule", "validate"): "jccs rule --validate my_rule.ini",
    ("rule", "category"): "jccs rule --list --category functions",
    ("rule", "json"): "jccs rule --list --json",
    ("rule", "export"): "jccs rule --export C-F4 number_of_lines.ini",
    ("rule", "import_rule"): "jccs rule --import my_rule.ini",
    ("update", "json"): "jccs update --check --json",
    ("update", "yes"): "jccs update --yes",
    ("test", "format"): "jccs test --format junit --output jccs-tests.xml",
    ("test", "output"): "jccs test --format junit --output jccs-tests.xml",
    ("test", "seed"): "jccs test --seed 42",
    ("test", "timeout"): "jccs test --timeout 10",
    ("ui", "screen"): "jccs ui --screen findings",
    ("addons", "show"): "jccs addons --show python",
    ("addons", "filter"): "jccs addons --test --filter addons/python/selftest",
    ("addons", "output"): "jccs addons --test --format junit --output addon-tests.xml",
    ("ui", "theme"): "jccs ui --theme jccs-light",
    ("ui", "config"): "jccs ui --config .JCCS/jccs.ini",
    ("jccs", "no_color"): "jccs --no-color check",
    ("jccs", "no_addons"): "jccs --no-addons check",
    ("check", "root"): "jccs check --root ../other-project",
    ("watch", "root"): "jccs watch --root ../other-project",
    ("watch", "exclude"): "jccs watch --exclude tests build",
    ("watch", "config"): "jccs watch --config .JCCS/jccs.ini",
    ("doctor", "root"): "jccs doctor --root ../other-project",
    ("history", "root"): "jccs history --root ../other-project",
    ("init", "root"): "jccs init --root ../other-project",
    ("score", "root"): "jccs score --root ../other-project",
    ("stats", "root"): "jccs stats --root ../other-project",
    ("explain", "ruleset"): "jccs explain CLINUX-L1 --ruleset linux",
    ("update", "channel"): "jccs update --check --channel beta",
}

# Behaviour checked by the command handlers rather than declared in the specification (command, flag name).
FLAG_NOTES: dict[tuple[str, str], str] = {
    ("check", "ci"): "In GitHub Actions, it also selects `--format github` when `--format` is not given, and writes "
                     "the job summary and the step outputs.",
    ("check", "strict"): "Cannot be combined with a `--fail-on` level other than `info`.",
    ("check", "min_severity"): "Diagnostics that count toward failure are hidden too when they are below it; internal "
                               "`jccs/` diagnostics are never hidden. The summary line gives the number of hidden "
                               "diagnostics and how many of them count (`Hidden: 26 below major (19 counted)`); the "
                               "verdict and the exit code do not change.",
    ("check", "diff"): "Only with the `text` format; use `--report` for a machine-readable report next to the diff.",
    ("check", "extreme_silent"): "With a format other than `text`, the report needs `--output`.",
}

# Meaning of each exit code.
EXIT_MEANINGS: dict[ExitCode, str] = {
    ExitCode.OK: "Success",
    ExitCode.INTERNAL: "Internal error in JCCS",
    ExitCode.USAGE: "Bad command line",
    ExitCode.CONFIG: "Invalid configuration or rule file",
    ExitCode.ENVIRONMENT: "Environment problem (git, network, files)",
    ExitCode.TIMEOUT: "Time budget exceeded",
    ExitCode.UPDATE_AVAILABLE: "An update is available (`--check`)",
    ExitCode.FINDINGS: "Findings at or above the threshold",
    ExitCode.INTERRUPTED: "Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>)",
}

# Meaning of exit codes that differ for one command (command, code).
EXIT_MEANING_OVERRIDES: dict[tuple[str, ExitCode], str] = {
    ("check", ExitCode.OK): "No failing finding",
    ("check", ExitCode.INTERNAL): "A check or JCCS crashed",
    ("test", ExitCode.OK): "Every test passed or was skipped",
    ("test", ExitCode.FINDINGS): "At least one test failed",
    ("update", ExitCode.OK): "Up to date, or the update succeeded",
    ("score", ExitCode.FINDINGS): "The score is below --fail-under",
    ("doctor", ExitCode.OK): "No check is an error (warnings allowed)",
    ("doctor", ExitCode.ENVIRONMENT): "At least one check is an error (after the repairs with --fix)",
    ("watch", ExitCode.OK): "Stopped by the user: q + Enter, Ctrl-C or SIGTERM (the result of each run is in the screen, the JSON lines and JCCS_EXIT)",
    ("watch", ExitCode.INTERNAL): "Internal error outside a run (an error during a run is shown, watch keeps polling)",
    ("watch", ExitCode.CONFIG): "The project configuration is invalid at start",
    ("watch", ExitCode.ENVIRONMENT): "The root is missing at start",
    ("ui", ExitCode.OK): "You quit the UI",
    ("ui", ExitCode.INTERNAL): "The UI crashed: the traceback is in the crash log named on standard error",
    ("ui", ExitCode.USAGE): "No terminal, TERM unset or dumb, bad PATH, --screen without a project, or an unknown theme",
    ("ui", ExitCode.ENVIRONMENT): "Textual is missing or cannot be imported, or the --config path has no file",
    ("init", ExitCode.OK): "Set up (also when nothing had to change), or the dry run printed",
    ("init", ExitCode.USAGE): "Invalid flags, --preset on an edited configuration without --force, or three invalid wizard answers",
    ("init", ExitCode.CONFIG): "The preset is invalid",
    ("init", ExitCode.ENVIRONMENT): "No git work tree for --hooks git, a foreign hook or completion file without --force, an unreadable .pre-commit-config.yaml, no supported shell, or a write error",
    ("addons", ExitCode.OK): "Listed or shown, or every checked addon loads, or every addon test passed",
    ("addons", ExitCode.FINDINGS): "--test: at least one addon test failed",
    ("addons", ExitCode.USAGE): "An addon that is not installed, an addon name without --check or --test, two actions, a --filter that matches no test, or --show/--check/--test with addons disabled",
    ("addons", ExitCode.CONFIG): "--check found a broken addon, --show an invalid manifest, or the project configuration is invalid",
    ("format", ExitCode.OK): "Formatted, or nothing to change",
    ("format", ExitCode.FINDINGS): "--check or --diff: a file would change",
    ("format", ExitCode.INTERNAL): "JCCS crashed, or the format did not settle after 10 passes (a bug of JCCS)",
    ("format", ExitCode.USAGE): "Bad command line, or --select names a rule without a layout fix",
    ("format", ExitCode.ENVIRONMENT): "Environment problem, or a file could not be written",
}

# Exit codes each command can return, in table order.
EXIT_CODES: dict[str, tuple[ExitCode, ...]] = {
    GLOBAL_PAGE: (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "check": (ExitCode.OK, ExitCode.FINDINGS, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT,
              ExitCode.INTERRUPTED),
    "rule": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT,
             ExitCode.INTERRUPTED),
    "info": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT),
    "update": (ExitCode.OK, ExitCode.UPDATE_AVAILABLE, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT,
               ExitCode.INTERRUPTED),
    "test": (ExitCode.OK, ExitCode.FINDINGS, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT,
             ExitCode.INTERRUPTED),
    "prompt": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE),
    "ui": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT),
    "history": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "explain": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.INTERRUPTED),
    "stats": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "score": (ExitCode.OK, ExitCode.FINDINGS, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "doctor": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "init": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT, ExitCode.INTERRUPTED),
    "watch": (ExitCode.OK, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT),
    "addons": (ExitCode.OK, ExitCode.FINDINGS, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG),
    "format": (ExitCode.OK, ExitCode.FINDINGS, ExitCode.INTERNAL, ExitCode.USAGE, ExitCode.CONFIG, ExitCode.ENVIRONMENT,
               ExitCode.INTERRUPTED),
}


# ============================================================
# COMMANDS
# ============================================================

def page_name(command: CommandSpec) -> str:
    """
        File name (without extension) of the page of a command.

        Parameters
        ----------
        command : CommandSpec
            A command of the tree.

        Returns
        ----------
        str
            The name.
    """
    return GLOBAL_PAGE if command is ROOT_COMMAND else command.name


def chain_of(command: CommandSpec) -> tuple[CommandSpec, ...]:
    """
        Commands from the root to a command.

        Parameters
        ----------
        command : CommandSpec
            A command of the tree.

        Returns
        ----------
        tuple[CommandSpec, ...]
            The chain.
    """
    return (ROOT_COMMAND,) if command is ROOT_COMMAND else (ROOT_COMMAND, command)


def flag_heading(flag: FlagSpec) -> str:
    """
        Section heading of a flag: its long form, else its short form.

        Parameters
        ----------
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The heading text.
    """
    return code(flag.long or flag.short or flag.name)


def flag_token(flag: FlagSpec) -> str:
    """
        Token used to call a flag in examples and prose.

        Parameters
        ----------
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The long form, else the short form.
    """
    return flag.long or flag.short or flag.name


def spec_flag(command: CommandSpec, name: str) -> FlagSpec:
    """
        Flag of a command, by name.

        Parameters
        ----------
        command : CommandSpec
            The command.
        name : str
            Flag name.

        Returns
        ----------
        FlagSpec
            The flag.

        Raises
        ----------
        GenerationError
            The command has no such flag.
    """
    flag: FlagSpec | None = command.get_flag(name)
    if flag is None:
        raise GenerationError(f"'{command.name}' has no flag named '{name}'.")
    return flag


def flag_link(command: CommandSpec, name: str, from_page: str) -> str:
    """
        Link to the section of a flag of the same command.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        name : str
            Flag name.
        from_page : str
            Page the link is written in ("" for the command page itself).

        Returns
        ----------
        str
            The Markdown link.
    """
    flag: FlagSpec = spec_flag(command, name)
    return f"[{code(flag_token(flag))}]({from_page}#{anchor(flag_heading(flag))})"


def default_text(command: CommandSpec, flag: FlagSpec) -> str:
    """
        Default column of a flag.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The cell.
    """
    special: str | None = DEFAULT_TEXTS.get((command.name, flag.name))
    if special is not None:
        return special
    if flag.is_switch:
        return "off"
    value: Any = flag.default_value
    if value is None:
        return "-"
    if value == ():
        return "none"
    if isinstance(value, Enum):
        value = value.value
    return code(str(value))


def related(command: CommandSpec, flag: FlagSpec) -> tuple[list[str], list[str], list[tuple[str, ...]]]:
    """
        Relations of a flag: flags it requires, flags it conflicts with (declared on either side), and the
        exclusive groups it belongs to.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        tuple[list[str], list[str], list[tuple[str, ...]]]
            Required names, conflicting names, groups.
    """
    conflicts: list[str] = list(flag.conflicts)
    for other in command.flags:
        if flag.name in other.conflicts and other.name not in conflicts:
            conflicts.append(other.name)
    groups: list[tuple[str, ...]] = [group for group in command.exclusive_groups if flag.name in group]
    return list(flag.requires), conflicts, groups


def flag_paragraph(command: CommandSpec, flag: FlagSpec) -> str:
    """
        Effect paragraph of a flag, built from its specification.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The paragraph.
    """
    sentences: list[str] = [flag.description.rstrip(".") + "."]
    for value in flag.values:
        if value.choices:
            sentences.append(f"{code('<' + value.metavar + '>')} is one of "
                             + ", ".join(code(choice) for choice in value.choices) + ".")
    if flag.variadic:
        group: str = " ".join(code(value.display()) for value in flag.values)
        sentences.append(f"Takes one or more {group} groups after the flag." if len(flag.values) > 1 else
                         f"Takes one or more {group} values after the flag.")
    if flag.repeat is RepeatPolicy.ACCUMULATE:
        sentences.append("Can be given several times; the values add up.")
    elif flag.repeat is RepeatPolicy.LAST_WINS:
        sentences.append("Can be given several times; the last one wins.")
    if flag.inherited:
        sentences.append(f"Also accepted after a subcommand: {code(f'{PROGRAM_NAME} check {flag_token(flag)}')}.")
    requires, conflicts, groups = related(command, flag)
    if requires:
        sentences.append("Requires " + ", ".join(flag_link(command, name, "") for name in requires) + ".")
    if conflicts:
        sentences.append("Cannot be combined with " + ", ".join(flag_link(command, name, "") for name in conflicts) + ".")
    for group in groups:
        others: list[str] = [flag_link(command, name, "") for name in group if name != flag.name]
        sentences.append("Cannot be combined with " + ", ".join(others) + " (one of them per run).")
    note: str | None = FLAG_NOTES.get((command.name, flag.name))
    if note is not None:
        sentences.append(note)
    return " ".join(sentences)


def example_line(command: CommandSpec, flag: FlagSpec) -> str:
    """
        Copy-ready example of a flag: an override when one exists, else the command, the flags it requires and
        the flag with sample values.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The command line.

        Raises
        ----------
        GenerationError
            A value has no sample.
    """
    override: str | None = EXAMPLE_OVERRIDES.get((command.name, flag.name))
    if override is not None:
        return override
    words: list[str] = [PROGRAM_NAME] + ([] if command is ROOT_COMMAND else [command.name])
    for name in flag.requires:
        required: FlagSpec = spec_flag(command, name)
        words.extend([flag_token(required), *sample_values(command, required)])
    words.extend([flag_token(flag), *sample_values(command, flag)])
    return " ".join(words)


def sample_values(command: CommandSpec, flag: FlagSpec) -> list[str]:
    """
        Sample values of a flag.

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        list[str]
            One sample per value.

        Raises
        ----------
        GenerationError
            A value has no sample.
    """
    samples: list[str] = []
    for value in flag.values:
        choices: tuple[str, ...] | None = value.choices
        if choices:
            default: Any = flag.default_value.value if isinstance(flag.default_value, Enum) else flag.default_value
            others: list[str] = [choice for choice in choices if choice != default]
            samples.append(PREFERRED_CHOICE if PREFERRED_CHOICE in others else others[0])
        elif value.metavar in SAMPLE_VALUES:
            samples.append(SAMPLE_VALUES[value.metavar])
        else:
            raise GenerationError(f"No sample value for <{value.metavar}> ({command.name} {flag_token(flag)}): "
                                  "add it to SAMPLE_VALUES or EXAMPLE_OVERRIDES.")
    return samples


def validate_example(line: str) -> None:
    """
        Parse the jccs part of an example with the real parser.

        Parameters
        ----------
        line : str
            Example command line (may hold a pipe before jccs and a redirection after it).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        GenerationError
            The example does not call jccs or does not parse.
    """
    words: list[str] = shlex.split(line.split("|")[-1])
    if PROGRAM_NAME not in words:
        raise GenerationError(f"Example does not call {PROGRAM_NAME}: {line}")
    arguments: list[str] = words[words.index(PROGRAM_NAME) + 1:]
    if "<" in arguments:
        arguments = arguments[:arguments.index("<")]
    try:
        ArgumentParser(ROOT_COMMAND).parse(arguments)
    except Exception as error:
        raise GenerationError(f"Example does not parse ({error}): {line}") from None


def flag_section(command: CommandSpec, flag: FlagSpec) -> tuple[str, list[str]]:
    """
        Section of one flag (docs/STYLE.md, "Reference content").

        Parameters
        ----------
        command : CommandSpec
            Command that owns the flag.
        flag : FlagSpec
            The flag.

        Returns
        ----------
        tuple[str, list[str]]
            Heading and body.
    """
    body: list[str] = [*table(("Syntax", "Default", "Since"), [(code(flag.usage()), default_text(command, flag), flag.since or FIRST_VERSION)]), ""]
    if command.name == "check" and flag.name in UNAVAILABLE_FLAGS:
        body.extend(["> [!WARNING]", f"> Not available yet: {code(f'{PROGRAM_NAME} check')} refuses this flag with exit code "
                     f"{code(str(int(ExitCode.USAGE)))}.", ""])
    example: str = example_line(command, flag)
    validate_example(example)
    body.extend([*wrap(flag_paragraph(command, flag)), "", "Example:", "", *fenced("bash", example)])
    return flag_heading(flag), body


def exit_section(command: CommandSpec) -> list[str]:
    """
        Exit code table of a command.

        Parameters
        ----------
        command : CommandSpec
            The command.

        Returns
        ----------
        list[str]
            The section body.

        Raises
        ----------
        GenerationError
            The command has no exit code list.
    """
    name: str = page_name(command)
    if name not in EXIT_CODES:
        raise GenerationError(f"No exit codes for '{name}': add it to EXIT_CODES.")
    rows: list[tuple[str, str]] = [
        (code(str(int(exit_code))), EXIT_MEANING_OVERRIDES.get((command.name, exit_code), EXIT_MEANINGS[exit_code]))
        for exit_code in EXIT_CODES[name]
    ]
    return table(("Exit code", "Meaning"), rows, numeric=(0,))


def command_page(command: CommandSpec) -> Page:
    """
        Reference page of one command.

        Parameters
        ----------
        command : CommandSpec
            The command (the root for the global flags).

        Returns
        ----------
        Page
            The page.
    """
    is_root: bool = command is ROOT_COMMAND
    title: str = code(PROGRAM_NAME if is_root else f"{PROGRAM_NAME} {command.name}")
    synopsis: str = render_usage(chain_of(command)).removeprefix("Usage: ")
    sections: list[tuple[str, list[str]]] = [("Synopsis", fenced("text", synopsis))]
    if command.operands is not None and command.single_operand:
        sections.append(("Arguments", table(("Argument", "Default"), [(code(command.operands.display()), "-")]) + ["", *wrap(command.operand_help)]))
    elif command.operands is not None:
        sections.append(("Arguments", table(("Argument", "Default"), [
            (code(f"{command.operands.display()} ..."), "the whole project"),
        ]) + ["", *wrap("Files or directories to report on. The whole project stays loaded, so rules that look at "
                        "several files still see all of them.")]))
    if is_root:
        sections.append(("Commands", table(("Command", "Effect"), [
            (f"[{code(f'{PROGRAM_NAME} {sub.name}')}]({sub.name}.md)", sub.description) for sub in command.subcommands
        ])))
    sections.extend(flag_section(command, flag) for flag in command.flags)
    if not is_root:
        inherited: list[FlagSpec] = [flag for flag in ROOT_COMMAND.flags if flag.inherited]
        sections.append(("Global flags", wrap(
            f"These flags of {code(PROGRAM_NAME)} are also accepted after {code(command.name)}: "
            + ", ".join(f"[{code(flag_token(flag))}]({GLOBAL_PAGE}.md#{anchor(flag_heading(flag))})" for flag in inherited)
            + "."
        )))
    sections.append(("Exit codes", exit_section(command)))
    summary: str = (
        f"{ROOT_COMMAND.description} This page lists the flags accepted before any subcommand."
        if is_root else
        f"{command.description} Every flag of {code(f'{PROGRAM_NAME} {command.name}')}, in the order of "
        f"{code(f'{PROGRAM_NAME} {command.name} --help')}."
    )
    see_also: list[tuple[str, str, str]] = [("Flags", "../flags.md", "every flag of every command on one page")]
    if is_root:
        see_also.append((code(f"{PROGRAM_NAME} check"), "check.md", "the main command"))
    else:
        see_also.append(("Global flags", f"{GLOBAL_PAGE}.md", f"flags accepted by every command"))
    if command.name in ("check", "rule"):
        see_also.append(("Rules", "../rules/README.md", "the rules these flags select and tune"))
    see_also.append(("Exit codes", "../exit-codes.md", "what each exit code means"))
    if command.name in COMMAND_GUIDES:
        see_also.insert(0, COMMAND_GUIDES[command.name])
    label: str = "Global flags" if is_root else command.name.capitalize()
    breadcrumb: list[tuple[str, str | None]] = [("Documentation", "../../README.md"), ("Reference", None), (label, None)]
    return Page(f"reference/cli/{page_name(command)}.md", page(title, breadcrumb, summary, sections, see_also))


def flags_page() -> Page:
    """
        Overview of every flag of every command.

        Returns
        ----------
        Page
            The page.
    """
    sections: list[tuple[str, list[str]]] = []
    for command in (ROOT_COMMAND, *ROOT_COMMAND.subcommands):
        target: str = f"cli/{page_name(command)}.md"
        rows: list[tuple[str, str, str, str]] = []
        for flag in command.flags:
            names: str = ", ".join(code(token) for token in flag.tokens)
            effect: str = flag.description
            if command.name == "check" and flag.name in UNAVAILABLE_FLAGS:
                effect = "Not available yet: " + effect[0].lower() + effect[1:]
            rows.append((
                f"[{names}]({target}#{anchor(flag_heading(flag))})",
                " ".join(code(value.display()) for value in flag.values) or "-",
                default_text(command, flag),
                effect,
            ))
        heading: str = "Global flags" if command is ROOT_COMMAND else code(f"{PROGRAM_NAME} {command.name}")
        intro: str = (
            f"Accepted before any subcommand. Details: [{code(PROGRAM_NAME)}]({target})."
            if command is ROOT_COMMAND else
            f"{command.description} Details: [{code(f'{PROGRAM_NAME} {command.name}')}]({target})."
        )
        sections.append((heading, [*wrap(intro), "", *table(("Flag", "Value", "Default", "Effect"), rows)]))
    summary: str = (f"Every flag of every {code(PROGRAM_NAME)} command, one table per command. Each flag links to its "
                    "full description.")
    breadcrumb: list[tuple[str, str | None]] = [("Documentation", "../README.md"), ("Reference", None), ("Flags", None)]
    see_also: list[tuple[str, str, str]] = [
        ("Global flags", f"cli/{GLOBAL_PAGE}.md", "the flags accepted before any subcommand"),
        (code(f"{PROGRAM_NAME} check"), "cli/check.md", "every flag of the main command, with examples"),
        ("Rules", "rules/README.md", "what the selection flags select"),
        ("Configuration file", "configuration-file.md", "the keys that set the same options for a whole project"),
    ]
    return Page("reference/flags.md", page("Flags", breadcrumb, summary, sections, see_also))


# ============================================================
# API PAGES
# ============================================================

# Public modules of `jccs_api`, in reading order: (module, page name, short description for the index).
API_MODULES: tuple[tuple[str, str, str], ...] = (
    ("jccs_api", "jccs-api", "Versions, `require` and the names an addon imports most"),
    ("jccs_api.addon", "addon", "The manifest: `Addon`, `Language`, `ConfigKey`, lazy references"),
    ("jccs_api.analysis", "analysis", "Files, lines, tokens, nodes, units and positions"),
    ("jccs_api.frontend", "frontend", "The frontend interface of a language and its verifier"),
    ("jccs_api.primitives", "primitives", "Check primitives, findings and the read-only project view"),
    ("jccs_api.fixers", "fixers", "Fixers, the edits they return and the project view they read"),
    ("jccs_api.naming", "naming", "Name splitting and case conversion shared by every language"),
    ("jccs_api.errors", "errors", "Error classes an addon raises or subclasses"),
    ("jccs_api.testing", "testing", "The test kit: contract checks, in-memory runs, self-test cases"),
    ("jccs_api.docs", "docs", "Rule pages of an addon in the format of this reference"),
)

# Folder of the API pages, relative to the documentation directory.
API_FOLDER: str = "reference/api"

# Parenthesised references to the internal plans and decisions (`(plan 19, section 5.3)`, `(API-S1)`), left out of
# the pages: addon authors do not have the plans.
PLAN_REFERENCE_PATTERN: re.Pattern[str] = re.compile(r"\s*\((?:[^()]*\bplans? \d+[^()]*|[^()]*devs/plans/[^()]*|[A-Z]+-[A-Z]?\d+[^()]*)\)")

# Dotted module prefixes inside an annotation (`collections.abc.Mapping` -> `Mapping`).
MODULE_PREFIX_PATTERN: re.Pattern[str] = re.compile(r"\b[A-Za-z_]\w*\.(?=[A-Za-z_])")

# A docstring line that names the kind of the object: `(dataclass)`, `(ABC)`, `(Protocol)`.
KIND_LINE_PATTERN: re.Pattern[str] = re.compile(r"\([A-Za-z][\w ,.-]*\)")

# Docstring sections turned into tables, in page order.
DOC_SECTIONS: tuple[str, ...] = ("Attributes", "Parameters", "Returns", "Raises")


def without_plans(text: str) -> str:
    """
        A docstring text without its references to the internal plans.

        Parameters
        ----------
        text : str
            Docstring text.

        Returns
        ----------
        str
            The text.
    """
    return PLAN_REFERENCE_PATTERN.sub("", text)


def doc_summary(obj: Any) -> str:
    """
        First paragraph of a docstring: the lines before the first blank line, kind line or section.

        Parameters
        ----------
        obj : Any
            Documented object.

        Returns
        ----------
        str
            The paragraph ("" without docstring).
    """
    lines: list[str] = []
    for line in (inspect.getdoc(obj) or "").splitlines():
        stripped: str = line.strip()
        if not stripped or KIND_LINE_PATTERN.fullmatch(stripped) or stripped in DOC_SECTIONS:
            break
        lines.append(stripped)
    return without_plans(" ".join(lines))


def doc_entries(obj: Any, section: str) -> list[tuple[str, str, str]]:
    """
        Entries of one section of a numpy-style docstring.

        Parameters
        ----------
        obj : Any
            Documented object.
        section : str
            Section title (`Attributes`, `Parameters`, `Returns`, `Raises`).

        Returns
        ----------
        list[tuple[str, str, str]]
            (name, type, description); the name is "" for `Returns` and `Raises` entries.
    """
    lines: list[str] = (inspect.getdoc(obj) or "").splitlines()
    entries: list[tuple[str, str, str]] = []
    inside: bool = False
    for index, line in enumerate(lines):
        following: str = lines[index + 1] if index + 1 < len(lines) else ""
        if line.strip() in DOC_SECTIONS and following.strip().startswith("---"):
            inside = line.strip() == section
            continue
        if not inside or not line.strip() or line.strip().startswith("---"):
            continue
        if not line.startswith(" "):
            name, separator, kind = line.partition(" : ")
            entries.append((name.strip(), kind.strip(), "") if separator else ("", line.strip(), ""))
        elif entries:
            name, kind, description = entries[-1]
            entries[-1] = (name, kind, f"{description} {line.strip()}".strip())
    return [(name, kind, without_plans(description)) for name, kind, description in entries]


def annotation_text(annotation: Any) -> str:
    """
        An annotation as it is written in code, without module prefixes.

        Parameters
        ----------
        annotation : Any
            The annotation.

        Returns
        ----------
        str
            Its text.
    """
    if isinstance(annotation, type) and not getattr(annotation, "__args__", None):
        return annotation.__qualname__
    return MODULE_PREFIX_PATTERN.sub("", inspect.formatannotation(annotation)).replace("NoneType", "None")


def value_text(value: Any) -> str:
    """
        A value as code, stable from one run to the next (sets are sorted).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        str
            Its text.
    """
    if isinstance(value, Enum):
        return f"{type(value).__name__}.{value.name}"
    if repr(value) == "<factory>":
        return "<factory>"
    if isinstance(value, frozenset | set):
        items: list[str] = sorted(value_text(item) for item in value)
        return f"{type(value).__name__}({{{', '.join(items)}}})" if items else f"{type(value).__name__}()"
    if isinstance(value, tuple):
        return "(" + ", ".join(value_text(item) for item in value) + ("," if len(value) == 1 else "") + ")"
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{value_text(key)}: {value_text(item)}" for key, item in value.items()) + "}"
    if isinstance(value, str | int | float | bool | type(None)):
        return repr(value)
    if isinstance(value, type):
        return value.__qualname__
    return f"{type(value).__name__}(...)"


def signature_text(function: Any, skip_first: bool = False) -> str:
    """
        Parameters and return annotation of a callable, as written in code.

        Parameters
        ----------
        function : Any
            The callable.
        skip_first : bool
            Whether to leave out the first parameter (`self`, `cls`).

        Returns
        ----------
        str
            `(a: int, *, b: str = 'x') -> bool`.
    """
    signature: inspect.Signature = inspect.signature(function)
    parts: list[str] = []
    star: bool = False
    for position, parameter in enumerate(signature.parameters.values()):
        if (skip_first and position == 0) or parameter.name.startswith("_"):
            continue
        if parameter.kind is inspect.Parameter.KEYWORD_ONLY and not star:
            parts.append("*")
            star = True
        prefix: str = {inspect.Parameter.VAR_POSITIONAL: "*", inspect.Parameter.VAR_KEYWORD: "**"}.get(parameter.kind, "")
        star = star or parameter.kind is inspect.Parameter.VAR_POSITIONAL
        text: str = prefix + parameter.name
        if parameter.annotation is not inspect.Parameter.empty:
            text += f": {annotation_text(parameter.annotation)}"
        if parameter.default is not inspect.Parameter.empty:
            text += f" = {value_text(parameter.default)}"
        parts.append(text)
    result: str = f"({', '.join(parts)})"
    if signature.return_annotation is not inspect.Signature.empty:
        result += f" -> {annotation_text(signature.return_annotation)}"
    return result


def source_comment(module: Any, name: str) -> str:
    """
        The comment written above the assignment of a module constant (constants have no docstring).

        Parameters
        ----------
        module : Any
            Module that assigns the name.
        name : str
            Constant name.

        Returns
        ----------
        str
            The comment text ("" when there is none).
    """
    lines: list[str] = inspect.getsource(module).splitlines()
    for index, line in enumerate(lines):
        if re.match(rf"{re.escape(name)}\s*[:=]", line):
            comment: list[str] = []
            for previous in reversed(lines[:index]):
                if not previous.startswith("#"):
                    break
                comment.insert(0, previous.lstrip("# ").strip())
            return without_plans(" ".join(comment))
    return ""


def entries_table(title: str, entries: list[tuple[str, str, str]]) -> list[str]:
    """
        Table of the entries of a docstring section.

        Parameters
        ----------
        title : str
            Section title.
        entries : list[tuple[str, str, str]]
            (name, type, description).

        Returns
        ----------
        list[str]
            The lines, after a label line ([] without entries).
    """
    if not entries:
        return []
    if title in ("Returns", "Raises"):
        header: tuple[str, ...] = ("Type" if title == "Returns" else "Error", "Meaning")
        rows: list[tuple[str, ...]] = [(code(kind), description or "-") for _, kind, description in entries]
    else:
        header = ("Name", "Type", "Description")
        rows = [(code(name), code(kind) if kind else "-", description or "-") for name, kind, description in entries]
    return ["", f"{title}:", "", *table(header, rows)]


def class_members(cls: type) -> list[tuple[str, str]]:
    """
        Public methods and properties a class defines itself, with their first docstring paragraph.

        Parameters
        ----------
        cls : type
            The class.

        Returns
        ----------
        list[tuple[str, str]]
            (signature as code, summary), in definition order.
    """
    members: list[tuple[str, str]] = []
    for name, member in vars(cls).items():
        if name.startswith("_"):
            continue
        if isinstance(member, property):
            members.append((code(name), doc_summary(member) or "-"))
        elif isinstance(member, staticmethod | classmethod):
            members.append((code(name + signature_text(member.__func__, isinstance(member, classmethod))), doc_summary(member.__func__) or "-"))
        elif inspect.isfunction(member):
            members.append((code(name + signature_text(member, True)), doc_summary(member) or "-"))
    return members


def class_kind(cls: type) -> str:
    """
        Kind of a public class, as named on the API pages.

        Parameters
        ----------
        cls : type
            The class.

        Returns
        ----------
        str
            `enum`, `exception`, `protocol`, `dataclass`, `abstract class` or `class`.
    """
    if issubclass(cls, Enum):
        return "enum"
    if issubclass(cls, BaseException):
        return "exception"
    if getattr(cls, "_is_protocol", False):
        return "protocol"
    if dataclasses.is_dataclass(cls):
        return "dataclass"
    if inspect.isabstract(cls):
        return "abstract class"
    return "class"


def class_section(cls: type, name: str) -> list[str]:
    """
        Body of the section of a public class: declaration, summary, fields or members, methods.

        Parameters
        ----------
        cls : type
            The class.
        name : str
            Public name (it may differ from the class name).

        Returns
        ----------
        list[str]
            The lines.
    """
    kind: str = class_kind(cls)
    bases: list[str] = [base.__qualname__ for base in cls.__bases__ if base is not object and base.__name__ != "Generic"]
    declaration: str = f"class {name}" + (f"({', '.join(bases)})" if bases else "")
    if kind == "dataclass":
        declaration += f"\n{name}{signature_text(cls)}"
    body: list[str] = [*fenced("text", declaration), "", *wrap(f"{kind.capitalize()}. {doc_summary(cls)}")]
    if kind == "enum":
        body.extend(["", "Members:", "", *table(("Member", "Value"), [(code(member.name), code(repr(member.value))) for member in cls])])
    else:
        body.extend(entries_table("Attributes", doc_entries(cls, "Attributes")))
    members: list[tuple[str, str]] = class_members(cls) if kind != "enum" else []
    if members:
        body.extend(["", "Methods and properties:", "", *table(("Member", "Description"), members)])
    return body


def name_summary(module: Any, name: str) -> str:
    """
        First paragraph that documents a public name: the docstring of a class or function, else the comment above the
        assignment of a constant or type alias (in the module, or in the module it is imported from).

        Parameters
        ----------
        module : Any
            The module.
        name : str
            The name, from its `__all__`.

        Returns
        ----------
        str
            The text ("" when there is none).
    """
    obj: Any = getattr(module, name)
    if inspect.isclass(obj) or inspect.isfunction(obj):
        return doc_summary(obj)
    comment: str = source_comment(module, name)
    if not comment:
        origin: re.Match[str] | None = re.search(rf"^from ([\w.]+) import [^\n]*\b{re.escape(name)}\b", inspect.getsource(module), re.MULTILINE)
        comment = source_comment(importlib.import_module(origin.group(1)), name) if origin else ""
    return comment


def name_section(module: Any, name: str) -> list[str]:
    """
        Body of the section of one public name of a module.

        Parameters
        ----------
        module : Any
            The module.
        name : str
            The name, from its `__all__`.

        Returns
        ----------
        list[str]
            The lines.

        Raises
        ----------
        GenerationError
            The name has no docstring nor comment to document it.
    """
    obj: Any = getattr(module, name)
    if inspect.isclass(obj):
        body: list[str] = class_section(obj, name)
    elif inspect.isfunction(obj):
        body = [*fenced("text", f"def {name}{signature_text(obj)}"), "", *wrap(f"Function. {doc_summary(obj)}")]
        for section in ("Parameters", "Returns", "Raises"):
            body.extend(entries_table(section, doc_entries(obj, section)))
    else:
        comment: str = name_summary(module, name)
        if hasattr(obj, "__origin__"):
            body = [*fenced("text", f"{name} = {annotation_text(obj)}"), "", *wrap(f"Type alias. {comment}")]
        else:
            body = [*fenced("text", f"{name}: {type(obj).__name__} = {value_text(obj)}"), "", *wrap(f"Constant. {comment}")]
    if body[-1].endswith(". "):
        raise GenerationError(f"{module.__name__}.{name} has no docstring: document it.")
    return body


def api_page(module_name: str, page_file: str) -> Page:
    """
        Reference page of one public module of `jccs_api`: one section per name of its `__all__`.

        Parameters
        ----------
        module_name : str
            Module name.
        page_file : str
            Page name, without `.md`.

        Returns
        ----------
        Page
            The page.
    """
    module: Any = importlib.import_module(module_name)
    names: list[str] = sorted(module.__all__, key=lambda item: (not item[0].isupper() or item.isupper(), item))
    sections: list[tuple[str, list[str]]] = [("Names", table(("Name", "Summary"), [
        (f"[{code(name)}](#{anchor(code(name))})", name_summary(module, name).split(". ")[0]) for name in names
    ]))]
    sections.extend((code(name), name_section(module, name)) for name in names)
    summary: str = (f"{doc_summary(module)} Every public name of {code(module_name)}, generated from the docstrings: "
                    f"import them as {code(f'from {module_name} import <name>')}.")
    breadcrumb: list[tuple[str, str | None]] = [("Documentation", "../../README.md"), ("Reference", None), ("API", "README.md"),
                                                (code(module_name), None)]
    see_also: list[tuple[str, str, str]] = [
        ("API reference", "README.md", "every module of the addon API"),
        ("Write an addon", "../../addons/writing-an-addon.md", "the step-by-step guide that uses these names"),
    ]
    return Page(f"{API_FOLDER}/{page_file}.md", page(code(module_name), breadcrumb, summary, sections, see_also))


def api_index() -> Page:
    """
        Index of the API reference: the modules of `jccs_api`, the versions and the stability promise.

        Returns
        ----------
        Page
            The page.
    """
    package: Any = importlib.import_module("jccs_api")
    rows: list[tuple[str, str]] = [(f"[{code(name)}]({file}.md)", what) for name, file, what in API_MODULES]
    stability: str = (
        f"An addon imports {code('jccs_api')} only, never {code('sources')}. Every name in the {code('__all__')} of a "
        f"module is public; nothing else is. Within one {code('API_VERSION')} (currently {package.API_VERSION}, for the "
        f"whole JCCS 3.x series), no public name is removed or narrowed; each addition increments "
        f"{code('API_REVISION')} (currently {package.API_REVISION})."
    )
    sections: list[tuple[str, list[str]]] = [("Modules", table(("Module", "Holds"), rows)), ("Stability", wrap(stability))]
    summary: str = (f"The public Python API of JCCS for addons, the {code('jccs_api')} package, generated from its "
                    "docstrings: one page per module, one section per public name.")
    breadcrumb: list[tuple[str, str | None]] = [("Documentation", "../../README.md"), ("Reference", None), ("API", None)]
    see_also: list[tuple[str, str, str]] = [
        ("Write addons", "../../addons/README.md", "the author guide, from the sample addon to the release"),
        ("Manifest", "../../addons/manifest.md", "every field of the manifest, with the validation messages"),
        ("Test an addon", "../../addons/testing.md", "how the test kit is used in an addon suite"),
    ]
    return Page(f"{API_FOLDER}/README.md", page("API reference", breadcrumb, summary, sections, see_also))


def api_pages() -> list[Page]:
    """
        Every page of the API reference.

        Returns
        ----------
        list[Page]
            The index, then one page per module.
    """
    return [api_index(), *(api_page(name, file) for name, file, _ in API_MODULES)]


# ============================================================
# GENERATION
# ============================================================

def check_sample_rule(catalog: RuleCatalog) -> None:
    """
        Make sure the rule used by examples exists and has the sample argument.

        Parameters
        ----------
        catalog : RuleCatalog
            Rule catalog.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        GenerationError
            The rule or its argument does not exist.
    """
    rule_code, rule_id, argument, _ = SAMPLE_RULE
    rule: RuleDefinition | None = catalog.rules.get(rule_id)
    if rule is None or rule.code != rule_code or argument not in rule.arguments:
        raise GenerationError(f"SAMPLE_RULE {rule_id} ({rule_code}) with argument {argument} does not exist: update it.")


def generate() -> list[Page]:
    """
        Every generated page.

        Returns
        ----------
        list[Page]
            The pages, sorted by path.

        Raises
        ----------
        GenerationError
            Something in the code cannot be documented.
    """
    catalog: RuleCatalog = RuleCatalog.load()
    check_sample_rule(catalog)
    pages: list[Page] = [flags_page()]
    pages.extend(command_page(command) for command in (ROOT_COMMAND, *ROOT_COMMAND.subcommands))
    pages.append(rules_index(catalog))
    for ruleset in catalog.rulesets.rulesets.values():
        pages.append(ruleset_index(catalog, ruleset))
        pages.extend(category_page_content(catalog, ruleset, category) for category in set_categories(catalog, ruleset))
    pages.extend(api_pages())
    return sorted(pages, key=lambda item: item.path)


def stale_pages(directory: Path, pages: list[Page]) -> list[Path]:
    """
        Generated pages left in the generated directories that the code no longer produces.

        Parameters
        ----------
        directory : Path
            Documentation directory.
        pages : list[Page]
            Pages produced now.

        Returns
        ----------
        list[Path]
            The stale files.
    """
    produced: set[Path] = {directory / item.path for item in pages}
    stale: list[Path] = []
    for relative in GENERATED_DIRECTORIES:
        for path in sorted((directory / relative).rglob("*.md") if relative.startswith("reference/rules") else (directory / relative).glob("*.md")):
            if path not in produced and path.read_bytes().startswith(GENERATED_MARKER.encode("utf-8")):
                stale.append(path)
    return stale


def differences(directory: Path, pages: list[Page]) -> list[str]:
    """
        Pages that are missing, out of date or stale.

        Parameters
        ----------
        directory : Path
            Documentation directory.
        pages : list[Page]
            Pages produced now.

        Returns
        ----------
        list[str]
            One line per problem.
    """
    problems: list[str] = []
    for item in pages:
        target: Path = directory / item.path
        if not target.is_file():
            problems.append(f"missing: {item.path}")
        elif target.read_bytes() != item.content.encode("utf-8"):
            problems.append(f"out of date: {item.path}")
    problems.extend(f"stale: {path.relative_to(directory)}" for path in stale_pages(directory, pages))
    return problems


def write(directory: Path, pages: list[Page]) -> list[str]:
    """
        Write the pages that changed and remove the stale ones.

        Parameters
        ----------
        directory : Path
            Documentation directory.
        pages : list[Page]
            Pages produced now.

        Returns
        ----------
        list[str]
            One line per file written or removed.
    """
    changes: list[str] = []
    for path in stale_pages(directory, pages):
        path.unlink()
        changes.append(f"removed: {path.relative_to(directory)}")
    for item in pages:
        target: Path = directory / item.path
        if target.is_file() and target.read_bytes() == item.content.encode("utf-8"):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(item.content.encode("utf-8"))
        changes.append(f"written: {item.path}")
    return changes


def main(argv: list[str] | None = None) -> int:
    """
        Parse the arguments, then write or check the pages.

        Parameters
        ----------
        argv : list[str] | None
            Arguments (default: sys.argv).

        Returns
        ----------
        int
            0 on success, 1 when `--check` finds a difference or the code cannot be documented.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Generate the reference pages of docs/.")
    parser.add_argument("--check", action="store_true", help="only report missing, out of date or stale pages")
    parser.add_argument("--output", type=Path, default=DOCS_DIRECTORY, help="documentation directory (default: docs/)")
    arguments: argparse.Namespace = parser.parse_args(argv)
    try:
        pages: list[Page] = generate()
    except GenerationError as error:
        print(f"generate_docs: {error}", file=sys.stderr)
        return 1
    if arguments.check:
        problems: list[str] = differences(arguments.output, pages)
        for problem in problems:
            print(problem)
        if problems:
            print("generate_docs: run `make docs` to update the generated pages.", file=sys.stderr)
        return 1 if problems else 0
    for change in write(arguments.output, pages):
        print(change)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
