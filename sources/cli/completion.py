import configparser
import re
from dataclasses import dataclass, replace
from pathlib import Path

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.constants import (
    ALL_BACKUPS,
    BACKUP_ORIGIN_FILE_NAME,
    BUILTIN_PRESETS_DIRECTORY,
    BUILTIN_RULES_DIRECTORY,
    GLOBAL_PRESETS_DIRECTORY_NAME,
    NO_PRESET,
    UI_THEME_NAMES,
    PRESET_FILE_SUFFIX,
    PRESET_NAME_PATTERN,
    PRESET_SECTION,
    PROJECT_BACKUPS_DIRECTORY_NAME,
    WATCH_SHARED_FLAGS,
)
from sources.enums import Shell


# Words allowed in generated scripts: tokens, command names, choices, categories and rule names. Anything else is
# refused, so that no generated script can contain shell syntax coming from the specifications.
SAFE_WORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_.+/-]+")

# Value kind of a path argument (completed with file names).
KIND_PATH: str = "path"

# Value kind of a directory argument (completed with directory names).
KIND_DIRECTORY: str = "dir"

# Value kind of a rule category argument.
KIND_CATEGORY: str = "category"

# Value kind of a rule name argument (completed with the rules of the category typed just before).
KIND_RULE: str = "rule"

# Value kind of a `jccs explain` code (completed with the built-in codes and the internal codes).
KIND_CODE: str = "code"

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

# Prefix of an enumerated value kind, followed by the choices separated by "|".
KIND_ENUM_PREFIX: str = "enum:"

# Value kinds of the flags whose values are theme names (`jccs ui --theme`), by flag name: the fixed list of themes.
THEME_FLAG_KINDS: dict[str, tuple[str, ...]] = {"theme": (KIND_ENUM_PREFIX + "|".join(UI_THEME_NAMES),)}

# Separator of the fields of a description row ("words<TAB>hint<TAB>description") in the bash and zsh scripts.
ROW_SEPARATOR: str = "\t"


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
            `watch` reuses).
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
    if value.metavar in (KIND_PATH, KIND_DIRECTORY, KIND_CATEGORY, KIND_RULE, KIND_CODE, KIND_COMMAND):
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
        kinds=BACKUP_FLAG_KINDS.get(flag.name) or PRESET_FLAG_KINDS.get(flag.name) or THEME_FLAG_KINDS.get(flag.name) or tuple(_value_kind(value) for value in flag.values),
        variadic=flag.variadic,
        hint=" ".join(_value_hint(value) for value in flag.values) + ("..." if flag.variadic and flag.values else ""),
    )


def collect_commands(root: CommandSpec) -> tuple[CommandCompletion, ...]:
    """
        Completion data of every command of the tree.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.

        Returns
        ----------
        tuple[CommandCompletion, ...]
            The commands, root first.
    """
    commands: list[CommandCompletion] = []
    for chain in root.walk():
        command: CommandSpec = chain[-1]
        group, shared = SHARED_FLAG_GROUPS.get(command.name, ("", ()))
        flags: list[FlagCompletion] = [replace(_flag(flag), group=group if flag.name in shared else "") for flag in command.flags]
        for ancestor in chain[:-1]:
            flags.extend(_flag(flag) for flag in ancestor.flags if flag.inherited and not command.find_flag(flag.tokens[0]))
        commands.append(CommandCompletion(
            name=_safe(command.name),
            description=command.description.rstrip("."),
            flags=tuple(flags),
            subcommands=tuple(_safe(name) for name in command.subcommand_names),
            operands=_value_kind(command.operands) if command.operands is not None else None,
            subcommand_descriptions=tuple(
                child.description.rstrip(".") for name in command.subcommand_names if (child := command.find_subcommand(name)) is not None
            ),
        ))
    return tuple(commands)


def _rule_summary(path: Path) -> str:
    """
        One-line description of a built-in rule file: Epitech reference and title ("C-L6 Blank lines").

        Parameters
        ----------
        path : Path
            The rule file.

        Returns
        ----------
        str
            The description, or "" when the file cannot be read.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        return ""
    reference: str = parser.get("epitech", "ref", fallback="").strip()
    title: str = parser.get("rule", "title", fallback="").strip()
    return " ".join(part for part in (reference, title) if part).replace("\t", " ").replace("\n", " ")


def builtin_rule_details() -> dict[str, tuple[tuple[str, str], ...]]:
    """
        Built-in rules by category, from the rule files: name and one-line description.

        Returns
        ----------
        dict[str, tuple[tuple[str, str], ...]]
            (name, description) pairs by category, sorted by name.
    """
    details: dict[str, list[tuple[str, str]]] = {}
    for path in sorted(BUILTIN_RULES_DIRECTORY.glob("*/*.ini")):
        if SAFE_WORD_PATTERN.fullmatch(path.parent.name) and SAFE_WORD_PATTERN.fullmatch(path.stem):
            details.setdefault(path.parent.name, []).append((path.stem, _rule_summary(path)))
    return {category: tuple(rules) for category, rules in details.items()}


def builtin_explain_codes() -> tuple[tuple[str, str], ...]:
    """
        Codes `jccs explain` completes: every built-in rule code (Epitech code, else rule ID) with its title, in
        natural order, then the internal codes.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (code, title) pairs.
    """
    from sources.explain.internal import INTERNAL_CODES

    codes: list[tuple[str, str]] = []
    for path in sorted(BUILTIN_RULES_DIRECTORY.glob("*/*.ini")):
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path, encoding="utf-8")
        except (OSError, configparser.Error):
            continue
        code: str = parser.get("rule", "code", fallback="").strip() or parser.get("epitech", "ref", fallback="").strip() or f"{path.parent.name}/{path.stem}"
        title: str = parser.get("rule", "title", fallback="").strip().replace("\t", " ").replace("\n", " ")
        if SAFE_WORD_PATTERN.fullmatch(code):
            codes.append((code, title))

    def natural(entry: tuple[str, str]) -> tuple[object, ...]:
        match: re.Match[str] | None = re.fullmatch(r"([A-Za-z-]*?)(\d+)", entry[0])
        return (1, entry[0], 0) if match is None else (0, match.group(1), int(match.group(2)))

    return tuple(sorted(codes, key=natural)) + tuple((code, entry.title) for code, entry in INTERNAL_CODES.items())


def builtin_rule_names() -> dict[str, tuple[str, ...]]:
    """
        Built-in rule names by category, from the rule file names.

        Returns
        ----------
        dict[str, tuple[str, ...]]
            Rule names by category, sorted.
    """
    return {category: tuple(name for name, _ in rules) for category, rules in builtin_rule_details().items()}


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


def _row_functions(prefix: str, commands: tuple[CommandCompletion, ...], details: dict[str, tuple[tuple[str, str], ...]]) -> list[str]:
    """
        Functions printing the description rows of flags, subcommands, categories and rules (bash and zsh).

        Parameters
        ----------
        prefix : str
            Function name prefix.
        commands : tuple[CommandCompletion, ...]
            The commands.
        details : dict[str, tuple[tuple[str, str], ...]]
            Built-in rules by category.

        Returns
        ----------
        list[str]
            Script lines.
    """
    lines: list[str] = [f"{prefix}_flag_rows() {{", '    case "$1${2+:$2}" in']
    for command in commands:
        rows: str = " ".join(_row(" ".join(flag.tokens), flag.hint, flag.description) for flag in command.flags)
        lines.append(f"        {command.name}) printf '%s\\n' {rows} ;;")
        groups: list[str] = sorted({flag.group for flag in command.flags if flag.group})
        for group in ["", *groups] if groups else []:
            rows = " ".join(_row(" ".join(flag.tokens), flag.hint, flag.description) for flag in command.flags if flag.group == group)
            lines.append(f"        {command.name}:{group}) printf '%s\\n' {rows} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_flag_groups() {{", '    case "$1" in'])
    for command in commands:
        groups = sorted({flag.group for flag in command.flags if flag.group})
        if groups:
            lines.append(f"        {command.name}) printf '%s\\n' {_sh_quote(' '.join(groups))} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_subcommand_rows() {{", '    case "$1" in'])
    for command in commands:
        if command.subcommands:
            rows = " ".join(_row(name, "", text) for name, text in zip(command.subcommands, command.subcommand_descriptions))
            lines.append(f"        {command.name}) printf '%s\\n' {rows} ;;")
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_category_rows() {{"])
    rows = " ".join(_row(category, "", f"{len(rules)} rule{'s' if len(rules) != 1 else ''}") for category, rules in details.items())
    lines.extend([f"    printf '%s\\n' {rows}", "}", "", f"{prefix}_rule_rows() {{", '    case "$1" in'])
    for category, rules in details.items():
        rows = " ".join(_row(name, "", summary) for name, summary in rules)
        lines.append(f"        {category}) printf '%s\\n' {rows} ;;")
    lines.extend(["        *) ;;", "    esac", "}", ""])
    return lines


def _shared_functions(prefix: str, commands: tuple[CommandCompletion, ...], rules: dict[str, tuple[str, ...]]) -> list[str]:
    """
        Data functions shared by the bash and zsh scripts.

        Parameters
        ----------
        prefix : str
            Function name prefix.
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : dict[str, tuple[str, ...]]
            Built-in rule names by category.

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
    lines.extend(["        *) ;;", "    esac", "}", "", f"{prefix}_categories() {{", f"    printf '%s\\n' {_sh_quote(' '.join(rules))}", "}", "",
                  f"{prefix}_rules() {{", '    case "$1" in'])
    for category, names in rules.items():
        lines.append(f"        {category}) printf '%s\\n' {_sh_quote(' '.join(names))} ;;")
    lines.extend(["        *) ;;", "    esac", "}", ""])
    rows = " ".join(_row(code, "", title) for code, title in builtin_explain_codes())
    lines.extend([f"{prefix}_code_rows() {{", f"    printf '%s\\n' {rows}", "}", ""])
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
        .replace("__BUILTIN__", ("printf '%s\\n' " + " ".join(_row(name, "", summary) for name, summary in builtin)) if builtin else ":")
        .replace("__NAMES__", "|".join(name for name, _ in builtin) or "''")
        .replace("__NONE__", _safe(NO_PRESET))
    )
    lines.extend(preset_rows.strip("\n").split("\n"))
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
    local current=${COMP_WORDS[COMP_CWORD]} word
    _jccs_parse "${COMP_WORDS[@]:1:COMP_CWORD-1}"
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
        rule) _jccs_offer "$current" _jccs_rule_rows "$_jccs_before" ;;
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
        zstyle "$context:rules" list-colors '=(#b)([^ ]#)( #)(C-[A-Z]#[0-9]#|)*=0=1;32=0=35'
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
        (rule) _jccs_offer rules rule _jccs_rule_rows "$_jccs_before" ;;
        (text) _message -e values value ;;
        (*)
            local group groups=$(_jccs_flag_groups "$_jccs_cmd") ret=1
            if [[ -z $groups ]]; then
                _jccs_offer options option _jccs_flag_rows "$_jccs_cmd"
                return
            fi
            _jccs_offer options option _jccs_flag_rows "$_jccs_cmd" "" && ret=0
            for group in ${=groups}; do
                _jccs_offer "$group-options" "$group option" _jccs_flag_rows "$_jccs_cmd" "$group" && ret=0
            done
            return ret
            ;;
    esac
}

_jccs_default_styles
"""


def _details_or_names(rules: dict[str, tuple[str, ...]]) -> dict[str, tuple[tuple[str, str], ...]]:
    """
        Rule details of the given rule names: descriptions of the built-in rules, "" for the others.

        Parameters
        ----------
        rules : dict[str, tuple[str, ...]]
            Rule names by category.

        Returns
        ----------
        dict[str, tuple[tuple[str, str], ...]]
            (name, description) pairs by category.
    """
    builtin: dict[str, dict[str, str]] = {category: dict(pairs) for category, pairs in builtin_rule_details().items()}
    return {category: tuple((name, builtin.get(category, {}).get(name, "")) for name in names) for category, names in rules.items()}


def generate_bash(commands: tuple[CommandCompletion, ...], rules: dict[str, tuple[str, ...]]) -> str:
    """
        Bash completion script (bash 4+), installed with `source <(jccs --completion bash)`.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : dict[str, tuple[str, ...]]
            Built-in rule names by category.

        Returns
        ----------
        str
            The script.
    """
    lines: list[str] = [
        "# bash completion for jccs (generated by `jccs --completion bash`; do not edit).",
        "# Install: add `source <(jccs --completion bash)` to ~/.bashrc.",
        "",
        *_shared_functions("_jccs", commands, rules),
        *_row_functions("_jccs", commands, _details_or_names(rules)),
        SHARED_PARSER.strip("\n"),
        BASH_FRONTEND.rstrip("\n"),
        "",
    ]
    return "\n".join(lines)


def generate_zsh(commands: tuple[CommandCompletion, ...], rules: dict[str, tuple[str, ...]]) -> str:
    """
        Zsh completion script, saved as `_jccs` in a directory of $fpath or loaded with
        `source <(jccs --completion zsh)` after `compinit`. Styles set by the user win over the default colors.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : dict[str, tuple[str, ...]]
            Built-in rule names by category.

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
        "",
        *_shared_functions("_jccs", commands, rules),
        *_row_functions("_jccs", commands, _details_or_names(rules)),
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


def generate_fish(commands: tuple[CommandCompletion, ...], rules: dict[str, tuple[str, ...]]) -> str:
    """
        Fish completion script, installed with `jccs --completion fish > ~/.config/fish/completions/jccs.fish`.

        Parameters
        ----------
        commands : tuple[CommandCompletion, ...]
            The commands.
        rules : dict[str, tuple[str, ...]]
            Built-in rule names by category.

        Returns
        ----------
        str
            The script.
    """
    root: CommandCompletion = commands[0]
    subcommand_list: str = " ".join(root.subcommands)
    details: dict[str, tuple[tuple[str, str], ...]] = _details_or_names(rules)
    lines: list[str] = [
        "# fish completion for jccs (generated by `jccs --completion fish`; do not edit).",
        "# Install: jccs --completion fish > ~/.config/fish/completions/jccs.fish",
        "",
        "complete -c jccs -e",
        "",
        "function __jccs_rules",
        "    switch $argv[1]",
    ]
    for category, pairs in details.items():
        rows: str = " ".join(_fish_quote(f"{name}\t{summary}" if summary else name) for name, summary in pairs)
        lines.extend([f"        case {category}", f"            printf '%s\\n' {rows}"])
    lines.extend([
        "    end",
        "end",
        "",
        "function __jccs_categories",
        "    printf '%s\\n' " + " ".join(
            _fish_quote(f"{category}\t{len(pairs)} rule{'s' if len(pairs) != 1 else ''}") for category, pairs in details.items()
        ),
        "end",
        "",
        "function __jccs_codes",
        "    printf '%s\\n' " + " ".join(_fish_quote(f"{code}\t{title}") for code, title in builtin_explain_codes()),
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
        *(f"    printf '%s\\n' {_fish_quote(f'{name}\t{summary}')}" for name, summary in builtin_preset_rows()),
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
        "# True when the token before the cursor is a category given to a flag that takes <category> <rule>.",
        "function __jccs_expects_rule",
        "    set -l tokens (commandline -opc)",
        "    test (count $tokens) -ge 2; or return 1",
        "    contains -- $tokens[-1] " + " ".join(rules) + "; or return 1",
        "    contains -- $tokens[-2] " + " ".join(
            token for command in commands for flag in command.flags if flag.kinds[:2] == (KIND_CATEGORY, KIND_RULE) for token in flag.tokens
        ),
        "end",
        "",
        "complete -c jccs -n '__jccs_expects_rule' -f -a '(__jccs_rules (commandline -opc)[-1])'",
        "",
    ])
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
            parts.append(f"-d {_fish_quote(flag.description)}")
            lines.append(" ".join(parts))
        if command.name != root.name and command.operands == KIND_CODE:
            lines.append(f"complete -c jccs -f -n {_fish_quote(condition)} -a '(__jccs_codes)'")
        if command.name != root.name and command.operands == KIND_PATH:
            lines.append(f"complete -c jccs -n {_fish_quote(condition + '; and not __jccs_expects_rule')} -F")
        lines.append("")
    lines.append(f"# Subcommands: {subcommand_list}")
    return "\n".join(lines) + "\n"


def generate_completion(root: CommandSpec, shell: Shell) -> str:
    """
        Completion script of a shell, generated from the command specifications and the built-in rule names.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.
        shell : Shell
            Target shell.

        Returns
        ----------
        str
            The script.
    """
    commands: tuple[CommandCompletion, ...] = collect_commands(root)
    rules: dict[str, tuple[str, ...]] = builtin_rule_names()
    if shell is Shell.BASH:
        return generate_bash(commands, rules)
    if shell is Shell.ZSH:
        return generate_zsh(commands, rules)
    return generate_fish(commands, rules)
