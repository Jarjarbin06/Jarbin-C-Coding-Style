import re
from dataclasses import dataclass
from pathlib import Path

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.enums import Shell


# Directory of the built-in rule files; read as a plain directory listing so that generating a completion script
# never imports the rule engine (plan 01, P8).
BUILTIN_RULES_DIRECTORY: Path = Path(__file__).resolve().parent.parent / "rules" / "categories"

# Words allowed in generated scripts: tokens, command names, choices, categories and rule names. Anything else is
# refused, so that no generated script can contain shell syntax coming from the specifications.
SAFE_WORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_.+-]+")

# Value kind of a path argument (completed with file names).
KIND_PATH: str = "path"

# Value kind of a rule category argument.
KIND_CATEGORY: str = "category"

# Value kind of a rule name argument (completed with the rules of the category typed just before).
KIND_RULE: str = "rule"

# Value kind of a free value (no completion).
KIND_TEXT: str = "text"

# Prefix of an enumerated value kind, followed by the choices separated by "|".
KIND_ENUM_PREFIX: str = "enum:"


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
    """

    tokens: tuple[str, ...]
    description: str
    kinds: tuple[str, ...]
    variadic: bool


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
    """

    name: str
    description: str
    flags: tuple[FlagCompletion, ...]
    subcommands: tuple[str, ...]
    operands: str | None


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
    if value.metavar in (KIND_PATH, KIND_CATEGORY, KIND_RULE):
        return value.metavar
    return KIND_TEXT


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
        kinds=tuple(_value_kind(value) for value in flag.values),
        variadic=flag.variadic,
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
        flags: list[FlagCompletion] = [_flag(flag) for flag in command.flags]
        for ancestor in chain[:-1]:
            flags.extend(_flag(flag) for flag in ancestor.flags if flag.inherited and not command.find_flag(flag.tokens[0]))
        commands.append(CommandCompletion(
            name=_safe(command.name),
            description=command.description.rstrip("."),
            flags=tuple(flags),
            subcommands=tuple(_safe(name) for name in command.subcommand_names),
            operands=_value_kind(command.operands) if command.operands is not None else None,
        ))
    return tuple(commands)


def builtin_rule_names() -> dict[str, tuple[str, ...]]:
    """
        Built-in rule names by category, from the rule file names.

        Returns
        ----------
        dict[str, tuple[str, ...]]
            Rule names by category, sorted.
    """
    names: dict[str, list[str]] = {}
    for path in sorted(BUILTIN_RULES_DIRECTORY.glob("*/*.ini")):
        if SAFE_WORD_PATTERN.fullmatch(path.parent.name) and SAFE_WORD_PATTERN.fullmatch(path.stem):
            names.setdefault(path.parent.name, []).append(path.stem)
    return {category: tuple(rules) for category, rules in names.items()}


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
    return lines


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
        SHARED_PARSER.strip("\n"),
        "",
        "_jccs_reply() {",
        "    local word",
        "    COMPREPLY=()",
        '    while IFS= read -r word; do',
        '        [ -n "$word" ] && COMPREPLY+=("$word")',
        '    done < <(compgen -W "$1" -- "$2")',
        "}",
        "",
        "_jccs() {",
        "    local current=${COMP_WORDS[COMP_CWORD]} word",
        '    _jccs_parse "${COMP_WORDS[@]:1:COMP_CWORD-1}"',
        "    local kind=$_jccs_kind",
        '    if [ "$_jccs_boundary" = 1 ] && [ "${current#-}" != "$current" ]; then kind=; fi',
        '    if [ -z "$kind" ] && [ "${current#-}" = "$current" ]; then',
        '        if [ -n "$(_jccs_subcommands "$_jccs_cmd")" ]; then',
        '            _jccs_reply "$(_jccs_subcommands "$_jccs_cmd")" "$current"',
        "            return",
        "        fi",
        '        kind=$(_jccs_operands "$_jccs_cmd")',
        "    fi",
        '    case "$kind" in',
        "        path)",
        "            compopt -o filenames 2>/dev/null",
        "            COMPREPLY=()",
        '            while IFS= read -r word; do COMPREPLY+=("$word"); done < <(compgen -f -- "$current")',
        "            ;;",
        '        enum:*) _jccs_reply "$(printf \'%s\' "${kind#enum:}" | tr \'|\' \' \')" "$current" ;;',
        '        category) _jccs_reply "$(_jccs_categories)" "$current" ;;',
        '        rule) _jccs_reply "$(_jccs_rules "$_jccs_before")" "$current" ;;',
        "        text) COMPREPLY=() ;;",
        '        *) _jccs_reply "$(_jccs_flags "$_jccs_cmd")" "$current" ;;',
        "    esac",
        "}",
        "",
        "complete -F _jccs jccs",
        "",
    ]
    return "\n".join(lines)


def generate_zsh(commands: tuple[CommandCompletion, ...], rules: dict[str, tuple[str, ...]]) -> str:
    """
        Zsh completion script, installed with `source <(jccs --completion zsh)` (after compinit) or saved as
        `_jccs` in a directory of $fpath.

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
        "# Install: add `source <(jccs --completion zsh)` to ~/.zshrc after `compinit`.",
        "",
        "emulate -L zsh 2>/dev/null",
        *_shared_functions("_jccs", commands, rules),
        SHARED_PARSER.strip("\n").replace("    local - 2>/dev/null\n", "    setopt localoptions\n").replace("                    set -f\n", "").replace("                    set +f\n", "").replace("spec=($kinds)", "spec=(${=kinds})").replace(
            "_jccs_kind=$(_jccs_spec_item \"$index\" $(printf '%s ' \"${spec[@]}\"))",
            "_jccs_kind=${spec[$((index + 1))]}",
        ),
        "",
        "_jccs() {",
        "    emulate -L zsh",
        "    setopt localoptions noshwordsplit",
        "    local current=${words[CURRENT]}",
        "    local -a candidates",
        '    _jccs_parse "${(@)words[2,CURRENT-1]}"',
        "    local kind=$_jccs_kind",
        '    if [[ $_jccs_boundary == 1 && $current == -* ]]; then kind=; fi',
        '    if [[ -z $kind && $current != -* ]]; then',
        '        local subcommands=$(_jccs_subcommands "$_jccs_cmd")',
        '        if [[ -n $subcommands ]]; then',
        "            candidates=(${=subcommands})",
        "            compadd -- $candidates",
        "            return",
        "        fi",
        '        kind=$(_jccs_operands "$_jccs_cmd")',
        "    fi",
        '    case "$kind" in',
        "        (path) _files ;;",
        '        (enum:*) candidates=(${(s:|:)${kind#enum:}}); compadd -- $candidates ;;',
        "        (category) candidates=(${=$(_jccs_categories)}); compadd -- $candidates ;;",
        '        (rule) candidates=(${=$(_jccs_rules "$_jccs_before")}); compadd -- $candidates ;;',
        "        (text) return 1 ;;",
        '        (*) candidates=(${=$(_jccs_flags "$_jccs_cmd")}); compadd -- $candidates ;;',
        "    esac",
        "}",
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
    lines: list[str] = [
        "# fish completion for jccs (generated by `jccs --completion fish`; do not edit).",
        "# Install: jccs --completion fish > ~/.config/fish/completions/jccs.fish",
        "",
        "complete -c jccs -e",
        "",
        "function __jccs_rules",
        "    switch $argv[1]",
    ]
    for category, names in rules.items():
        lines.extend([f"        case {category}", f"            printf '%s\\n' {' '.join(names)}"])
    lines.extend([
        "    end",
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
        "complete -c jccs -n '__jccs_expects_rule' -f -a '(__jccs_rules (commandline -opc)[-1])' -d 'rule'",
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
            elif first.startswith(KIND_ENUM_PREFIX):
                parts.append(f"-x -a {_fish_quote(' '.join(first[len(KIND_ENUM_PREFIX):].split('|')))}")
            elif first == KIND_CATEGORY:
                parts.append(f"-x -a {_fish_quote(' '.join(rules))}")
            parts.append(f"-d {_fish_quote(flag.description)}")
            lines.append(" ".join(parts))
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
