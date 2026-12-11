import configparser
import re
from dataclasses import dataclass, replace
from pathlib import Path

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.constants import (
    ALL_BACKUPS,
    BACKUP_ORIGIN_FILE_NAME,
    BUILTIN_PACKAGE,
    BUILTIN_PRESETS_DIRECTORY,
    BUILTIN_RULESETS_DIRECTORY,
    CONFIG_FILE_NAME,
    INTERNAL_CODE_PREFIX,
    GLOBAL_PRESETS_DIRECTORY_NAME,
    NO_PRESET,
    UI_THEME_NAMES,
    PRESET_FILE_SUFFIX,
    PRESET_NAME_PATTERN,
    PRESET_SECTION,
    PROJECT_BACKUPS_DIRECTORY_NAME,
    PROJECT_DIRECTORY_NAME,
    PROJECT_PACKAGE,
    RULESET_FILE_NAME,
    WATCH_SHARED_FLAGS,
)
from sources.enums import Shell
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
SHARED_FLAG_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {"watch": ("check", WATCH_SHARED_FLAGS)}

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

# Separator of the fields of a description row ("words<TAB>hint<TAB>description") in the bash and zsh scripts.
ROW_SEPARATOR: str = "\t"

# Command whose `--show` value and operand are addon names (plan 18, section 11.9).
ADDONS_COMMAND_NAME: str = "addons"

# Flags of the `addons` command whose values are addon names.
ADDON_NAME_FLAGS: frozenset[str] = frozenset({"show"})

# Start of the script line that lists the addons a completion script was generated with (plan 18, section 11.9).
ADDONS_HEADER: str = "# Addons: "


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
    """

    tokens: tuple[str, ...]
    description: str
    kinds: tuple[str, ...]
    variadic: bool
    hint: str = ""
    group: str = ""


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
            or RULESET_FLAG_KINDS.get(flag.name) or LANGUAGE_FLAG_KINDS.get(flag.name) or tuple(_value_kind(value) for value in flag.values)
        ),
        variadic=flag.variadic,
        hint=" ".join(_value_hint(value) for value in flag.values) + ("..." if flag.variadic and flag.values else ""),
    )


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
        flags: list[FlagCompletion] = [_addon_kinds(replace(_flag(flag), group=group if flag.name in shared else ""), command.name, flag.name, addons) for flag in command.flags]
        for ancestor in chain[:-1]:
            flags.extend(replace(_flag(flag), group=GLOBAL_FLAG_GROUP) for flag in ancestor.flags if flag.inherited and not command.find_flag(flag.tokens[0]))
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
    """

    rule_id: str
    code: str
    title: str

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
            rules.append((order, RuleCompletion(rule_id, code, title)))
    seen: set[str] = offered if offered is not None else set()
    details: list[RuleCompletion] = []
    for _, rule in sorted(rules, key=lambda item: item[0]):
        details.append(rule if rule.code not in seen else RuleCompletion(rule.rule_id, rule.rule_id, rule.title))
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
        extra.append(rule if rule.code not in offered else RuleCompletion(rule.rule_id, rule.rule_id, rule.title))
        offered.add(rule.code)
    return (*builtin, *extra)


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
    set_rows: str = " ".join(_row(f"{_safe(name)} {_safe(language)}={name}", "", f"{language}: {title}") for name, language, title in (*builtin_ruleset_rows(), *addons.rulesets))
    lines.extend([f"{prefix}_ruleset_rows() {{", f"    printf '%s\\n' {set_rows or chr(39) + chr(39)}", "}", ""])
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
# empty), `_jccs_before` (word just before the cursor) and `_jccs_boundary` (1 when a variadic flag may take another
# group of values or be followed by a flag).
SHARED_PARSER: str = r"""
_jccs_parse() {
    local word kinds spec_count index variadic
    local -a spec
    local - 2>/dev/null
    _jccs_cmd=jccs
    _jccs_kind=
    _jccs_before=
    spec=()
    spec_count=0
    index=0
    variadic=0
    for word in "$@"; do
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
    [[ -n $(zstyle -L "$context:rulesets" list-colors) ]] ||
        zstyle "$context:rulesets" list-colors '=(#b)([^ ,]#)*=0=1;34'
    [[ -n $(zstyle -L "$context:values" list-colors) ]] ||
        zstyle "$context:values" list-colors '=*=1;33'
}

_jccs() {
    setopt localoptions noshwordsplit
    local current=${words[CURRENT]}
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
        *(f"    printf '%s\\n' {_fish_quote(f'{name}\t{language}: {title}')} {_fish_quote(f'{language}={name}\t{language}: {title}')}" for name, language, title in (*builtin_ruleset_rows(), *addons.rulesets)),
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
            parts.append(f"-d {_fish_quote(flag.description)}")
            lines.append(" ".join(parts))
        if command.name != root.name and command.operands == KIND_CODE:
            lines.append(f"complete -c jccs -f -n {_fish_quote(condition)} -a '(__jccs_codes)'")
        if command.name != root.name and command.operands == KIND_PATH:
            lines.append(f"complete -c jccs -n {_fish_quote(condition)} -F")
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
