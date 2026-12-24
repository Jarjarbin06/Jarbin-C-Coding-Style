import configparser
import importlib.util
import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.constants import (
    FORMAT_SHARED_FLAGS,
    ADDONS_HEADER,
    ALL_BACKUPS,
    BACKUP_ORIGIN_FILE_NAME,
    BUILTIN_PACKAGE,
    BUILTIN_PRESETS_DIRECTORY,
    BUILD_INFO_FILE,
    BUILTIN_RULESETS_DIRECTORY,
    CONFIG_FILE_NAME,
    DEFAULT_GITHUB_API_URL,
    DEFAULT_PYPI_URL,
    DISTRIBUTION_NAME,
    GITHUB_REPOSITORY,
    INSTALL_ROOT,
    INTERNAL_CODE_PREFIX,
    JARTEST_SUITE,
    GLOBAL_PRESETS_DIRECTORY_NAME,
    JOURNAL_DIRECTORY,
    LATEST_JOURNAL,
    METHOD_GIT,
    METHOD_ARCHIVE,
    METHOD_RELEASE,
    NO_PRESET,
    PIN_LATEST,
    UI_THEME_NAMES,
    PRESET_FILE_SUFFIX,
    PRESET_NAME_PATTERN,
    PRESET_SECTION,
    PROJECT_BACKUPS_DIRECTORY_NAME,
    PROJECT_DIRECTORY_NAME,
    PROJECT_PACKAGE,
    RULESET_FILE_NAME,
    SELFTEST_SUITE,
    WATCH_DEFAULT_DEBOUNCE,
    WATCH_DEFAULT_INTERVAL,
    WATCH_SHARED_FLAGS,
)
from sources.enums import ArgumentType, Shell
from sources.languages.kinds import VANILLA_KIND_REGISTRY


# Words allowed in generated scripts: tokens, command names, choices, categories, rule IDs, codes and ruleset names.
# Anything else is refused, so that no generated script can contain shell syntax coming from the specifications.
SAFE_WORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_.+/:=-]+")

# Value kind of a path argument (completed with file names).
KIND_PATH: str = "path"

# Value kind of a directory argument (completed with directory names).
KIND_DIRECTORY: str = "dir"

# Value kind of a rule category argument (`rule --create`).
KIND_CATEGORY: str = "category"

# Value kind of one rule (completed with the codes and the qualified IDs of the rules of every built-in set).
KIND_RULE: str = "rule"

# Value kind of a rule selector (`check -R`): the rules of KIND_RULE and the `<package>:<set>/<category>` groups.
KIND_SELECTOR: str = "selector"

# Value kind of a `jccs explain` code (completed with the rules of KIND_RULE and the internal codes).
KIND_CODE: str = "code"

# Value kind of a ruleset (`--ruleset`): the built-in set names, alone or as `<language>=<set>`.
KIND_RULESET: str = "ruleset"

# Value kinds of the flags whose values are rulesets, by flag name (their metavar, <[language=]set>, is not a kind).
RULESET_FLAG_KINDS: dict[str, tuple[str, ...]] = {"ruleset": (KIND_RULESET,)}

# Value kind of a shell command (`watch --on-change`): completed with the command names of the shell.
KIND_COMMAND: str = "command"

# Value kind of a free value (no completion).
KIND_TEXT: str = "text"

# Value kind of a `--clean-all` backup name (completed with the projects saved in the global directory).
KIND_BACKUP: str = "backup"

# Value kind of a backup name or `all` (`--clean-backups`).
KIND_BACKUP_OR_ALL: str = "backup-or-all"

# Value kinds of the flags whose values are backup names, by flag name (their metavar, <project>, is generic).
BACKUP_FLAG_KINDS: dict[str, tuple[str, ...]] = {"restore": (KIND_BACKUP,), "clean_backups": (KIND_BACKUP_OR_ALL,)}

# Value kind of a preset name of `init --preset` (built-in presets, presets of the global directory, `none`).
KIND_PRESET: str = "preset"

# Value kinds of the flags whose values are preset names, by flag name.
PRESET_FLAG_KINDS: dict[str, tuple[str, ...]] = {"preset": (KIND_PRESET,)}

# Flags a command reuses from another command, listed in their own group by zsh (`-- check option --`): command
# name -> (group, names of the reused flags).
SHARED_FLAG_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {"watch": ("check", WATCH_SHARED_FLAGS), "format": ("check", FORMAT_SHARED_FLAGS)}

# Group of the flags a subcommand inherits from the program (`--no-color`, `--clean`...), listed by zsh after the
# flags of the command itself (`-- global options --`).
GLOBAL_FLAG_GROUP: str = "global"

# Prefix of an enumerated value kind, followed by the choices separated by "|".
KIND_ENUM_PREFIX: str = "enum:"

# Value kinds of the flags whose values are theme names (`jccs ui --theme`), by flag name: the fixed list of themes.
THEME_FLAG_KINDS: dict[str, tuple[str, ...]] = {"theme": (KIND_ENUM_PREFIX + "|".join(UI_THEME_NAMES),)}

# Value kinds of the flags whose values are language names (`rule --create --language`), by flag name: the vanilla
# languages (addon languages join them when completion embeds addons, plan 18 section 11.9).
LANGUAGE_FLAG_KINDS: dict[str, tuple[str, ...]] = {"language": (KIND_ENUM_PREFIX + "|".join(VANILLA_KIND_REGISTRY.languages),)}

# Value kind of the argument name of `check -S <rule> <arg> <value>` and `rule --set`: the arguments of the rule typed
# just before, embedded per rule when the script is generated.
KIND_RULE_ARGUMENT: str = "rule-argument"

# Value kind of the argument value of `-S` and `rule --set`: the choices of an enum or bool argument, else a message
# made from its type and bounds.
KIND_RULE_VALUE: str = "rule-value"

# Value kinds of the flags that set a rule argument, by flag name.
RULE_ARGUMENT_FLAG_KINDS: dict[str, tuple[str, ...]] = {
    "override": (KIND_RULE, KIND_RULE_ARGUMENT, KIND_RULE_VALUE),
    "set": (KIND_RULE, KIND_RULE_ARGUMENT, KIND_RULE_VALUE),
}

# Value kinds of the flags whose values are rule categories (`rule --category`), by flag name.
CATEGORY_FLAG_KINDS: dict[str, tuple[str, ...]] = {"category": (KIND_CATEGORY,)}

# Prefix of the kind of a free value, followed by its ID `<command>.<flag>` (`.<index>` after the first value): the
# shells show its requirement (zsh message, fish description) and offer its suggestions and source candidates.
KIND_VALUES_PREFIX: str = "values:"

# Source of the candidates of `--parallel`: `auto`, then 1 to the number of CPUs (`nproc`, `getconf`, else 1).
SOURCE_CPUS: str = "cpus"

# Source of the candidates of `check --rollback`: the fix journals of the project, newest first.
SOURCE_JOURNAL: str = "journal"

# Source of the candidates of `--changed-only`: the branches and the tags of the git repository.
SOURCE_GIT_REFS: str = "git-ref"

# Source of the candidates of `history --since`: today's date (`date +%F`).
SOURCE_TODAY: str = "today"

# Source of the candidates of `update --pin`: the stable release versions of the release source of the installation,
# fetched with curl or wget (2 s at most) and cached for 10 minutes (RELEASE_ROWS_FUNCTION).
SOURCE_RELEASES: str = "release"

# Candidates read at completion time, by value ID (only shell commands run; never python or jccs).
VALUE_SOURCES: dict[str, str] = {
    "check.parallel": SOURCE_CPUS,
    "watch.parallel": SOURCE_CPUS,
    "format.parallel": SOURCE_CPUS,
    "check.rollback": SOURCE_JOURNAL,
    "check.changed_only": SOURCE_GIT_REFS,
    "check.changed_lines": SOURCE_GIT_REFS,
    "watch.changed_only": SOURCE_GIT_REFS,
    "history.since": SOURCE_TODAY,
    "update.pin": SOURCE_RELEASES,
}

# Fixed suggestions of a git ref, offered before the branches and the tags.
GIT_REF_SUGGESTIONS: tuple[tuple[str, str], ...] = ((":staged", "the staged changes (index)"), ("HEAD", "the last commit"), ("HEAD~1", "the commit before it"))

# Fixed suggestions of free values, by value ID: (value, description) pairs, offered before the source candidates.
VALUE_SUGGESTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "check.rollback": ((LATEST_JOURNAL, "the most recent fix journal"),),
    "update.pin": ((PIN_LATEST, "the latest release of the channel"),),
    "check.changed_only": GIT_REF_SUGGESTIONS,
    "check.changed_lines": GIT_REF_SUGGESTIONS,
    "watch.changed_only": GIT_REF_SUGGESTIONS,
    "watch.interval": ((f"{WATCH_DEFAULT_INTERVAL:g}", "default"), *((value, "") for value in ("0.1", "0.2", "1", "2", "5", "10"))),
    "watch.debounce": ((f"{WATCH_DEFAULT_DEBOUNCE:g}", "default"), *((value, "") for value in ("0", "0.5", "1", "2", "5"))),
    "history.since": (("30m", "30 minutes"), ("12h", "12 hours"), ("1d", "1 day"), ("7d", "1 week"), ("2w", "2 weeks"), ("30d", "30 days")),
}

# Value ID of `jccs test --filter` (completed with the self-test groups and, in a development checkout, the JarTest
# groups).
TEST_FILTER_VALUE: str = "test.filter"

# Value ID of `jccs addons --filter` (completed with the test groups of the addons embedded in the script).
ADDON_FILTER_VALUE: str = "addons.filter"

# Top-level groups of the self-test (`selftest/<group>/...`, sources/selftest/cases.py).
SELFTEST_FILTER_GROUPS: tuple[str, ...] = ("environment", "rules", "golden")

# Release source of an installation installed from PyPI (or of unknown origin): the PyPI JSON API.
RELEASES_PYPI: str = "pypi"

# Release source of a standalone binary: the GitHub releases API.
RELEASES_GITHUB: str = "github"

# Release source of a git checkout: the tags of its `origin` remote.
RELEASES_GIT: str = "git"

# Sort of the release versions, newest first, each once (`sort -u` compares the three keys).
RELEASE_SORT: str = "sort -t. -k1,1nr -k2,2nr -k3,3nr -u"

# URL of the release list of a release source, as `jccs update` reads it: (environment variable that replaces the
# base URL, default base URL, path). A git checkout reads the tags of its remote instead.
RELEASE_URLS: dict[str, tuple[str, str, str]] = {
    RELEASES_PYPI: ("JCCS_PYPI_URL", DEFAULT_PYPI_URL, f"/{DISTRIBUTION_NAME}/json"),
    RELEASES_GITHUB: ("JCCS_GITHUB_API_URL", DEFAULT_GITHUB_API_URL, f"/repos/{GITHUB_REPOSITORY}/releases?per_page=100"),
}

# Shell pipelines listing the stable release versions (`x.y.z`; pre-releases do not match), by release source;
# `__DOWNLOAD__` is the download function of the shell, `$url` the URL of RELEASE_URLS and `__ROOT__` the quoted
# installation root.
RELEASE_PIPELINES: dict[str, str] = {
    RELEASES_PYPI: (
        '__DOWNLOAD__ "$url"'
        r""" | grep -o '"[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*"[[:space:]]*:[[:space:]]*\[' | sed 's/^"\([^"]*\)".*/\1/' | """ + RELEASE_SORT
    ),
    RELEASES_GITHUB: (
        '__DOWNLOAD__ "$url"'
        r""" | grep -o '"tag_name"[[:space:]]*:[[:space:]]*"[vV]\{0,1\}[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*"'"""
        r""" | sed 's/.*"[vV]\{0,1\}\([0-9.]*\)"$/\1/' | """ + RELEASE_SORT
    ),
    RELEASES_GIT: (
        "GIT_TERMINAL_PROMPT=0 timeout 2 git -C __ROOT__ ls-remote --tags --refs origin 2>/dev/null"
        r""" | sed -n 's#.*refs/tags/[vV]\{0,1\}\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$#\1#p' | """ + RELEASE_SORT
    ),
}

# Requirement suffix shown by zsh when the release versions cannot be fetched.
RELEASES_FAILED: str = " (failed to fetch versions: offline?)"

# Suite of the addon tests in `jccs addons --test` IDs (`addons/<name>/...`, sources/addons/selftest.py).
ADDON_TEST_SUITE: str = "addons"

# Groups of the tests of one addon (`addons/<name>/<group>/...`, sources/addons/selftest.py).
ADDON_TEST_GROUPS: tuple[str, ...] = ("manifest", "rules", "selftest")

# Requirement of a rule argument value, by argument type (bounds and choices are added when the rule has them).
ARGUMENT_TYPE_REQUIREMENTS: dict[ArgumentType, str] = {
    ArgumentType.INT: "integer",
    ArgumentType.FLOAT: "number",
    ArgumentType.BOOL: "true or false",
    ArgumentType.STR: "text",
    ArgumentType.ENUM: "one of the choices",
    ArgumentType.REGEX: "regular expression",
    ArgumentType.LIST: "comma-separated list",
    ArgumentType.GLOB: "glob",
    ArgumentType.PATH: "path",
    ArgumentType.TEMPLATE: "template",
    ArgumentType.WORD_SET: "comma-separated words, or file:<path>",
}

# Separator of the fields of a description row ("words<TAB>hint<TAB>description") in the bash and zsh scripts.
ROW_SEPARATOR: str = "\t"

# Command whose `--show` value and operand are addon names (plan 18, section 11.9).
ADDONS_COMMAND_NAME: str = "addons"

# Flags of the `addons` command whose values are addon names.
ADDON_NAME_FLAGS: frozenset[str] = frozenset({"show"})


@dataclass(frozen=True, slots=True)
class CompletionAddons:
    """
        Installed addons embedded in a completion script when it is generated (plan 18, section 11.9): the scripts
        stay static, so a script made before an addon is installed or removed is stale (`jccs doctor`).
        (dataclass)

        Attributes
        ----------
        addons : tuple[tuple[str, str, str], ...]
            Name, version and summary of each addon, sorted by name.
        languages : tuple[str, ...]
            Languages the addons add.
        presets : tuple[tuple[str, str], ...]
            Qualified name (`python:strict`) and first description line of each addon preset.
        rules : tuple[RuleCompletion, ...]
            Rules of every set of every addon, read from the rule files (`python:pep8/naming/function_name`): their
            names, categories and codes join those of the built-in sets.
        rulesets : tuple[tuple[str, str, str], ...]
            (name, language, title) of each addon ruleset, from its `ruleset.ini`.
        code_prefixes : tuple[str, ...]
            Code prefixes of the addon rulesets (`PY-`): words that start with one are never custom rules.
    """

    addons: tuple[tuple[str, str, str], ...] = ()
    languages: tuple[str, ...] = ()
    presets: tuple[tuple[str, str], ...] = ()
    rules: tuple["RuleCompletion", ...] = ()
    rulesets: tuple[tuple[str, str, str], ...] = ()
    code_prefixes: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        """
            Addon names.

            Returns
            ----------
            tuple[str, ...]
                The names.
        """
        return tuple(name for name, _, _ in self.addons)

    @property
    def header(self) -> list[str]:
        """
            Script line listing the addons (none without addon, so that vanilla scripts do not change).

            Returns
            ----------
            list[str]
                `# Addons: python 1.0.0, cpp 1.2.0`, or nothing.
        """
        return [ADDONS_HEADER + ", ".join(f"{name} {version}" for name, version, _ in self.addons)] if self.addons else []


# Completion data of a script generated without addon.
NO_ADDONS: CompletionAddons = CompletionAddons()


@dataclass(frozen=True, slots=True)
class FlagCompletion:
    """
        What a shell needs to complete one flag.
        (dataclass)

        Attributes
        ----------
        tokens : tuple[str, ...]
            Tokens of the flag (short first).
        description : str
            One-line description.
        kinds : tuple[str, ...]
            Kind of each value (KIND_* constants, or "enum:a|b|c").
        variadic : bool
            Whether the values repeat until the next flag.
        hint : str
            Values as shown next to the flag ("<path>", "<info|minor|major|fatal>", "<glob>..."), or "".
        group : str
            Group the flag is listed under ("" for the flags of the command itself, "check" for the `check` flags
            `watch` reuses, "global" for the flags inherited from the program).
        requirements : tuple[str, ...]
            What a valid value looks like, for each value (`ValueSpec.requirement_text`).
    """

    tokens: tuple[str, ...]
    description: str
    kinds: tuple[str, ...]
    variadic: bool
    hint: str = ""
    group: str = ""
    requirements: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CommandCompletion:
    """
        What a shell needs to complete one command.
        (dataclass)

        Attributes
        ----------
        name : str
            Command name ("jccs" for the program).
        description : str
            One-line description.
        flags : tuple[FlagCompletion, ...]
            Visible flags (own flags and flags inherited from the ancestors).
        subcommands : tuple[str, ...]
            Names of the subcommands.
        operands : str | None
            Kind of the positional arguments, or None.
        subcommand_descriptions : tuple[str, ...]
            One-line description of each subcommand, in the order of `subcommands`.
    """

    name: str
    description: str
    flags: tuple[FlagCompletion, ...]
    subcommands: tuple[str, ...]
    operands: str | None
    subcommand_descriptions: tuple[str, ...] = ()


def _safe(word: str) -> str:
    """
        Check that a word can be written as is in a shell script.

        Parameters
        ----------
        word : str
            The word.

        Returns
        ----------
        str
            The word.

        Raises
        ----------
        ValueError
            The word contains characters outside SAFE_WORD_PATTERN.
    """
    if not SAFE_WORD_PATTERN.fullmatch(word):
        raise ValueError(f"unsafe word in completion data: {word!r}")
    return word


def _value_kind(value: ValueSpec) -> str:
    """
        Completion kind of a flag value.

        Parameters
        ----------
        value : ValueSpec
            The value specification.

        Returns
        ----------
        str
            The kind.
    """
    choices: tuple[str, ...] | None = value.choices
    if choices:
        return KIND_ENUM_PREFIX + "|".join(_safe(choice) for choice in choices)
    if value.metavar in (KIND_PATH, KIND_DIRECTORY, KIND_CATEGORY, KIND_RULE, KIND_SELECTOR, KIND_CODE, KIND_COMMAND):
        return value.metavar
    return KIND_TEXT


def _value_hint(value: ValueSpec) -> str:
    """
        Text shown for a flag value in the completion menus.

        Parameters
        ----------
        value : ValueSpec
            The value specification.

        Returns
        ----------
        str
            "<a|b|c>" for choices, else "<metavar>".
    """
    return "<" + ("|".join(value.choices) if value.choices else value.metavar) + ">"


def _flag(flag: FlagSpec) -> FlagCompletion:
    """
        Completion data of a flag.

        Parameters
        ----------
        flag : FlagSpec
            The flag.

        Returns
        ----------
        FlagCompletion
            The data.
    """
    return FlagCompletion(
        tokens=tuple(_safe(token) for token in flag.tokens),
        description=flag.description.rstrip("."),
        kinds=(
            BACKUP_FLAG_KINDS.get(flag.name) or PRESET_FLAG_KINDS.get(flag.name) or THEME_FLAG_KINDS.get(flag.name)
            or RULESET_FLAG_KINDS.get(flag.name) or LANGUAGE_FLAG_KINDS.get(flag.name) or RULE_ARGUMENT_FLAG_KINDS.get(flag.name)
            or CATEGORY_FLAG_KINDS.get(flag.name) or tuple(_value_kind(value) for value in flag.values)
        ),
        variadic=flag.variadic,
        hint=" ".join(_value_hint(value) for value in flag.values) + ("..." if flag.variadic and flag.values else ""),
        requirements=tuple(value.requirement_text for value in flag.values),
    )


def _free_values(flag: FlagCompletion, command: str, name: str) -> FlagCompletion:
    """
        Give each free value of a flag (KIND_TEXT) its value ID, so that the shells show its requirement and offer its
        suggestions: `values:<command>.<flag>`, then `.<index>` for the values after the first one.

        Parameters
        ----------
        flag : FlagCompletion
            The flag.
        command : str
            Its command.
        name : str
            Its name.

        Returns
        ----------
        FlagCompletion
            The flag, its free values replaced by value kinds.
    """
    kinds: tuple[str, ...] = tuple(
        KIND_VALUES_PREFIX + _safe(f"{command}.{name}" + (f".{index}" if index else "")) if kind == KIND_TEXT else kind
        for index, kind in enumerate(flag.kinds)
    )
    return replace(flag, kinds=kinds)


def _addon_kinds(flag: FlagCompletion, command: str, name: str, addons: CompletionAddons) -> FlagCompletion:
    """
        Value kinds of a flag once the installed addons are known: addon names for `addons --show`, the addon
        languages next to the vanilla ones for `--language`.

        Parameters
        ----------
        flag : FlagCompletion
            The flag.
        command : str
            Its command.
        name : str
            Its name.
        addons : CompletionAddons
            The installed addons.

        Returns
        ----------
        FlagCompletion
            The flag, its kinds replaced when addons change them.
    """
    if command == ADDONS_COMMAND_NAME and name in ADDON_NAME_FLAGS and addons.names:
        return replace(flag, kinds=(KIND_ENUM_PREFIX + "|".join(_safe(item) for item in addons.names),))
    if name in LANGUAGE_FLAG_KINDS and addons.languages:
        languages: tuple[str, ...] = tuple(dict.fromkeys((*VANILLA_KIND_REGISTRY.languages, *addons.languages)))
        return replace(flag, kinds=(KIND_ENUM_PREFIX + "|".join(_safe(item) for item in languages),))
    return flag


def collect_commands(root: CommandSpec, addons: CompletionAddons = NO_ADDONS) -> tuple[CommandCompletion, ...]:
    """
        Completion data of every command of the tree.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.
        addons : CompletionAddons
            Installed addons (addon names and languages as values).

        Returns
        ----------
        tuple[CommandCompletion, ...]
            The commands, root first.
    """
    commands: list[CommandCompletion] = []
    for chain in root.walk():
        command: CommandSpec = chain[-1]
        group, shared = SHARED_FLAG_GROUPS.get(command.name, ("", ()))
        flags: list[FlagCompletion] = [
            _free_values(_addon_kinds(replace(_flag(flag), group=group if flag.name in shared else ""), command.name, flag.name, addons), command.name, flag.name)
            for flag in command.flags
        ]
        for ancestor in chain[:-1]:
            flags.extend(
                _free_values(replace(_flag(flag), group=GLOBAL_FLAG_GROUP), ancestor.name, flag.name)
                for flag in ancestor.flags if flag.inherited and not command.find_flag(flag.tokens[0])
            )
        commands.append(CommandCompletion(
            name=_safe(command.name),
            description=command.description.rstrip("."),
            flags=tuple(flags),
            subcommands=tuple(_safe(name) for name in command.subcommand_names),
            operands=(KIND_ENUM_PREFIX + "|".join(_safe(item) for item in addons.names) if command.name == ADDONS_COMMAND_NAME and addons.names
                      else _value_kind(command.operands) if command.operands is not None else None),
            subcommand_descriptions=tuple(
                child.description.rstrip(".") for name in command.subcommand_names if (child := command.find_subcommand(name)) is not None
            ),
        ))
    return tuple(commands)


@dataclass(frozen=True, slots=True)
class ArgumentCompletion:
    """
        What the shells offer for one argument of a rule (`check -S <rule> <arg> <value>`, `rule --set`).
        (dataclass)

        Attributes
        ----------
        name : str
            Argument name (`max_lines`).
        choices : tuple[str, ...]
            Values offered: the choices of an enum, `true` and `false` for a bool, else none.
        requirement : str
            What a valid value looks like, from the type and the bounds (`integer >= 1`).
    """

    name: str
    choices: tuple[str, ...]
    requirement: str


@dataclass(frozen=True, slots=True)
class RuleCompletion:
    """
        What the shells offer for one built-in rule.
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Qualified ID (`jccs:epitech/functions/number_of_lines`).
        code : str
            Code (`C-F4`), or the qualified ID when the rule has no code or when a rule listed before it already offers
            that code (`C-G1` of `jccs:make` after `C-G1` of `jccs:epitech`: the code selects both).
        title : str
            One-line title.
        arguments : tuple[ArgumentCompletion, ...]
            Arguments of the rule, in file order (not compared: two rules are the same rule by ID, code and title).
    """

    rule_id: str
    code: str
    title: str
    arguments: tuple[ArgumentCompletion, ...] = field(default=(), compare=False)

    @property
    def words(self) -> tuple[str, ...]:
        """
            Words that select the rule, code first.

            Returns
            ----------
            tuple[str, ...]
                The code and the qualified ID (only the ID when the rule has no code).
        """
        return (self.rule_id,) if self.code == self.rule_id else (self.code, self.rule_id)


def _read_ini(path: Path) -> configparser.ConfigParser | None:
    """
        Read an INI file without the configuration code (completion scripts are generated by `--completion`, which
        must stay light).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        configparser.ConfigParser | None
            The parsed file, or None when it cannot be read.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, UnicodeDecodeError, configparser.Error):
        return None
    return parser


def _set_folders() -> list[Path]:
    """
        Folders of the built-in rulesets (`sources/rules/sets/<set>/`).

        Returns
        ----------
        list[Path]
            The folders that hold a ruleset file, sorted by name.
    """
    if not BUILTIN_RULESETS_DIRECTORY.is_dir():
        return []
    return sorted(path for path in BUILTIN_RULESETS_DIRECTORY.iterdir() if (path / RULESET_FILE_NAME).is_file() and SAFE_WORD_PATTERN.fullmatch(path.name))


def ruleset_rows(folders: list[Path]) -> list[tuple[str, str, str]]:
    """
        Rulesets of a list of set folders, from their `ruleset.ini`: name, language and title.

        Parameters
        ----------
        folders : list[Path]
            Set folders (`<sets>/<set>/`).

        Returns
        ----------
        list[tuple[str, str, str]]
            (name, language, title) triples, in folder order; unreadable sets are skipped.
    """
    rows: list[tuple[str, str, str]] = []
    for folder in folders:
        parser: configparser.ConfigParser | None = _read_ini(folder / RULESET_FILE_NAME)
        if parser is None or not SAFE_WORD_PATTERN.fullmatch(folder.name):
            continue
        language: str = parser.get("ruleset", "language", fallback="").strip()
        title: str = parser.get("ruleset", "title", fallback="").strip().replace("\t", " ").replace("\n", " ")
        if SAFE_WORD_PATTERN.fullmatch(language):
            rows.append((folder.name, language, title or folder.name))
    return rows


def ruleset_candidates(rows: Iterable[tuple[str, str, str]]) -> list[tuple[tuple[str, ...], str, str]]:
    """
        Completion words of each ruleset (plan 36, POLISH-05): the bare name and `<language>=<name>` for a name only
        one language has, `<language>=<name>` alone for a name several languages share (`google`), so that the shells
        list one candidate per language instead of merging them under the bare name.

        Parameters
        ----------
        rows : Iterable[tuple[str, str, str]]
            (name, language, title) of each ruleset.

        Returns
        ----------
        list[tuple[tuple[str, ...], str, str]]
            (words, language, title) of each ruleset, in the order of `rows`.
    """
    listed: list[tuple[str, str, str]] = list(rows)
    shared: Counter[str] = Counter(name for name, _, _ in listed)
    return [((f"{_safe(language)}={name}",) if shared[name] > 1 else (_safe(name), f"{_safe(language)}={name}"), language, title)
            for name, language, title in listed]


def builtin_ruleset_rows() -> list[tuple[str, str, str]]:
    """
        Built-in rulesets, from their `ruleset.ini`: name, language and title.

        Returns
        ----------
        list[tuple[str, str, str]]
            (name, language, title) triples, sorted by name; unreadable sets are skipped.
    """
    return ruleset_rows(_set_folders())


def code_prefixes(folders: list[Path]) -> list[str]:
    """
        Code prefixes of a list of set folders, from their `ruleset.ini` (`C-`, `CGNU-`, `CLINUX-`).

        Parameters
        ----------
        folders : list[Path]
            Set folders.

        Returns
        ----------
        list[str]
            The prefixes, sorted and unique (two sets of different languages may share one); unreadable or unsafe
            ones are skipped.
    """
    prefixes: list[str] = []
    for folder in folders:
        parser: configparser.ConfigParser | None = _read_ini(folder / RULESET_FILE_NAME)
        if parser is None:
            continue
        prefix: str = parser.get("ruleset", "code_prefix", fallback="").strip()
        if prefix and SAFE_WORD_PATTERN.fullmatch(prefix):
            prefixes.append(prefix)
    return sorted(set(prefixes))


def builtin_code_prefixes() -> list[str]:
    """
        Code prefixes of the built-in rulesets, from their `ruleset.ini` (`C-`, `CGNU-`, `CLINUX-`).

        Returns
        ----------
        list[str]
            The prefixes, sorted and unique; unreadable or unsafe ones are skipped.
    """
    return code_prefixes(_set_folders())


def _number(text: str) -> str:
    """
        Render a bound read from a rule file (`1`, `0.5`).

        Parameters
        ----------
        text : str
            The bound as written.

        Returns
        ----------
        str
            The bound without a useless `.0`, or "" when it is not a number.
    """
    try:
        return f"{float(text):g}"
    except ValueError:
        return ""


def argument_requirement(kind: ArgumentType, minimum: str = "", maximum: str = "", choices: tuple[str, ...] = (), item: ArgumentType | None = None) -> str:
    """
        Requirement of a rule argument value, from its type, bounds and choices (`integer >= 1`, `number, 0 to 1`,
        `comma-separated list of integer >= 0`).

        Parameters
        ----------
        kind : ArgumentType
            Type of the argument.
        minimum : str
            Smallest value as written in the rule file, or "".
        maximum : str
            Largest value as written in the rule file, or "".
        choices : tuple[str, ...]
            Choices of an enum (or of the items of a list).
        item : ArgumentType | None
            Type of the items of a list.

        Returns
        ----------
        str
            The requirement.
    """
    if kind is ArgumentType.LIST:
        return f"{ARGUMENT_TYPE_REQUIREMENTS[kind]} of {argument_requirement(item or ArgumentType.STR, minimum, maximum, choices)}"
    text: str = ARGUMENT_TYPE_REQUIREMENTS.get(kind, kind.value)
    low, high = _number(minimum), _number(maximum)
    if kind in (ArgumentType.INT, ArgumentType.FLOAT):
        if low and high:
            return f"{text}, {low} to {high}"
        if low or high:
            return f"{text} {'>=' if low else '<='} {low or high}"
    if kind is ArgumentType.ENUM and choices:
        return "one of " + ", ".join(choices)
    return text


def rule_arguments(parser: configparser.ConfigParser) -> tuple[ArgumentCompletion, ...]:
    """
        Arguments of a rule file (`[argument:<name>]` sections): name, offered values and requirement. Unsafe names
        and choices are skipped (they would reach the scripts).

        Parameters
        ----------
        parser : configparser.ConfigParser
            The parsed rule file.

        Returns
        ----------
        tuple[ArgumentCompletion, ...]
            The arguments, in file order.
    """
    arguments: list[ArgumentCompletion] = []
    for section in parser.sections():
        if not section.startswith("argument:") or not SAFE_WORD_PATTERN.fullmatch(name := section[len("argument:"):]):
            continue
        try:
            kind: ArgumentType = ArgumentType(parser.get(section, "type", fallback="").strip())
            item: ArgumentType | None = ArgumentType(parser.get(section, "item_type").strip()) if parser.has_option(section, "item_type") else None
        except ValueError:
            continue
        raw: str = parser.get(section, "choices", fallback="")
        choices: tuple[str, ...] = tuple(word.strip() for word in re.split(r"[,\n]", raw) if word.strip())
        if not all(SAFE_WORD_PATTERN.fullmatch(choice) for choice in choices):
            continue
        offered: tuple[str, ...] = choices if kind is ArgumentType.ENUM else ("true", "false") if kind is ArgumentType.BOOL else ()
        minimum: str = parser.get(section, "min", fallback="").strip()
        maximum: str = parser.get(section, "max", fallback="").strip()
        arguments.append(ArgumentCompletion(name, offered, argument_requirement(kind, minimum, maximum, choices, item)))
    return tuple(arguments)


def set_rules(package: str, folders: list[Path], offered: set[str] | None = None) -> tuple[RuleCompletion, ...]:
    """
        Rules of a list of set folders of one package, from the rule files: qualified ID, code and title, by set
        then by code in natural order (rules without a code last). A code is offered once: a later rule that shares
        it (another language, or a code already in `offered`) gets its qualified ID as code. No Python code of the
        package is imported (plan 18, section 11.9).

        Parameters
        ----------
        package : str
            Package of the sets (`jccs`, or the addon name).
        folders : list[Path]
            Set folders (`<sets>/<set>/`), each holding `<category>/<rule>.ini` files.
        offered : set[str] | None
            Codes already offered by the rules listed before these ones; updated in place.

        Returns
        ----------
        tuple[RuleCompletion, ...]
            The rules.
    """
    if not SAFE_WORD_PATTERN.fullmatch(package):
        return ()
    rules: list[tuple[tuple[object, ...], RuleCompletion]] = []
    for folder in folders:
        if not SAFE_WORD_PATTERN.fullmatch(folder.name):
            continue
        for path in sorted(folder.glob("*/*.ini")):
            if not (SAFE_WORD_PATTERN.fullmatch(path.parent.name) and SAFE_WORD_PATTERN.fullmatch(path.stem)):
                continue
            parser: configparser.ConfigParser | None = _read_ini(path)
            if parser is None:
                continue
            rule_id: str = f"{package}:{folder.name}/{path.parent.name}/{path.stem}"
            code: str = parser.get("rule", "code", fallback="").strip() or parser.get("epitech", "ref", fallback="").strip() or rule_id
            title: str = parser.get("rule", "title", fallback="").strip().replace("\t", " ").replace("\n", " ")
            if not SAFE_WORD_PATTERN.fullmatch(code):
                code = rule_id
            match: re.Match[str] | None = re.fullmatch(r"([A-Za-z-]*?)(\d+)", code)
            order: tuple[object, ...] = (folder.name, 1, code, 0) if match is None else (folder.name, 0, match.group(1), int(match.group(2)))
            rules.append((order, RuleCompletion(rule_id, code, title, rule_arguments(parser))))
    seen: set[str] = offered if offered is not None else set()
    details: list[RuleCompletion] = []
    for _, rule in sorted(rules, key=lambda item: item[0]):
        details.append(rule if rule.code not in seen else replace(rule, code=rule.rule_id))
        seen.add(rule.code)
    return tuple(details)


def builtin_rule_details() -> tuple[RuleCompletion, ...]:
    """
        Rules of every built-in set, from the rule files: qualified ID, code and title, by set then by code in
        natural order (rules without a code last). A code is offered once: a later rule that shares it (another
        language) gets its qualified ID as code.

        Returns
        ----------
        tuple[RuleCompletion, ...]
            The rules.
    """
    return set_rules(BUILTIN_PACKAGE, _set_folders())


def rule_groups(rules: tuple[RuleCompletion, ...]) -> list[tuple[str, int]]:
    """
        Group selectors of rules: `<package>:<set>/<category>`, with their number of rules.

        Parameters
        ----------
        rules : tuple[RuleCompletion, ...]
            The rules.

        Returns
        ----------
        list[tuple[str, int]]
            (selector, count) pairs, sorted.
    """
    counts: dict[str, int] = {}
    for rule in rules:
        group: str = rule.rule_id.rpartition("/")[0]
        counts[group] = counts.get(group, 0) + 1
    return sorted(counts.items())


def builtin_rule_groups() -> list[tuple[str, int]]:
    """
        Group selectors of the built-in rules: `<package>:<set>/<category>`, with their number of rules.

        Returns
        ----------
        list[tuple[str, int]]
            (selector, count) pairs, sorted.
    """
    return rule_groups(builtin_rule_details())


def rule_categories(rules: tuple[RuleCompletion, ...]) -> dict[str, int]:
    """
        Categories of rules (every set), with their number of rules, for `rule --create` and `--category`.

        Parameters
        ----------
        rules : tuple[RuleCompletion, ...]
            The rules.

        Returns
        ----------
        dict[str, int]
            Number of rules by category, sorted by category.
    """
    counts: dict[str, int] = {}
    for rule in rules:
        category: str = rule.rule_id.split("/")[1]
        counts[category] = counts.get(category, 0) + 1
    return dict(sorted(counts.items()))


def builtin_categories() -> dict[str, int]:
    """
        Categories of the built-in rules (every set), with their number of rules, for `rule --create`.

        Returns
        ----------
        dict[str, int]
            Number of rules by category, sorted by category.
    """
    return rule_categories(builtin_rule_details())


def builtin_explain_codes() -> tuple[tuple[str, str], ...]:
    """
        Codes `jccs explain` completes: the code of every rule of every built-in set (the qualified ID when it has
        none) with its title, then the internal codes.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (code, title) pairs.
    """
    from sources.explain.internal import INTERNAL_CODES

    return tuple((rule.code, rule.title) for rule in builtin_rule_details()) + tuple((code, entry.title) for code, entry in INTERNAL_CODES.items())


def completion_rules(addons: "CompletionAddons") -> tuple[RuleCompletion, ...]:
    """
        Rules a script completes: those of the built-in sets, then those of the installed addons (plan 18, section
        11.9). Without addon, exactly `builtin_rule_details()`, so that vanilla scripts do not change (ADD-13).

        Parameters
        ----------
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        tuple[RuleCompletion, ...]
            The rules; an addon code already offered by a built-in rule is offered as the qualified ID.
    """
    builtin: tuple[RuleCompletion, ...] = builtin_rule_details()
    if not addons.rules:
        return builtin
    offered: set[str] = {rule.code for rule in builtin}
    extra: list[RuleCompletion] = []
    for rule in addons.rules:
        extra.append(rule if rule.code not in offered else replace(rule, code=rule.rule_id))
        offered.add(rule.code)
    return (*builtin, *extra)


def jartest_groups(root: Path = INSTALL_ROOT) -> tuple[str, ...]:
    """
        Groups of the development JarTest suite `jccs test` runs (`jartest/<GROUP>/...`), read from the file names of
        `tests/JT/` without importing them; none when this installation has no `tests/` (a wheel) or no JarTest.

        Parameters
        ----------
        root : Path
            JCCS installation root.

        Returns
        ----------
        tuple[str, ...]
            The group names (`APPLICATION`, `Constants`), sorted.
    """
    if not (root / "tests" / "__main__.py").is_file() or importlib.util.find_spec("jarbin_toolkit_jartest") is None:
        return ()
    names: set[str] = {path.stem.removeprefix("JT_").removeprefix("JCCS_") for path in (root / "tests" / "JT").glob("JT_*.py")}
    return tuple(sorted(name for name in names if SAFE_WORD_PATTERN.fullmatch(name)))


def release_method(root: Path = INSTALL_ROOT, build_file: Path = BUILD_INFO_FILE) -> str:
    """
        Release source `jccs update` uses for this installation, read without the update code: the tags of the remote
        for a git checkout, the GitHub releases for a standalone binary (`build_info.json` source `github-release`),
        else PyPI.

        Parameters
        ----------
        root : Path
            JCCS installation root.
        build_file : Path
            build_info.json location.

        Returns
        ----------
        str
            RELEASES_GIT, RELEASES_GITHUB or RELEASES_PYPI.
    """
    if (root / ".git").exists():
        return RELEASES_GIT
    try:
        source: object = json.loads(build_file.read_text(encoding="utf-8")).get("source")
    except (OSError, ValueError, AttributeError):
        source = None
    return RELEASES_GITHUB if source in (METHOD_RELEASE, METHOD_ARCHIVE) else RELEASES_PYPI


def _release_functions(method: str, fish: bool) -> list[str]:
    """
        Functions fetching the release versions of `update --pin` for one release source: the download function
        (curl, else wget, 2 s at most), the fetch pipeline, and the cache of 10 minutes in
        `${XDG_CACHE_HOME:-~/.cache}/jccs/releases-<source>` (a failure is remembered for one minute).

        Parameters
        ----------
        method : str
            Release source (`release_method`).
        fish : bool
            Whether the functions are written for fish (else bash and zsh).

        Returns
        ----------
        list[str]
            Script lines.
    """
    pipeline: str = RELEASE_PIPELINES[method].replace("__ROOT__", (_fish_quote if fish else _sh_quote)(str(INSTALL_ROOT)))
    template: str = FISH_RELEASE_FUNCTIONS if fish else RELEASE_ROWS_FUNCTION
    if method in RELEASE_URLS:
        variable, default, path = RELEASE_URLS[method]
        url: str = (f"    set -l url {_fish_quote(default)}\n    set -q {variable}; and test -n \"${variable}\"; and set url ${variable}\n    set url \"$url\"{_fish_quote(path)}"
                    if fish else f"    local url=\"${{{variable}:-{default}}}\"{_sh_quote(path)}")
    else:
        url = "    command -v timeout >/dev/null 2>&1; or return 1" if fish else "    command -v timeout >/dev/null 2>&1 || return 1"
    text: str = (template.replace("__URL__", url).replace("__PIPELINE__", pipeline.replace("__DOWNLOAD__", "__jccs_download" if fish else "_jccs_download"))
                 .replace("__CACHE__", f"releases-{method}"))
    return text.strip("\n").split("\n")


def value_suggestions(value_id: str, addons: CompletionAddons = NO_ADDONS) -> tuple[tuple[str, str], ...]:
    """
        Fixed suggestions of a free value, written in the script: VALUE_SUGGESTIONS, the test groups of
        `test --filter` and the test groups of the embedded addons for `addons --filter`.

        Parameters
        ----------
        value_id : str
            Value ID (`watch.interval`).
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (value, description) pairs, in display order.
    """
    if value_id == TEST_FILTER_VALUE:
        jartest: tuple[str, ...] = jartest_groups()
        return (
            (SELFTEST_SUITE, "every self-test"),
            *((f"{SELFTEST_SUITE}/{group}", "self-test group") for group in SELFTEST_FILTER_GROUPS),
            *(((JARTEST_SUITE, "every development test"),) if jartest else ()),
            *((f"{JARTEST_SUITE}/{group}", "JarTest group") for group in jartest),
        )
    if value_id == ADDON_FILTER_VALUE:
        return tuple(
            row for name in addons.names
            for row in ((f"{ADDON_TEST_SUITE}/{name}", "every test of the addon"), *((f"{ADDON_TEST_SUITE}/{name}/{group}", "test group") for group in ADDON_TEST_GROUPS))
        )
    return VALUE_SUGGESTIONS.get(value_id, ())


def value_groups(commands: tuple[CommandCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> list[tuple[tuple[str, ...], str, str, tuple[tuple[str, str], ...]]]:
    """
        Free values of every flag, grouped when they share their requirement, source and suggestions (one `case`
        branch each).

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        list[tuple[tuple[str, ...], str, str, tuple[tuple[str, str], ...]]]
            (value IDs, requirement, source or "", suggestions) groups, in flag order.
    """
    groups: dict[tuple[str, str, tuple[tuple[str, str], ...]], list[str]] = {}
    for command in commands:
        for flag in command.flags:
            for kind, requirement in zip(flag.kinds, flag.requirements):
                if not kind.startswith(KIND_VALUES_PREFIX):
                    continue
                value_id: str = kind[len(KIND_VALUES_PREFIX):]
                ids: list[str] = groups.setdefault((requirement, VALUE_SOURCES.get(value_id, ""), value_suggestions(value_id, addons)), [])
                if value_id not in ids:
                    ids.append(value_id)
    return [(tuple(ids), requirement, source, suggestions) for (requirement, source, suggestions), ids in groups.items()]


def rule_argument_groups(rules: tuple[RuleCompletion, ...]) -> list[tuple[tuple[str, ...], tuple[ArgumentCompletion, ...]]]:
    """
        Arguments of the rules that have some, grouped by identical argument lists (one `case` branch each, which keeps
        the scripts small).

        Parameters
        ----------
        rules : tuple[RuleCompletion, ...]
            The rules.

        Returns
        ----------
        list[tuple[tuple[str, ...], tuple[ArgumentCompletion, ...]]]
            (words selecting the rules, arguments) pairs, in rule order.
    """
    groups: dict[tuple[ArgumentCompletion, ...], list[str]] = {}
    for rule in rules:
        if rule.arguments:
            groups.setdefault(rule.arguments, []).extend(_safe(word) for word in rule.words)
    return [(tuple(words), arguments) for arguments, words in groups.items()]


def _argument_row(argument: ArgumentCompletion) -> str:
    """
        Unquoted description row of a rule argument: "name<TAB><choices><TAB>requirement".

        Parameters
        ----------
        argument : ArgumentCompletion
            The argument.

        Returns
        ----------
        str
            The row (the hint is empty without choices).
    """
    hint: str = "<" + "|".join(argument.choices) + ">" if argument.choices else ""
    return ROW_SEPARATOR.join((argument.name, hint, argument.requirement))


def _plural(count: int) -> str:
    """
        `<n> rule` or `<n> rules`.

        Parameters
        ----------
        count : int
            Number of rules.

        Returns
        ----------
        str
            The text.
    """
    return f"{count} rule{'s' if count != 1 else ''}"


def _row(words: str, hint: str, description: str) -> str:
    """
        Description row read by the bash and zsh scripts: "words<TAB>hint<TAB>description", quoted.

        Parameters
        ----------
        words : str
            Candidates of the row, separated by spaces (aliases of one flag).
        hint : str
            Text shown after the words (flag values), or "".
        description : str
            One-line description.

        Returns
        ----------
        str
            The quoted row.
    """
    clean: str = description.replace(ROW_SEPARATOR, " ").replace("\n", " ")
    return _sh_quote(ROW_SEPARATOR.join((words, hint, clean)))


def _sh_quote(text: str) -> str:
    """
        Quote a text for POSIX shells (single quotes).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The quoted text.
    """
    return "'" + text.replace("'", "'\\''") + "'"


def _flag_cases(commands: tuple[CommandCompletion, ...]) -> list[str]:
    """
        `case` branches mapping "command token" to the value kinds of the flag (prefixed by "+" when variadic).

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.

        Returns
        ----------
        list[str]
            The branches (shared by the bash and zsh scripts).
    """
    branches: list[str] = []
    for command in commands:
        for flag in command.flags:
            if not flag.kinds:
                continue
            patterns: str = "|".join(f'"{command.name} {token}"' for token in flag.tokens)
            value: str = ("+" if flag.variadic else "") + " ".join(flag.kinds)
            branches.append(f"        {patterns}) printf '%s\\n' {_sh_quote(value)} ;;")
    return branches


def _ordered_groups(command: CommandCompletion) -> list[str]:
    """
        Flag groups of a command other than its own flags, in display order: the groups of reused commands, then the
        global flags.

        Parameters
        ----------
        command : CommandCompletion
            The command.

        Returns
        ----------
        list[str]
            The groups.
    """
    groups: set[str] = {flag.group for flag in command.flags if flag.group}
    return [*sorted(groups - {GLOBAL_FLAG_GROUP}), *([GLOBAL_FLAG_GROUP] if GLOBAL_FLAG_GROUP in groups else [])]


def _row_functions(prefix: str, commands: tuple[CommandCompletion, ...], rules: tuple[RuleCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> list[str]:
    """
        Functions printing the description rows of flags, subcommands, categories, rules, selectors, explain codes
        and rulesets (bash and zsh).

        Parameters
        ----------
        prefix : str
            Function name prefix.
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : tuple[RuleCompletion, ...]
            Rules of every built-in set, then of every installed addon (`completion_rules`).
        addons : CompletionAddons
            Installed addons (their rulesets follow the built-in ones).

        Returns
        ----------
        list[str]
            Script lines.
    """
    lines: list[str] = [f"{prefix}_flag_rows() {{", '    case "$1${2+:$2}" in']
    for command in commands:
        rows: str = " ".join(_row(" ".join(flag.tokens), flag.hint, flag.description) for flag in command.flags)
        lines.append(f"        {command.name}) printf '%s\\n' {rows} ;;")
        groups: list[str] = _ordered_groups(command)
        for group in ["", *groups] if groups else []:
            rows = " ".join(_row(" ".join(flag.tokens), flag.hint, flag.description) for flag in command.flags if flag.group == group)
            lines.append(f"        {command.name}:{group}) printf '%s\\n' {rows} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_flag_groups() {{", '    case "$1" in'])
    for command in commands:
        groups = _ordered_groups(command)
        if groups:
            lines.append(f"        {command.name}) printf '%s\\n' {_sh_quote(' '.join(groups))} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_subcommand_rows() {{", '    case "$1" in'])
    for command in commands:
        if command.subcommands:
            rows = " ".join(_row(name, "", text) for name, text in zip(command.subcommands, command.subcommand_descriptions))
            lines.append(f"        {command.name}) printf '%s\\n' {rows} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_category_rows() {{"])
    rows = " ".join(_row(_safe(category), "", _plural(count)) for category, count in rule_categories(rules).items())
    lines.extend([f"    printf '%s\\n' {rows}", "}", ""])
    rule_rows: str = " ".join(_row(" ".join(_safe(word) for word in rule.words), "", rule.title) for rule in rules)
    lines.extend([f"{prefix}_rule_rows() {{", f"    printf '%s\\n' {rule_rows}", f"    {prefix}_custom_rule_rows", "}", ""])
    group_rows: str = " ".join(_row(_safe(group), "", _plural(count)) for group, count in rule_groups(rules))
    lines.extend([f"{prefix}_selector_rows() {{", f"    {prefix}_rule_rows", f"    printf '%s\\n' {group_rows}", "}", ""])
    internal_rows: str = " ".join(_row(_safe(code), "", title) for code, title in builtin_explain_codes() if code.startswith(INTERNAL_CODE_PREFIX))
    lines.extend([f"{prefix}_code_rows() {{", f"    {prefix}_rule_rows", f"    printf '%s\\n' {internal_rows}", "}", ""])
    set_rows: str = " ".join(_row(" ".join(words), "", f"{language}: {title}") for words, language, title in ruleset_candidates((*builtin_ruleset_rows(), *addons.rulesets)))
    lines.extend([f"{prefix}_ruleset_rows() {{", f"    printf '%s\\n' {set_rows or chr(39) + chr(39)}", "}", ""])
    lines.extend([f"{prefix}_rule_arguments() {{", '    case "$1" in'])
    for words, arguments in rule_argument_groups(rules):
        patterns: str = "|".join(_sh_quote(word) for word in words)
        lines.append(f"        {patterns}) printf '%s\\n' {' '.join(_sh_quote(_argument_row(argument)) for argument in arguments)} ;;")
    lines.extend(["        *) ;;", "    esac", "}", ""])
    return lines


def _shared_functions(prefix: str, commands: tuple[CommandCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> list[str]:
    """
        Data functions shared by the bash and zsh scripts.

        Parameters
        ----------
        prefix : str
            Function name prefix.
        commands : tuple[CommandCompletion, ...]
            The commands.
        addons : CompletionAddons
            Installed addons (their presets follow the built-in ones).

        Returns
        ----------
        list[str]
            Script lines.
    """
    lines: list[str] = [
        f"{prefix}_flag_kinds() {{",
        '    case "$1 $2" in',
        *_flag_cases(commands),
        "        *) ;;",
        "    esac",
        "}",
        "",
        f"{prefix}_flags() {{",
        '    case "$1" in',
    ]
    for command in commands:
        tokens: str = " ".join(token for flag in command.flags for token in flag.tokens)
        lines.append(f"        {command.name}) printf '%s\\n' {_sh_quote(tokens)} ;;")
    lines.extend(["    esac", "}", "", f"{prefix}_subcommands() {{", '    case "$1" in'])
    for command in commands:
        if command.subcommands:
            lines.append(f"        {command.name}) printf '%s\\n' {_sh_quote(' '.join(command.subcommands))} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_operands() {{", '    case "$1" in'])
    for command in commands:
        if command.operands is not None:
            lines.append(f"        {command.name}) printf '%s\\n' {_sh_quote(command.operands)} ;;")
    lines.extend(["        *) ;;", "    esac", "}", ""])
    backup_rows: str = (
        BACKUP_ROWS_FUNCTION.replace("_jccs_", f"{prefix}_")
        .replace("__BACKUPS__", _safe(PROJECT_BACKUPS_DIRECTORY_NAME))
        .replace("__ORIGIN__", _safe(BACKUP_ORIGIN_FILE_NAME))
        .replace("__ALL__", _safe(ALL_BACKUPS))
    )
    lines.extend(backup_rows.strip("\n").split("\n"))
    lines.append("")
    builtin: list[tuple[str, str]] = builtin_preset_rows()
    preset_rows: str = (
        PRESET_ROWS_FUNCTION.replace("_jccs_", f"{prefix}_")
        .replace("__PRESETS__", _safe(GLOBAL_PRESETS_DIRECTORY_NAME))
        .replace("__BUILTIN__", ("printf '%s\\n' " + " ".join(_row(_safe(name), "", summary) for name, summary in (*builtin, *addons.presets))) if builtin or addons.presets else ":")
        .replace("__NAMES__", "|".join(name for name, _ in builtin) or "''")
        .replace("__NONE__", _safe(NO_PRESET))
    )
    lines.extend(preset_rows.strip("\n").split("\n"))
    lines.append("")
    lines.extend([f"{prefix}_values() {{", '    case "$1" in'])
    for ids, requirement, source, suggestions in value_groups(commands, addons):
        rows: str = " ".join(_row(value, "", description) for value, description in suggestions)
        lines.append(f"        {'|'.join(ids)}) {prefix}_value_rows \"$2\" {_sh_quote(requirement)} {_sh_quote(source)}{' ' + rows if rows else ''} ;;")
    lines.extend(["        *) printf '%s\\n' value ;;", "    esac", "}", ""])
    value_rows: str = (
        VALUE_ROWS_FUNCTION.replace("_jccs_", f"{prefix}_")
        .replace("__PROJECT__", _safe(PROJECT_DIRECTORY_NAME))
        .replace("__JOURNALS__", _safe(JOURNAL_DIRECTORY))
        .replace("__FAILED__", RELEASES_FAILED)
    )
    lines.extend(value_rows.strip("\n").split("\n"))
    lines.append("")
    lines.extend(line.replace("_jccs_", f"{prefix}_") for line in _release_functions(release_method(), fish=False))
    lines.append("")
    custom_rows: str = (
        CUSTOM_RULE_ROWS_FUNCTION.replace("_jccs_", f"{prefix}_")
        .replace("__BUILTIN_PREFIXES__", "|".join(f"{_safe(code_prefix)}*" for code_prefix in sorted({*builtin_code_prefixes(), *addons.code_prefixes})) or "''")
        .replace("__PACKAGE__", _safe(PROJECT_PACKAGE))
        .replace("__PROJECT__", _safe(PROJECT_DIRECTORY_NAME))
        .replace("__CONFIG__", _safe(CONFIG_FILE_NAME))
    )
    lines.extend(custom_rows.strip("\n").split("\n"))
    lines.append("")
    return lines


def builtin_preset_rows() -> list[tuple[str, str]]:
    """
        Name and first description line of each built-in preset, read without loading the configuration code
        (completion scripts are generated by `--completion`, which must stay light).

        Returns
        ----------
        list[tuple[str, str]]
            (name, summary) pairs, sorted by name; unreadable presets are skipped.
    """
    rows: list[tuple[str, str]] = []
    if not BUILTIN_PRESETS_DIRECTORY.is_dir():
        return rows
    for path in sorted(BUILTIN_PRESETS_DIRECTORY.glob(f"*{PRESET_FILE_SUFFIX}")):
        if not PRESET_NAME_PATTERN.fullmatch(path.stem):
            continue
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path, encoding="utf-8")
            summary: str = parser.get(PRESET_SECTION, "description", fallback="").strip().split("\n", 1)[0]
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        rows.append((path.stem, summary or "built-in preset"))
    return rows


# Rows of the presets of `init --preset` (bash and zsh): the built-in presets (written at generation time), the
# presets of the global directory (read at completion time; a name taken by a built-in preset is skipped), and `none`.
PRESET_ROWS_FUNCTION: str = r"""
_jccs_preset_rows() {
    local base entry name
    if [ -n "${ZSH_VERSION-}" ]; then setopt localoptions nullglob; fi
    __BUILTIN__
    base=${JCCS_GLOBAL_DIR:-${HOME-}/.JCCS-global}/__PRESETS__
    if [ -d "$base" ]; then
        for entry in "$base"/*.ini; do
            [ -f "$entry" ] || continue
            name=${entry##*/}
            name=${name%.ini}
            case "$name" in __NAMES__|*[!a-z0-9_-]*) continue ;; esac
            printf '%s\t\t%s\n' "$name" 'global preset'
        done
    fi
    printf '%s\t\t%s\n' __NONE__ 'the built-in defaults'
}
"""


# Rows of the custom rules of the project (bash and zsh), read at completion time, and only when the word being
# completed names a custom rule: it starts with `project:`, or with an upper-case code prefix that no built-in ruleset
# uses (`PRJ-`, or the `[rules] custom_prefix` of the project). The project is the nearest folder holding `.JCCS/`;
# its rules directory is `[paths] rules_dir` of its configuration (default `rules`). One row per rule file whose
# `[rule] id` matches its place: its code and its qualified ID, described by its title. `$current` is the word being
# completed, set by the front-end (`_jccs_offer`, `_jccs`).
CUSTOM_RULE_ROWS_FUNCTION: str = r"""
_jccs_custom_rule_rows() {
    local word=${current-} root dir line section key value file category name id code title
    case "$word" in
        __PACKAGE__:*) ;;
        __BUILTIN_PREFIXES__) return 0 ;;
        [A-Z]*) ;;
        *) return 0 ;;
    esac
    if [ -n "${ZSH_VERSION-}" ]; then setopt localoptions nullglob; fi
    root=$PWD
    while [ ! -d "$root/__PROJECT__" ]; do
        [ "$root" != / ] && [ -n "$root" ] || return 0
        root=${root%/*}
        [ -n "$root" ] || root=/
    done
    dir=rules
    if [ -r "$root/__PROJECT__/__CONFIG__" ]; then
        section=
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in
                \[*\]*) section=${line#\[}; section=${section%%\]*} ;;
                rules_dir*=*)
                    if [ "$section" = paths ]; then
                        value=${line#*=}
                        value=${value#"${value%%[! ]*}"}
                        value=${value%"${value##*[! ]}"}
                        [ -n "$value" ] && dir=$value
                    fi
                    ;;
            esac
        done < "$root/__PROJECT__/__CONFIG__"
    fi
    case "$dir" in /*) ;; *) dir=$root/__PROJECT__/$dir ;; esac
    [ -d "$dir" ] || return 0
    for file in "$dir"/*/*.ini; do
        [ -f "$file" ] || continue
        category=${file%/*}
        category=${category##*/}
        name=${file##*/}
        name=${name%.ini}
        id=
        code=
        title=
        section=
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in
                \[*\]*) section=${line#\[}; section=${section%%\]*}; [ "$section" = rule ] || break; continue ;;
            esac
            [ "$section" = rule ] || continue
            case "$line" in
                *=*) ;;
                *) continue ;;
            esac
            key=${line%%=*}
            key=${key%"${key##*[! ]}"}
            value=${line#*=}
            value=${value#"${value%%[! ]*}"}
            value=${value%"${value##*[! ]}"}
            case "$key" in
                id) id=$value ;;
                code) code=$value ;;
                title) title=$value ;;
            esac
        done < "$file"
        [ "$id" = "$category/$name" ] || continue
        case "$id$code" in *[!A-Za-z0-9_./:-]*) continue ;; esac
        if [ -n "$code" ]; then
            printf '%s %s\t\t%s\n' "$code" "__PACKAGE__:$id" "${title:-custom rule}"
        else
            printf '%s\t\t%s\n' "__PACKAGE__:$id" "${title:-custom rule}"
        fi
    done
}
"""


# Rows of a free value (bash and zsh): `_jccs_value_rows <mode> <requirement> <source> <row>...` prints the
# requirement when the mode is `message`, else the fixed rows then the candidates of the source, read at completion
# time with shell commands only: `cpus` (`auto`, then 1 to the number of CPUs, also shown in the requirement),
# `journal` (the fix journals of the nearest project holding `.JCCS/`, newest first), `git-ref` (branches and tags)
# and `today` (today's date).
VALUE_ROWS_FUNCTION: str = r"""
_jccs_value_rows() {
    local mode=$1 message=$2 source=$3 count index root entry id ids=
    shift 3
    if [ "$source" = cpus ]; then
        count=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null)
        case "$count" in ''|*[!0-9]*|0) count=1 ;; esac
        if [ "$mode" = message ]; then
            if [ "$count" -eq 1 ]; then printf '%s (1 CPU)\n' "$message"; else printf '%s (%s CPUs)\n' "$message" "$count"; fi
            return 0
        fi
        printf 'auto\t\t%s\n' 'one worker per usable CPU'
        index=1
        while [ "$index" -le "$count" ]; do
            printf '%s\t\t\n' "$index"
            index=$((index + 1))
        done
        return 0
    fi
    if [ "$mode" = message ]; then
        if [ "$source" = release ] && ! _jccs_releases >/dev/null; then message="$message__FAILED__"; fi
        printf '%s\n' "$message"
        return 0
    fi
    if [ "$#" -gt 0 ]; then printf '%s\n' "$@"; fi
    case "$source" in
        release) _jccs_releases | while IFS= read -r id; do printf '%s\t\t%s\n' "$id" release; done ;;
        today) printf '%s\t\t%s\n' "$(date +%F)" today ;;
        git-ref)
            git for-each-ref --format='%(refname:short)%09%09branch' refs/heads 2>/dev/null
            git for-each-ref --format='%(refname:short)%09%09tag' refs/tags 2>/dev/null
            ;;
        journal)
            if [ -n "${ZSH_VERSION-}" ]; then setopt localoptions nullglob; fi
            root=$PWD
            while [ ! -d "$root/__PROJECT__" ]; do
                [ "$root" != / ] && [ -n "$root" ] || return 0
                root=${root%/*}
                [ -n "$root" ] || root=/
            done
            for entry in "$root/__PROJECT__/__JOURNALS__"/*; do
                [ -d "$entry" ] || continue
                id=${entry##*/}
                case "$id" in
                    [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
                    *) continue ;;
                esac
                ids="$id"$'\t\t'"${id:0:4}-${id:4:2}-${id:6:2} ${id:9:2}:${id:11:2}:${id:13:2} UTC"$'\n'"$ids"
            done
            printf '%s' "$ids"
            ;;
    esac
}

_jccs_rule_value() {
    local mode=$1 line hint text rest choice
    while IFS= read -r line; do
        case "$line" in "$3"$'\t'*) ;; *) continue ;; esac
        hint=${line#*$'\t'}
        text=${hint#*$'\t'}
        hint=${hint%%$'\t'*}
        if [ "$mode" = message ]; then printf '%s: %s\n' "$3" "$text"; return 0; fi
        rest=${hint#'<'}
        rest=${rest%'>'}
        while [ -n "$rest" ]; do
            choice=${rest%%'|'*}
            printf '%s\t\t\n' "$choice"
            [ "$rest" != "$choice" ] || break
            rest=${rest#*'|'}
        done
        return 0
    done < <(_jccs_rule_arguments "$2")
    if [ "$mode" = message ]; then printf '%s\n' 'value of the argument'; fi
}
"""


# Release versions of `update --pin` (bash and zsh), newest first: `_jccs_releases` prints the cached list when it is
# less than 10 minutes old, else fetches it (`_jccs_fetch_releases`: `__URL__` and `__PIPELINE__` come from
# RELEASE_URLS and RELEASE_PIPELINES) and caches it; it fails, printing nothing, when the list cannot be fetched, and
# remembers the failure for one minute so that the next Tab does not wait again. No error is ever printed.
RELEASE_ROWS_FUNCTION: str = r"""
_jccs_download() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 2 -- "$1" 2>/dev/null
    elif command -v wget >/dev/null 2>&1; then
        wget -q -T 2 -t 1 -O - -- "$1" 2>/dev/null
    else
        return 1
    fi
}

_jccs_fetch_releases() {
__URL__
    __PIPELINE__
}

_jccs_releases() {
    local dir=${XDG_CACHE_HOME:-${HOME-}/.cache}/jccs list
    local file=$dir/__CACHE__
    if [ -f "$file" ] && [ -n "$(find "$file" -mmin -10 2>/dev/null)" ]; then cat "$file"; return 0; fi
    if [ -f "$file.failed" ] && [ -n "$(find "$file.failed" -mmin -1 2>/dev/null)" ]; then return 1; fi
    list=$(_jccs_fetch_releases 2>/dev/null)
    if [ -z "$list" ]; then
        mkdir -p "$dir" 2>/dev/null && : > "$file.failed" 2>/dev/null
        return 1
    fi
    if mkdir -p "$dir" 2>/dev/null; then printf '%s\n' "$list" > "$file" 2>/dev/null; rm -f "$file.failed"; fi
    printf '%s\n' "$list"
}
"""


# Fish version of RELEASE_ROWS_FUNCTION.
FISH_RELEASE_FUNCTIONS: str = r"""
function __jccs_download
    if command -q curl
        curl -fsS --max-time 2 -- $argv[1] 2>/dev/null
    else if command -q wget
        wget -q -T 2 -t 1 -O - -- $argv[1] 2>/dev/null
    else
        return 1
    end
end

function __jccs_fetch_releases
__URL__
    __PIPELINE__
end

function __jccs_releases
    set -l dir $HOME/.cache/jccs
    set -q XDG_CACHE_HOME; and test -n "$XDG_CACHE_HOME"; and set dir $XDG_CACHE_HOME/jccs
    set -l file $dir/__CACHE__
    if test -f $file; and test -n "$(find $file -mmin -10 2>/dev/null)"
        cat $file
        return 0
    end
    if test -f $file.failed; and test -n "$(find $file.failed -mmin -1 2>/dev/null)"
        return 1
    end
    set -l list (__jccs_fetch_releases 2>/dev/null)
    if test (count $list) -eq 0
        mkdir -p $dir 2>/dev/null; and touch $file.failed 2>/dev/null
        return 1
    end
    if mkdir -p $dir 2>/dev/null
        printf '%s\n' $list >$file 2>/dev/null
        rm -f $file.failed
    end
    printf '%s\n' $list
end
"""


# Fish version of CUSTOM_RULE_ROWS_FUNCTION: the custom rules of the project, read only when the token being
# completed names one (`project:...`, or an upper-case code prefix no built-in ruleset uses).
FISH_CUSTOM_RULES_FUNCTION: str = r"""
function __jccs_custom_rules
    set -l word (commandline -ct)
    switch "$word"
        case '__PACKAGE__:*'
        case __BUILTIN_PREFIXES__
            return 0
        case '*'
            string match -qr '^[A-Z]' -- "$word"; or return 0
    end
    set -l root $PWD
    while not test -d "$root/__PROJECT__"
        test "$root" = /; and return 0
        set root (string replace -r '/[^/]*$' '' -- $root)
        test -n "$root"; or set root /
    end
    set -l dir rules
    if test -r "$root/__PROJECT__/__CONFIG__"
        set -l section
        for line in (cat "$root/__PROJECT__/__CONFIG__")
            if string match -qr '^\[.*\]' -- $line
                set section (string replace -r '^\[([^\]]*)\].*' '$1' -- $line)
            else if test "$section" = paths; and string match -qr '^rules_dir\s*=' -- $line
                set -l value (string trim -- (string replace -r '^[^=]*=' '' -- $line))
                test -n "$value"; and set dir $value
            end
        end
    end
    string match -q '/*' -- $dir; or set dir "$root/__PROJECT__/$dir"
    for file in $dir/*/*.ini
        test -f "$file"; or continue
        set -l category (basename (dirname $file))
        set -l name (basename $file .ini)
        set -l id
        set -l code
        set -l title
        set -l section
        for line in (cat $file)
            if string match -qr '^\[.*\]' -- $line
                set section (string replace -r '^\[([^\]]*)\].*' '$1' -- $line)
                test "$section" = rule; or break
                continue
            end
            test "$section" = rule; or continue
            string match -q '*=*' -- $line; or continue
            set -l key (string trim -- (string replace -r '=.*$' '' -- $line))
            set -l value (string trim -- (string replace -r '^[^=]*=' '' -- $line))
            switch $key
                case id
                    set id $value
                case code
                    set code $value
                case title
                    set title $value
            end
        end
        test "$id" = "$category/$name"; or continue
        string match -qr '^[A-Za-z0-9_./:-]*$' -- "$id$code"; or continue
        test -n "$title"; or set title 'custom rule'
        if test -n "$code"
            printf '%s\t%s\n' $code "$title"
            printf '%s\t%s\n' "__PACKAGE__:$id" "$code $title"
        else
            printf '%s\t%s\n' "__PACKAGE__:$id" "$title"
        end
    end
end
"""


# Fish helpers of the free values and of the rule arguments: `__jccs_after <distance> <token>...` tells whether the
# word <distance> words before the cursor is one of the tokens (the second and third values of `-S`),
# `__jccs_value_source` prints the candidates read at completion time (see VALUE_ROWS_FUNCTION), and
# `__jccs_rule_arguments` / `__jccs_rule_values` read the arguments of the rule typed before (`__jccs_rule_argument_data`).
FISH_VALUE_FUNCTIONS: str = r"""
function __jccs_after
    set -l tokens (commandline -opc)
    test (count $tokens) -ge $argv[1]; or return 1
    set -l index -$argv[1]
    contains -- $tokens[$index] $argv[2..-1]
end

function __jccs_value_source
    switch $argv[1]
        case cpus
            set -l count (nproc 2>/dev/null; or getconf _NPROCESSORS_ONLN 2>/dev/null)
            string match -qr '^[1-9][0-9]*$' -- "$count"; or set count 1
            printf '%s\t%s\n' auto "one worker per usable CPU ($count CPUs)"
            for index in (seq $count)
                printf '%s\n' $index
            end
        case today
            printf '%s\t%s\n' (date +%F) today
        case release
            for release in (__jccs_releases)
                printf '%s\t%s\n' $release release
            end
        case git-ref
            git for-each-ref --format='%(refname:short)%09branch' refs/heads 2>/dev/null
            git for-each-ref --format='%(refname:short)%09tag' refs/tags 2>/dev/null
        case journal
            set -l root $PWD
            while not test -d "$root/__PROJECT__"
                test "$root" = /; and return 0
                set root (string replace -r '/[^/]*$' '' -- $root)
                test -n "$root"; or set root /
            end
            set -l entries $root/__PROJECT__/__JOURNALS__/*/
            test (count $entries) -gt 0; or return 0
            for entry in $entries[-1..1]
                set -l id (basename $entry)
                string match -qr '^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}$' -- $id; or continue
                printf '%s\t%s\n' $id (string replace -r '^(....)(..)(..)T(..)(..)(..)Z-.*$' '$1-$2-$3 $4:$5:$6 UTC' -- $id)
            end
    end
    return 0
end

function __jccs_rule_arguments
    set -l tokens (commandline -opc)
    for line in (__jccs_rule_argument_data $tokens[-1])
        set -l fields (string split \t -- $line)
        printf '%s\t%s\n' $fields[1] $fields[3]
    end
end

function __jccs_rule_values
    set -l tokens (commandline -opc)
    for line in (__jccs_rule_argument_data $tokens[-2])
        set -l fields (string split \t -- $line)
        test "$fields[1]" = "$tokens[-1]"; or continue
        set -l choices (string trim -c '<>' -- $fields[2])
        test -n "$choices"; and printf '%s\n' (string split '|' -- $choices)
        return 0
    end
end
"""


# Rows of the projects saved by `--clean-all` (bash and zsh): the folder name of each project, or its full backup key
# when two projects share that name, described by its root and its number of backups; `all` is added when the first
# argument is "all". Read from the global directory at completion time; names with blanks cannot be offered.
BACKUP_ROWS_FUNCTION: str = r"""
_jccs_backup_rows() {
    local base entry key name names= word stamp latest origin count unit
    if [ -n "${ZSH_VERSION-}" ]; then setopt localoptions nullglob; fi
    base=${JCCS_GLOBAL_DIR:-${HOME-}/.JCCS-global}/__BACKUPS__
    if [ -d "$base" ]; then
        for entry in "$base"/*; do
            [ -d "$entry" ] || continue
            key=${entry##*/}
            names="$names ${key%-*} "
        done
        for entry in "$base"/*; do
            [ -d "$entry" ] || continue
            key=${entry##*/}
            case "$key" in *[[:space:]]*) continue ;; esac
            name=${key%-*}
            case "${names#* $name }" in
                *" $name "*) word=$key ;;
                *) word=$name ;;
            esac
            count=0
            latest=
            for stamp in "$entry"/*; do
                [ -d "$stamp" ] || continue
                count=$((count + 1))
                latest=$stamp
            done
            [ "$count" -gt 0 ] || continue
            origin=
            if [ -r "$latest/__ORIGIN__" ]; then IFS= read -r origin < "$latest/__ORIGIN__"; fi
            unit=backups
            if [ "$count" -eq 1 ]; then unit=backup; fi
            printf '%s\t\t%s\n' "$word" "${origin:-$key}, $count $unit"
        done
    fi
    if [ "${1-}" = all ]; then printf '%s\t\t%s\n' __ALL__ 'every project'; fi
}
"""


# Parser shared by the bash and zsh scripts: it walks the words before the cursor, tracks the selected command and
# the flag whose values are being typed, and sets `_jccs_cmd`, `_jccs_kind` (kind of the value under the cursor, or
# empty), `_jccs_before` and `_jccs_before2` (the two words before the cursor: the rule and the argument of `-S`) and
# `_jccs_boundary` (1 when a variadic flag may take another group of values or be followed by a flag).
SHARED_PARSER: str = r"""
_jccs_parse() {
    local word kinds spec_count index variadic
    local -a spec
    local - 2>/dev/null
    _jccs_cmd=jccs
    _jccs_kind=
    _jccs_before=
    _jccs_before2=
    spec=()
    spec_count=0
    index=0
    variadic=0
    for word in "$@"; do
        _jccs_before2=$_jccs_before
        _jccs_before=$word
        if [ "$spec_count" -gt 0 ]; then
            case "$word" in
                -*)
                    if [ "$variadic" -eq 1 ]; then
                        spec_count=0
                    else
                        index=$((index + 1))
                        if [ "$index" -ge "$spec_count" ]; then spec_count=0; fi
                        continue
                    fi
                    ;;
                *)
                    index=$((index + 1))
                    if [ "$index" -ge "$spec_count" ]; then
                        if [ "$variadic" -eq 1 ]; then index=0; else spec_count=0; fi
                    fi
                    continue
                    ;;
            esac
        fi
        case "$word" in
            --) ;;
            -*=*) ;;
            -*)
                kinds=$(_jccs_flag_kinds "$_jccs_cmd" "$word")
                if [ -n "$kinds" ]; then
                    variadic=0
                    case "$kinds" in +*) variadic=1; kinds=${kinds#+} ;; esac
                    set -f
                    spec=($kinds)
                    set +f
                    spec_count=${#spec[@]}
                    index=0
                fi
                ;;
            *)
                if [ "$_jccs_cmd" = jccs ]; then
                    case " $(_jccs_subcommands jccs) " in
                        *" $word "*) _jccs_cmd=$word ;;
                    esac
                fi
                ;;
        esac
    done
    _jccs_boundary=0
    if [ "$spec_count" -gt 0 ] && [ "$variadic" -eq 1 ] && [ "$index" -eq 0 ]; then
        _jccs_boundary=1
    fi
    if [ "$spec_count" -gt 0 ]; then
        _jccs_kind=$(_jccs_spec_item "$index" $(printf '%s ' "${spec[@]}"))
    fi
}

_jccs_spec_item() {
    local position=$1
    shift
    local item
    for item in "$@"; do
        if [ "$position" -eq 0 ]; then printf '%s\n' "$item"; return; fi
        position=$((position - 1))
    done
}
"""


# Bash front-end: offers candidates; when several match, each one is shown on its own line with its aliases, values
# and description (bash has no native descriptions, so the rows are padded to the terminal width).
BASH_FRONTEND: str = r"""
_jccs_offer() {
    local current=$1 line names hint text first token left width=0 index columns=${COLUMNS:-80}
    local -a firsts lefts texts
    if [ "$columns" -le 0 ] 2>/dev/null; then columns=80; fi
    shift
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        names=${line%%$'\t'*}
        line=${line#*$'\t'}
        hint=${line%%$'\t'*}
        text=${line#*$'\t'}
        first=
        left=
        for token in $names; do
            case "$token" in
                "$current"*) if [ -z "$first" ]; then first=$token; continue; fi ;;
            esac
            left="$left, $token"
        done
        [ -n "$first" ] || continue
        left="$first$left"
        if [ -n "$hint" ]; then left="$left $hint"; fi
        firsts+=("$first")
        lefts+=("$left")
        texts+=("$text")
        if [ "${#left}" -gt "$width" ]; then width=${#left}; fi
    done < <("$@")
    COMPREPLY=()
    if [ "${#firsts[@]}" -le 1 ]; then
        COMPREPLY=("${firsts[@]}")
        return
    fi
    if [ "$width" -gt 40 ]; then width=40; fi
    compopt -o nosort 2>/dev/null
    for index in "${!firsts[@]}"; do
        if [ -n "${texts[index]}" ]; then
            printf -v line '%-*s  %s' "$width" "${lefts[index]}" "${texts[index]}"
        else
            line=${lefts[index]}
        fi
        printf -v line '%-*s' "$((columns - 1))" "${line:0:columns-1}"
        COMPREPLY+=("$line")
    done
}

_jccs_reply() {
    local word
    compopt -o nosort 2>/dev/null
    COMPREPLY=()
    while IFS= read -r word; do
        [ -n "$word" ] && COMPREPLY+=("$word")
    done < <(compgen -W "$1" -- "$2")
}

_jccs() {
    local current word strip index raw=${COMP_WORDS[COMP_CWORD]}
    local -a joined
    joined=()
    for (( index = 0; index <= COMP_CWORD; index++ )); do
        word=${COMP_WORDS[index]}
        if [ "${#joined[@]}" -gt 0 ] && { [ "$word" = : ] || [ "$word" = = ] || [ "${joined[${#joined[@]}-1]%[:=]}" != "${joined[${#joined[@]}-1]}" ]; }; then
            joined[${#joined[@]}-1]+=$word
        else
            joined+=("$word")
        fi
    done
    current=${joined[${#joined[@]}-1]}
    strip=${current%"$raw"}
    _jccs_complete "$current" "${joined[@]:1:${#joined[@]}-2}"
    if [ -n "$strip" ]; then
        for index in "${!COMPREPLY[@]}"; do COMPREPLY[index]=${COMPREPLY[index]#"$strip"}; done
    fi
}

_jccs_complete() {
    local current=$1 word
    shift
    _jccs_parse "$@"
    local kind=$_jccs_kind
    if [ "$_jccs_boundary" = 1 ] && [ "${current#-}" != "$current" ]; then kind=; fi
    if [ -z "$kind" ] && [ "${current#-}" = "$current" ]; then
        if [ -n "$(_jccs_subcommands "$_jccs_cmd")" ]; then
            _jccs_offer "$current" _jccs_subcommand_rows "$_jccs_cmd"
            return
        fi
        kind=$(_jccs_operands "$_jccs_cmd")
    fi
    case "$kind" in
        path)
            compopt -o filenames 2>/dev/null
            COMPREPLY=()
            while IFS= read -r word; do COMPREPLY+=("$word"); done < <(compgen -f -- "$current")
            ;;
        dir)
            compopt -o filenames 2>/dev/null
            COMPREPLY=()
            while IFS= read -r word; do COMPREPLY+=("$word"); done < <(compgen -d -- "$current")
            ;;
        command)
            COMPREPLY=()
            while IFS= read -r word; do COMPREPLY+=("$word"); done < <(compgen -c -- "$current" | sort -u)
            ;;
        enum:*) _jccs_reply "$(printf '%s' "${kind#enum:}" | tr '|' ' ')" "$current" ;;
        category) _jccs_offer "$current" _jccs_category_rows ;;
        backup) _jccs_offer "$current" _jccs_backup_rows ;;
        preset) _jccs_offer "$current" _jccs_preset_rows ;;
        code) _jccs_offer "$current" _jccs_code_rows ;;
        backup-or-all) _jccs_offer "$current" _jccs_backup_rows all ;;
        rule) _jccs_offer "$current" _jccs_rule_rows ;;
        selector) _jccs_offer "$current" _jccs_selector_rows ;;
        ruleset) _jccs_offer "$current" _jccs_ruleset_rows ;;
        values:*) _jccs_offer "$current" _jccs_values "${kind#values:}" rows ;;
        rule-argument) _jccs_offer "$current" _jccs_rule_arguments "$_jccs_before" ;;
        rule-value) _jccs_offer "$current" _jccs_rule_value rows "$_jccs_before2" "$_jccs_before" ;;
        text) COMPREPLY=() ;;
        *) _jccs_offer "$current" _jccs_flag_rows "$_jccs_cmd" ;;
    esac
}

complete -F _jccs jccs
"""

# Zsh front-end: every candidate goes through compsys with a tag, so the user's styles apply (format, list-colors,
# group-name, menu select). One line per flag: "-v, --version <x>   description"; only the first alias matching the typed prefix
# is a match (hidden aliases would show up, uncoloured, in menu selection).
ZSH_FRONTEND: str = r"""
_jccs_offer() {
    local tag=$1 label=$2 line names hint text left width=0 index ret=1 columns=${COLUMNS:-80}
    local -a rows firsts lefts texts matched expl display
    (( columns > 0 )) || columns=80
    shift 2
    rows=("${(@f)$("$@")}")
    for line in "${rows[@]}"; do
        [[ -n $line ]] || continue
        names=${line%%$'\t'*}
        line=${line#*$'\t'}
        hint=${line%%$'\t'*}
        text=${line#*$'\t'}
        matched=()
        compadd -O matched -- ${=names}
        (( $#matched )) || continue
        left=${(j:, :)${=names}}
        [[ -n $hint ]] && left+=" $hint"
        firsts+=("$matched[1]")
        lefts+=("$left")
        texts+=("$text")
        (( $#left > width )) && width=$#left
    done
    _description -V $tag expl $label
    for (( index = 1; index <= $#firsts; index++ )); do
        if [[ -n $texts[index] ]]; then
            left=$lefts[index]
            (( $#left < width )) && left=${(r:width:)left}
            display=("$left  $texts[index]")
        else
            display=("$lefts[index]")
        fi
        display[1]=${display[1][1,columns-6]}
        compadd "$expl[@]" -l -d display -- "$firsts[index]" && ret=0
    done
    return ret
}

_jccs_default_styles() {
    local context=':completion:*:*:jccs:*'
    local value
    zstyle -s "$context:descriptions" format value ||
        zstyle "$context:descriptions" format '%F{yellow}%B-- %d --%b%f'
    zstyle -s "$context" group-name value || zstyle "$context" group-name ''
    [[ -z $(zstyle -L "$context" list-colors) ]] || return 0
    [[ -n $(zstyle -L "$context:check-options" list-colors) ]] ||
        zstyle "$context:check-options" list-colors '=(#b)(-[^ ,]#)(, -[^ ]#|)( <[^ ]#|)( <[^ ]#|)*=0=1;36=1;36=33=33'
    [[ -n $(zstyle -L "$context:global-options" list-colors) ]] ||
        zstyle "$context:global-options" list-colors '=(#b)(-[^ ,]#)(, -[^ ]#|)( <[^ ]#|)( <[^ ]#|)*=0=1;36=1;36=33=33'
    [[ -n $(zstyle -L "$context:options" list-colors) ]] ||
        zstyle "$context:options" list-colors '=(#b)(-[^ ,]#)(, -[^ ]#|)( <[^ ]#|)( <[^ ]#|)*=0=1;36=1;36=33=33'
    [[ -n $(zstyle -L "$context:commands" list-colors) ]] ||
        zstyle "$context:commands" list-colors '=(#b)([^ ]#)*=0=1;32'
    [[ -n $(zstyle -L "$context:categories" list-colors) ]] ||
        zstyle "$context:categories" list-colors '=(#b)([^ ]#)*=0=1;34'
    [[ -n $(zstyle -L "$context:codes" list-colors) ]] ||
        zstyle "$context:codes" list-colors '=(#b)([^ ]#)*=0=1;35'
    [[ -n $(zstyle -L "$context:backups" list-colors) ]] ||
        zstyle "$context:backups" list-colors '=(#b)([^ ]#)*=0=1;34'
    [[ -n $(zstyle -L "$context:rules" list-colors) ]] ||
        zstyle "$context:rules" list-colors '=(#b)([^ ,]#)(, [^ ]#|)*=0=1;35=1;32'
    [[ -n $(zstyle -L "$context:arguments" list-colors) ]] ||
        zstyle "$context:arguments" list-colors '=(#b)([^ ]#)( <[^ ]#|)*=0=1;36=33'
    [[ -n $(zstyle -L "$context:rulesets" list-colors) ]] ||
        zstyle "$context:rulesets" list-colors '=(#b)([^ ,]#)*=0=1;34'
    [[ -n $(zstyle -L "$context:values" list-colors) ]] ||
        zstyle "$context:values" list-colors '=*=1;33'
}

_jccs() {
    setopt localoptions noshwordsplit
    local current=${words[CURRENT]} label
    local -a candidates expl
    _jccs_parse "${(@)words[2,CURRENT-1]}"
    local kind=$_jccs_kind
    if [[ $_jccs_boundary == 1 && $current == -* ]]; then kind=; fi
    if [[ -z $kind && $current != -* ]]; then
        if [[ -n $(_jccs_subcommands "$_jccs_cmd") ]]; then
            _jccs_offer commands command _jccs_subcommand_rows "$_jccs_cmd"
            return
        fi
        kind=$(_jccs_operands "$_jccs_cmd")
    fi
    case "$kind" in
        (path) _files ;;
        (dir) _files -/ ;;
        (command) _cmdstring ;;
        (enum:*) candidates=(${(s:|:)${kind#enum:}}); _wanted -V values expl value compadd -a candidates ;;
        (category) _jccs_offer categories category _jccs_category_rows ;;
        (backup) _jccs_offer backups project _jccs_backup_rows ;;
        (preset) _jccs_offer presets preset _jccs_preset_rows ;;
        (code) _jccs_offer codes code _jccs_code_rows ;;
        (backup-or-all) _jccs_offer backups project _jccs_backup_rows all ;;
        (rule) _jccs_offer rules rule _jccs_rule_rows ;;
        (selector) _jccs_offer rules selector _jccs_selector_rows ;;
        (ruleset) _jccs_offer rulesets ruleset _jccs_ruleset_rows ;;
        (values:*)
            label=$(_jccs_values "${kind#values:}" message)
            _jccs_offer values "$label" _jccs_values "${kind#values:}" rows || _message -e values "$label"
            ;;
        (rule-argument) _jccs_offer arguments 'argument of the rule' _jccs_rule_arguments "$_jccs_before" || _message -e values 'argument of the rule (none known)' ;;
        (rule-value)
            label=$(_jccs_rule_value message "$_jccs_before2" "$_jccs_before")
            _jccs_offer values "$label" _jccs_rule_value rows "$_jccs_before2" "$_jccs_before" || _message -e values "$label"
            ;;
        (text) _message -e values value ;;
        (*)
            local group groups=$(_jccs_flag_groups "$_jccs_cmd") ret=1
            if [[ -z $groups ]]; then
                _jccs_offer options options _jccs_flag_rows "$_jccs_cmd"
                return
            fi
            _jccs_offer options options _jccs_flag_rows "$_jccs_cmd" "" && ret=0
            for group in ${=groups}; do
                _jccs_offer "$group-options" "$group options" _jccs_flag_rows "$_jccs_cmd" "$group" && ret=0
            done
            return ret
            ;;
    esac
}

_jccs_default_styles
"""


def generate_bash(commands: tuple[CommandCompletion, ...], rules: tuple[RuleCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> str:
    """
        Bash completion script (bash 4+), installed with `source <(jccs --completion bash)`.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : tuple[RuleCompletion, ...]
            Rules of every built-in set, then of every installed addon.
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        str
            The script.
    """
    lines: list[str] = [
        "# bash completion for jccs (generated by `jccs --completion bash`; do not edit).",
        "# Install: add `source <(jccs --completion bash)` to ~/.bashrc.",
        *addons.header,
        "",
        *_shared_functions("_jccs", commands, addons),
        *_row_functions("_jccs", commands, rules, addons),
        SHARED_PARSER.strip("\n"),
        BASH_FRONTEND.rstrip("\n"),
        "",
    ]
    return "\n".join(lines)


def generate_zsh(commands: tuple[CommandCompletion, ...], rules: tuple[RuleCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> str:
    """
        Zsh completion script, saved as `_jccs` in a directory of $fpath or loaded with
        `source <(jccs --completion zsh)` after `compinit`. Styles set by the user win over the default colors.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : tuple[RuleCompletion, ...]
            Rules of every built-in set, then of every installed addon.
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        str
            The script.
    """
    lines: list[str] = [
        "#compdef jccs",
        "# zsh completion for jccs (generated by `jccs --completion zsh`; do not edit).",
        "# Install: save as _jccs in a directory of $fpath, or add `source <(jccs --completion zsh)` to ~/.zshrc after",
        "# `compinit`.",
        *addons.header,
        "",
        *_shared_functions("_jccs", commands, addons),
        *_row_functions("_jccs", commands, rules, addons),
        SHARED_PARSER.strip("\n").replace("    local - 2>/dev/null\n", "    setopt localoptions\n").replace("                    set -f\n", "").replace("                    set +f\n", "").replace("spec=($kinds)", "spec=(${=kinds})").replace(
            "_jccs_kind=$(_jccs_spec_item \"$index\" $(printf '%s ' \"${spec[@]}\"))",
            "_jccs_kind=${spec[$((index + 1))]}",
        ),
        ZSH_FRONTEND.rstrip("\n"),
        "",
        'if [[ $zsh_eval_context[-1] == loadautofunc ]]; then',
        '    _jccs "$@"',
        "else",
        "    compdef _jccs jccs",
        "fi",
        "",
    ]
    return "\n".join(lines)


def _fish_quote(text: str) -> str:
    """
        Quote a text for fish (single quotes; backslash and quote escaped).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The quoted text.
    """
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def generate_fish(commands: tuple[CommandCompletion, ...], rules: tuple[RuleCompletion, ...], addons: CompletionAddons = NO_ADDONS) -> str:
    """
        Fish completion script, installed with `jccs --completion fish > ~/.config/fish/completions/jccs.fish`.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : tuple[RuleCompletion, ...]
            Rules of every built-in set, then of every installed addon.
        addons : CompletionAddons
            Installed addons embedded in the script.

        Returns
        ----------
        str
            The script.
    """
    root: CommandCompletion = commands[0]
    subcommand_list: str = " ".join(root.subcommands)
    groups: list[tuple[tuple[str, ...], str, str, tuple[tuple[str, str], ...]]] = value_groups(commands, addons)
    offered: set[str] = {value_id for ids, _, source, suggestions in groups if source or suggestions for value_id in ids}
    rule_rows: list[str] = [f"{rule.code}\t{rule.title}" for rule in rules if rule.code != rule.rule_id]
    rule_rows.extend(f"{rule.rule_id}\t{rule.code + ' ' if rule.code != rule.rule_id else ''}{rule.title}" for rule in rules)
    lines: list[str] = [
        "# fish completion for jccs (generated by `jccs --completion fish`; do not edit).",
        "# Install: jccs --completion fish > ~/.config/fish/completions/jccs.fish",
        *addons.header,
        "",
        "complete -c jccs -e",
        "",
        "# Rules of every built-in set: codes, then qualified IDs; then the custom rules of the project.",
        "function __jccs_rules",
        "    printf '%s\\n' " + " ".join(_fish_quote(row) for row in rule_rows),
        "    __jccs_custom_rules",
        "end",
        "",
        *FISH_CUSTOM_RULES_FUNCTION.strip("\n").replace("__BUILTIN_PREFIXES__", " ".join(_fish_quote(f"{_safe(code_prefix)}*") for code_prefix in sorted({*builtin_code_prefixes(), *addons.code_prefixes})) or "''")
        .replace("__PACKAGE__", _safe(PROJECT_PACKAGE)).replace("__PROJECT__", _safe(PROJECT_DIRECTORY_NAME)).replace("__CONFIG__", _safe(CONFIG_FILE_NAME)).split("\n"),
        "",
        "# Selectors of check -R: the rules, then the <package>:<set>/<category> groups.",
        "function __jccs_selectors",
        "    __jccs_rules",
        "    printf '%s\\n' " + " ".join(_fish_quote(f"{group}\t{_plural(count)}") for group, count in rule_groups(rules)),
        "end",
        "",
        "function __jccs_categories",
        "    printf '%s\\n' " + " ".join(_fish_quote(f"{category}\t{_plural(count)}") for category, count in rule_categories(rules).items()),
        "end",
        "",
        "# Codes of explain: the rules, then the internal codes.",
        "function __jccs_codes",
        "    __jccs_rules",
        "    printf '%s\\n' " + " ".join(_fish_quote(f"{code}\t{title}") for code, title in builtin_explain_codes() if code.startswith(INTERNAL_CODE_PREFIX)),
        "end",
        "",
        "# Built-in rulesets, alone or as <language>=<set>.",
        "function __jccs_rulesets",
        *(f"    printf '%s\\n' " + " ".join(_fish_quote(f"{word}\t{language}: {title}") for word in words)
          for words, language, title in ruleset_candidates((*builtin_ruleset_rows(), *addons.rulesets))),
        "end",
        "",
        *FISH_VALUE_FUNCTIONS.strip("\n").replace("__PROJECT__", _safe(PROJECT_DIRECTORY_NAME)).replace("__JOURNALS__", _safe(JOURNAL_DIRECTORY)).split("\n"),
        "",
        *_release_functions(release_method(), fish=True),
        "",
        "# Arguments of the rules (name, <choices>, requirement), by code and qualified ID.",
        "function __jccs_rule_argument_data",
        "    switch $argv[1]",
        *(line for words, arguments in rule_argument_groups(rules)
          for line in (f"        case {' '.join(_fish_quote(word) for word in words)}", "            printf '%s\\n' " + " ".join(_fish_quote(_argument_row(argument)) for argument in arguments))),
        "    end",
        "end",
        "",
        "# Suggestions and candidates of the free values, by value ID.",
        "function __jccs_values",
        "    switch $argv[1]",
        *(line for ids, _, source, suggestions in groups if source or suggestions
          for line in (f"        case {' '.join(ids)}",
                       *((f"            printf '%s\\n' " + " ".join(_fish_quote(f"{value}\t{text}" if text else value) for value, text in suggestions),) if suggestions else ()),
                       *((f"            __jccs_value_source {source}",) if source else ()))),
        "    end",
        "end",
        "",
        "# Projects saved by --clean-all (folder name, or full key when two projects share it); 'all' with argument all.",
        "function __jccs_backups",
        "    set -l base $HOME/.JCCS-global",
        "    test -n \"$JCCS_GLOBAL_DIR\"; and set base $JCCS_GLOBAL_DIR",
        f"    set base $base/{PROJECT_BACKUPS_DIRECTORY_NAME}",
        "    if test -d $base",
        "        set -l names",
        "        for entry in $base/*/",
        "            set -a names (string replace -r -- '-[^-]*$' '' (basename $entry))",
        "        end",
        "        for entry in $base/*/",
        "            set -l key (basename $entry)",
        "            set -l word (string replace -r -- '-[^-]*$' '' $key)",
        "            test (count (string match -- $word $names)) -gt 1; and set word $key",
        "            set -l stamps $entry*/",
        "            test (count $stamps) -gt 0; or continue",
        f"            set -l origin (cat $stamps[-1]{BACKUP_ORIGIN_FILE_NAME} 2>/dev/null)",
        "            test -n \"$origin\"; or set origin $key",
        "            set -l unit backups",
        "            test (count $stamps) -eq 1; and set unit backup",
        "            printf '%s\\t%s\\n' $word \"$origin, \"(count $stamps)\" $unit\"",
        "        end",
        "    end",
        f"    test \"$argv[1]\" = all; and printf '%s\\t%s\\n' {ALL_BACKUPS} 'every project'",
        "    return 0",
        "end",
        "",
        "# Presets of init --preset: built-in ones, the ones of the global directory, and none.",
        "function __jccs_presets",
        *(f"    printf '%s\\n' {_fish_quote(f'{name}\t{summary}')}" for name, summary in (*builtin_preset_rows(), *addons.presets)),
        "    set -l base $HOME/.JCCS-global",
        "    test -n \"$JCCS_GLOBAL_DIR\"; and set base $JCCS_GLOBAL_DIR",
        f"    for entry in $base/{GLOBAL_PRESETS_DIRECTORY_NAME}/*.ini",
        "        set -l name (basename $entry .ini)",
        "        string match -qr -- '^[a-z0-9][a-z0-9_-]*$' $name; or continue",
        *([f"        contains -- $name {' '.join(name for name, _ in builtin_preset_rows())}; and continue"] if builtin_preset_rows() else []),
        "        printf '%s\\t%s\\n' $name 'global preset'",
        "    end",
        f"    printf '%s\\t%s\\n' {NO_PRESET} 'the built-in defaults'",
        "end",
        "",
    ]
    for command in commands:
        if command.name == root.name:
            condition: str = "__fish_use_subcommand"
        else:
            condition = f"__fish_seen_subcommand_from {command.name}"
            lines.append(f"complete -c jccs -f -n '__fish_use_subcommand' -a {command.name} -d {_fish_quote(command.description)}")
        later: list[str] = []
        for flag in command.flags:
            parts: list[str] = ["complete -c jccs", f"-n {_fish_quote(condition)}"]
            for token in flag.tokens:
                parts.append(f"-l {token[2:]}" if token.startswith("--") else f"-s {token[1:]}")
            first: str | None = flag.kinds[0] if flag.kinds else None
            if first is None or first == KIND_TEXT:
                parts.append("-f" if first is None else "-x")
            elif first == KIND_PATH:
                parts.append("-r -F")
            elif first == KIND_DIRECTORY:
                parts.append("-x -a '(__fish_complete_directories)'")
            elif first == KIND_COMMAND:
                parts.append("-x -a '(__fish_complete_command)'")
            elif first.startswith(KIND_ENUM_PREFIX):
                parts.append(f"-x -a {_fish_quote(' '.join(first[len(KIND_ENUM_PREFIX):].split('|')))}")
            elif first == KIND_CATEGORY:
                parts.append("-x -a '(__jccs_categories)'")
            elif first == KIND_BACKUP:
                parts.append("-x -a '(__jccs_backups)'")
            elif first == KIND_BACKUP_OR_ALL:
                parts.append("-x -a '(__jccs_backups all)'")
            elif first == KIND_PRESET:
                parts.append("-x -a '(__jccs_presets)'")
            elif first == KIND_RULE:
                parts.append("-x -a '(__jccs_rules)'")
            elif first == KIND_SELECTOR:
                parts.append("-x -a '(__jccs_selectors)'")
            elif first == KIND_RULESET:
                parts.append("-x -a '(__jccs_rulesets)'")
            elif first.startswith(KIND_VALUES_PREFIX):
                parts.append(f"-x -a '(__jccs_values {first[len(KIND_VALUES_PREFIX):]})'" if first[len(KIND_VALUES_PREFIX):] in offered else "-x")
            description: str = flag.description + (f" [{flag.requirements[0]}]" if first is not None and first.startswith(KIND_VALUES_PREFIX) else "")
            parts.append(f"-d {_fish_quote(description)}")
            lines.append(" ".join(parts))
            tokens: str = " ".join(flag.tokens)
            for index, kind in enumerate(flag.kinds[1:], start=2):
                later.append(f"__jccs_after {index} {tokens}")
                if kind == KIND_RULE_ARGUMENT:
                    lines.append(f"complete -c jccs -n {_fish_quote(f'{condition}; and __jccs_after {index} {tokens}')} -x -a '(__jccs_rule_arguments)'")
                elif kind == KIND_RULE_VALUE:
                    lines.append(f"complete -c jccs -n {_fish_quote(f'{condition}; and __jccs_after {index} {tokens}')} -x -a '(__jccs_rule_values)'")
        if command.name != root.name and command.operands == KIND_CODE:
            lines.append(f"complete -c jccs -f -n {_fish_quote(condition)} -a '(__jccs_codes)'")
        if command.name != root.name and command.operands == KIND_PATH:
            lines.append(f"complete -c jccs -n {_fish_quote(' '.join([condition, *(f'; and not {test}' for test in later)]).replace(' ;', ';'))} -F")
        if command.name != root.name and command.operands is not None and command.operands.startswith(KIND_ENUM_PREFIX):
            lines.append(f"complete -c jccs -f -n {_fish_quote(condition)} -a {_fish_quote(' '.join(command.operands[len(KIND_ENUM_PREFIX):].split('|')))}")
        lines.append("")
    lines.append(f"# Subcommands: {subcommand_list}")
    return "\n".join(lines) + "\n"


def generate_completion(root: CommandSpec, shell: Shell, addons: CompletionAddons = NO_ADDONS) -> str:
    """
        Completion script of a shell, generated from the command specifications, the rules of the built-in sets and
        the installed addons (names, languages, presets, rulesets, and the names, categories and codes of their rules;
        plan 18 section 11.9).

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.
        shell : Shell
            Target shell.
        addons : CompletionAddons
            Installed addons embedded in the script (`completion_addons`); none by default.

        Returns
        ----------
        str
            The script.
    """
    commands: tuple[CommandCompletion, ...] = collect_commands(root, addons)
    rules: tuple[RuleCompletion, ...] = completion_rules(addons)
    if shell is Shell.BASH:
        return generate_bash(commands, rules, addons)
    if shell is Shell.ZSH:
        return generate_zsh(commands, rules, addons)
    return generate_fish(commands, rules, addons)
