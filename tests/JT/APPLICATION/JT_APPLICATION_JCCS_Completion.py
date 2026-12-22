import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.completion import (
    KIND_TEXT,
    KIND_VALUES_PREFIX,
    NO_ADDONS,
    ArgumentCompletion,
    CompletionAddons,
    RuleCompletion,
    _safe,
    argument_requirement,
    builtin_code_prefixes,
    builtin_rule_details,
    builtin_ruleset_rows,
    collect_commands,
    ruleset_candidates,
    generate_completion,
    jartest_groups,
)
from sources.cli.arguments import ValueSpec
from sources.cli.converters import non_negative_int
from sources.constants import BACKUP_ORIGIN_FILE_NAME, PROJECT_BACKUPS_DIRECTORY_NAME, ROOT_COMMAND, UI_THEME_NAMES
from sources.services import Services
from sources.enums import ArgumentType, Shell
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import expect_error, program_command, require, suite_exit_code


# Bash harness: completes the words given as arguments and prints the candidates on one line.
BASH_HARNESS: str = """
source "$1"; shift
COMP_WORDS=("$@"); COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); COMPREPLY=()
_jccs
for word in "${COMPREPLY[@]}"; do word=${word%% *}; printf '%s\\n' "${word%,}"; done
"""

# Zsh harness: same, with compadd, _files and the other compsys functions replaced by printers.
ZSH_HARNESS: str = """
compadd() {
    local out= array=0 word
    while (( $# )); do
        case $1 in
            (-O) out=$2; shift 2 ;;
            (-d|-J|-V|-X) shift 2 ;;
            (-a) array=1; shift ;;
            (--) shift; break ;;
            (-*) shift ;;
            (*) break ;;
        esac
    done
    local -a list hits
    list=("$@")
    (( array )) && list=("${(@P)1}")
    for word in $list; do [[ $word == ${words[CURRENT]}* ]] && hits+=("$word"); done
    if [[ -n $out ]]; then set -A $out "${hits[@]}"; (( $#hits )); return; fi
    (( $#hits )) && print -rl -- $hits
}
_description() { [[ $1 == -V ]] && shift; set -A $2; }
_wanted() { [[ $1 == -V ]] && shift; shift 3; "$@"; }
_message() { :; }
_files() { if [[ $1 == -/ ]]; then print -r -- ${words[CURRENT]}*(N/); else print -r -- ${words[CURRENT]}*(N); fi; }
compdef() { :; }
source "$1"; shift
words=("$@"); CURRENT=$#words
_jccs
"""


def _complete(shell: str, words: list[str], cwd: Path, env: dict[str, str] | None = None, addons: CompletionAddons = NO_ADDONS) -> str:
    """
        Run a completion in a real shell.

        Parameters
        ----------
        shell : str
            "bash", "zsh" or "fish".
        words : list[str]
            Words of the command line (the last one is being completed).
        cwd : Path
            Directory of the shell (file completion).
        env : dict[str, str] | None
            Extra environment variables of the shell (default: none).
        addons : CompletionAddons
            Installed addons embedded in the script (default: none).

        Returns
        ----------
        str
            Candidates separated by spaces.
    """
    script: Path = cwd / f"completion.{shell}"
    script.write_text(generate_completion(ROOT_COMMAND, Shell(shell), addons), encoding="utf-8")
    if shell == "fish":
        line: str = " ".join(words)
        command: list[str] = ["fish", "--no-config", "-c", f"source {script}; complete -C '{line}'"]
        output: str = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": "/usr/bin:/bin", **(env or {})}).stdout
        candidates: list[str] = [entry.split("\t")[0] for entry in output.splitlines()]
        # fish 3 (`complete -C`) also prints fuzzy matches (`--format` for `--fa`); fish 4 prints the prefix matches
        # only, which are the ones the pager lists first: keep those, so that both versions give the same result.
        return " ".join(sorted(candidate for candidate in candidates if candidate.startswith(words[-1])))
    harness: Path = cwd / f"harness.{shell}"
    harness.write_text(BASH_HARNESS if shell == "bash" else ZSH_HARNESS, encoding="utf-8")
    arguments: list[str] = ["bash", str(harness)] if shell == "bash" else ["zsh", "-f", str(harness)]
    output = subprocess.run([*arguments, str(script), *words], cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), **(env or {})}).stdout
    return " ".join(sorted(output.split()))


def JT_completion_generation() -> None:
    """
        `--completion` prints a script for each shell, generated from the specifications; the built-in sets, code
        prefixes and rules it offers are listed once each (a code two languages share, `C-G1`, is offered once).

        Returns
        ----------
        None
            Nothing.
    """
    for shell in ("bash", "zsh", "fish"):
        code, out, _ = run_main(["--completion", shell])
        Assertion(code == 0 and "jccs" in out and "--fail-on" in out.replace("-l fail-on", "--fail-on"), f"invalid {shell} script")
    Assertion.eq(run_main(["--completion", "tcsh"])[0], 2, "unknown shell accepted")
    commands = collect_commands(ROOT_COMMAND)
    check = next(command for command in commands if command.name == "check")
    Assertion("--no-color" in [token for flag in check.flags for token in flag.tokens], "inherited flag missing")
    Assertion.eq(check.operands, "path", "operands kind")
    rules: tuple[RuleCompletion, ...] = builtin_rule_details()
    Assertion(RuleCompletion("jccs:epitech/functions/number_of_lines", "C-F4", "Number of lines") in rules, "epitech rule missing")
    Assertion(RuleCompletion("jccs:epitech/control_structures/goto", "C-C3", "goto") in rules, "rule title missing")
    Assertion(RuleCompletion("jccs:linux/functions/line_length", "CLINUX-F1", "Line length") in rules, "rule of another set missing")
    Assertion.eq(RuleCompletion("jccs:epitech/functions/number_of_lines", "C-F4", "x").words, ("C-F4", "jccs:epitech/functions/number_of_lines"), "rule words")
    no_code = next(rule for rule in rules if rule.rule_id == "jccs:epitech/extensions/language_extensions")
    Assertion.eq(no_code.words, ("jccs:epitech/extensions/language_extensions",), "rule without a code")
    Assertion.eq([(name, language) for name, language, _ in builtin_ruleset_rows()], [("epitech", "c"), ("gnu", "c"), ("linux", "c"), ("make", "make")], "ruleset names")
    Assertion.eq(builtin_code_prefixes(), ["C-", "CGNU-", "CLINUX-"], "code prefixes listed once")
    shared = ruleset_candidates([("epitech", "c", "E"), ("google", "python", "G"), ("google", "cpp", "G")])
    Assertion.eq([words for words, _, _ in shared], [("epitech", "c=epitech"), ("python=google",), ("cpp=google",)],
                 "a shared ruleset name is offered once per language, never bare (plan 36, POLISH-05)")
    addon_sets: CompletionAddons = CompletionAddons(rulesets=(("google", "python", "Google style"), ("google", "cpp", "Google C++ style")))
    for shell in ("bash", "zsh", "fish"):
        script: str = generate_completion(ROOT_COMMAND, Shell(shell), addon_sets)
        Assertion("python=google" in script and "cpp=google" in script, f"{shell}: qualified shared ruleset missing")
    Assertion.eq([rule.code for rule in rules].count("C-G1"), 1, "code shared by two languages offered once")
    Assertion(RuleCompletion("jccs:make/global_scope/file_header", "jccs:make/global_scope/file_header", "File header") in rules, "rule of the make set missing")
    fail_on = next(flag for flag in check.flags if "--fail-on" in flag.tokens)
    Assertion.eq(fail_on.hint, "<info|minor|major|fatal>", "choices hint")
    exclude = next(flag for flag in check.flags if "--exclude" in flag.tokens)
    Assertion.eq(exclude.hint, "<path>...", "variadic hint")
    root = commands[0]
    Assertion.eq(dict(zip(root.subcommands, root.subcommand_descriptions))["update"], "Update JCCS itself", "subcommand description")


def JT_completion_safe_words() -> None:
    """
        Only plain words reach the scripts; shell syntax is refused.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_safe("--fail-on"), "--fail-on", "valid word refused")
    for word in ("$(id)", "a b", "`x`", "a;b", "'q'"):
        expect_error(ValueError, _safe, word)


def JT_completion_shells() -> None:
    """
        Each installed shell completes subcommands, flags, choices, categories, qualified rule IDs and codes of every
        set, languages (`rule --language`), and files, and never runs words typed on the command line.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[list[str], str]] = [
        (["jccs", "ch"], "check"),
        (["jccs", "--completion", ""], "bash fish zsh"),
        (["jccs", "check", "--fail-on", "m"], "major minor"),
        (["jccs", "rule", "--show", "jccs:epitech/control_structures/"], "jccs:epitech/control_structures/conditional_branching jccs:epitech/control_structures/goto jccs:epitech/control_structures/ternary_operators"),
        (["jccs", "rule", "--disable", "CLINUX-F"], " ".join(f"CLINUX-F{index}" for index in range(1, 9))),
        (["jccs", "rule", "--create", "head"], "header_files"),
        (["jccs", "rule", "--create", "team", "no_todo", "--language", ""], "c make"),
        (["jccs", "rule", "--create", "team", "no_todo", "--language", "m"], "make"),
        (["jccs", "check", "-S", "CGNU-F"], "CGNU-F1 CGNU-F2 CGNU-F3"),
        (["jccs", "check", "-R", "jccs:linux/functions/l"], "jccs:linux/functions/line_length jccs:linux/functions/local_variables"),
        (["jccs", "check", "--ruleset", "li"], "linux"),
        (["jccs", "watch", "--ruleset", "c=g"], "c=gnu"),
        (["jccs", "check", "sr"], "src"),
        (["jccs", "check", "--min-severity", ""], "fatal info major minor"),
        (["jccs", "check", "--cache", ""], "src"),
        (["jccs", "check", "--no-"], "--no-addons --no-backup --no-baseline --no-cache --no-color --no-history --no-log --no-suppressions"),
        (["jccs", "watch", "-f", ""], "json text"),
    ]
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        (cwd / "src").mkdir()
        (cwd / "main.c").touch()
        canary: Path = cwd / "PWNED"
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            for words, expected in cases:
                result: str = _complete(shell, words, cwd).replace("src/", "src")
                Assertion.eq(result, expected, f"{shell}: {words}")
            flags: str = _complete(shell, ["jccs", "check", "-R", "C-F4", "jccs:epitech/functions/number_of_lines", "--fa"], cwd)
            Assertion.eq(flags, "--fail-on", f"{shell}: flag after a variadic group")
            _complete(shell, ["jccs", "check", f"$(touch {canary})", ""], cwd)
            Assertion(not canary.exists(), f"{shell}: command line executed")


# Zsh driver: starts an interactive zsh with compinit and the script in $fpath, types the words given as second
# argument followed by a tab, and prints what the terminal shows. It polls the terminal instead of sleeping: it stops
# once the screen contains the pattern given as third argument and nothing new arrived for a short while, or at a
# deadline (10 s), so a slow machine only waits longer.
ZSH_COMPSYS_DRIVER: str = """
zmodload zsh/zpty || exit 3
typeset -F SECONDS
float deadline
integer quiet
typeset screen= chunk=
drain() {
    quiet=0
    deadline=$(( SECONDS + 10 ))
    while (( SECONDS < deadline )); do
        if zpty -r -t z chunk; then screen+=$chunk; quiet=0; else (( quiet++ )); fi
        [[ $screen == *${~1}* ]] && (( quiet >= 6 )) && return 0
        sleep 0.05
    done
}
zpty -b z "env HOME=$1 ZDOTDIR=$1 TERM=dumb zsh -f -i"
zpty -w z "PS1='> '; fpath=($1/functions \\$fpath); autoload -Uz compinit; compinit -u -D; jccs() { :; }; cd $1/project; print READY"
zpty -r -m z out '*READY*'
drain '>'
screen=
zpty -w -n z "$2"$'\\t'
drain "$3"
print -rn -- "$screen"
zpty -d z
"""


def JT_completion_zsh_compsys() -> None:
    """
        The zsh script works inside the real completion system (compinit, installed in $fpath): file completion
        prints no error and completes files.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        (home / "functions").mkdir()
        (home / "project" / "src").mkdir(parents=True)
        (home / "functions" / "_jccs").write_text(generate_completion(ROOT_COMMAND, Shell.ZSH), encoding="utf-8")
        driver: Path = home / "driver.zsh"
        driver.write_text(ZSH_COMPSYS_DRIVER, encoding="utf-8")
        result = subprocess.run(["zsh", "-f", str(driver), str(home), "jccs check ", "jccs check src/"], capture_output=True, text=True, check=False, timeout=30)
        if result.returncode == 3:
            Assertion(True, "zsh/zpty not available: skipped")
            return
        # zsh 5.9 of Ubuntu colours the completed word (`\x1b[33m\x1b[39m`): compare the text without escapes.
        screen: str = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", result.stdout + result.stderr)
        Assertion("no matches found" not in screen and "(eval)" not in screen, f"zsh completion error: {screen!r}")
        Assertion("jccs check src/" in screen, f"file not completed: {screen!r}")
        menu = subprocess.run(["zsh", "-f", str(driver), str(home), "jccs -", "-- options --"], capture_output=True, text=True, check=False, timeout=30)
        plain: str = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", menu.stdout + menu.stderr)
        Assertion("-- options --" in plain, f"zsh group header missing: {plain!r}")
        init = subprocess.run(["zsh", "-f", str(driver), str(home), "jccs init --", "-- global options --"], capture_output=True, text=True, check=False, timeout=30)
        listed: str = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", init.stdout + init.stderr)
        Assertion("-- options --" in listed and "-- global options --" in listed, f"zsh global group missing: {listed!r}")
        own_part, _, global_part = listed.partition("-- global options --")
        Assertion("--preset" in own_part and "--no-color" not in own_part, f"global flag in the options group: {own_part!r}")
        Assertion("--no-color" in global_part and "--clean" in global_part and "--preset" not in global_part, f"global group: {global_part!r}")
        Assertion("--clean-all" not in global_part, f"--clean-all offered after a subcommand: {global_part!r}")
        Assertion(re.search(r"-v, --version +Print program name", plain) is not None, f"zsh aliases or description missing: {plain!r}")
        Assertion(re.search(r"--completion <bash\|zsh\|fish> +Print a shell completion script", plain) is not None, f"zsh hint missing: {plain!r}")
        Assertion("\x1b[1;36m--completion" in menu.stdout, "zsh default colors missing")


def JT_completion_descriptions() -> None:
    """
        Bash shows one described line per candidate when several match, and the bare word when one matches, also
        when bash splits the word at ':' or '='; fish describes rules, groups, categories and rulesets.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        if shutil.which("bash") is not None:
            script: Path = cwd / "completion.bash"
            script.write_text(generate_completion(ROOT_COMMAND, Shell.BASH), encoding="utf-8")
            harness: str = 'source "$1"; shift; COMP_WORDS=("$@"); COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); COMPREPLY=(); _jccs; printf "%s\\n" "${COMPREPLY[@]}"'
            several = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "check", "--no-c"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(len(several), 2, f"bash rows: {several!r}")
            Assertion(several[0].startswith("--no-cache ") and "Analyse every file again" in several[0], f"bash description: {several!r}")
            Assertion(all(len(line) == 79 for line in several), "bash rows not padded to the terminal width")
            single = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "check", "--no-ca"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(single, ["--no-cache"], "bash single candidate")
            rules = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "rule", "--show", "C-C3"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(rules, ["C-C3"], "bash rule")
            split = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "rule", "--show", "jccs", ":", "linux/functions/li"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(split, ["linux/functions/line_length"], "bash word split at ':'")
            after_colon = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "explain", "jccs", ":"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion(after_colon and all(line.startswith(":") for line in after_colon), f"bash word right after ':': {after_colon[:2]!r}")
            assigned = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "check", "--ruleset", "c", "=", "l"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(assigned, ["linux"], "bash word split at '='")
        if shutil.which("fish") is not None:
            assert_fish: Path = cwd / "completion.fish"
            assert_fish.write_text(generate_completion(ROOT_COMMAND, Shell.FISH), encoding="utf-8")
            command: list[str] = [
                "fish", "--no-config", "-c",
                f"source {assert_fish}; complete -C 'jccs rule --show C-C3'; complete -C 'jccs check -R jccs:epitech/func'; complete -C 'jccs rule --create func'; complete -C 'jccs check --ruleset lin'",
            ]
            output: str = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": "/usr/bin:/bin"}).stdout
            Assertion("C-C3\tgoto" in output, f"fish rule description: {output!r}")
            Assertion("jccs:epitech/functions/number_of_lines\tC-F4 Number of lines" in output, f"fish rule ID description: {output!r}")
            Assertion(re.search(r"jccs:epitech/functions\t[0-9]+ rules", output) is not None, f"fish group description: {output!r}")
            Assertion(re.search(r"^functions\t[0-9]+ rules", output, re.MULTILINE) is not None, f"fish category description: {output!r}")
            Assertion("linux\tc: Linux kernel coding style" in output, f"fish ruleset description: {output!r}")


def JT_completion_zsh_aliases() -> None:
    """
        Zsh adds one match per flag (the first alias matching the typed prefix), never its other aliases: menu
        selection would list them on an extra line.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        every: list[str] = _complete("zsh", ["jccs", "history", ""], cwd).split()
        Assertion("-r" in every and "--root" not in every, f"zsh alias of -r offered: {every!r}")
        Assertion("-y" in every and "--yes" not in every, f"zsh alias of -y offered: {every!r}")
        Assertion.eq(len(every), len(set(every)), f"zsh duplicate matches: {every!r}")
        Assertion.eq(_complete("zsh", ["jccs", "history", "--ro"], cwd), "--root", "zsh long alias by prefix")


def JT_completion_backups() -> None:
    """
        `--restore` completes the projects saved by `--clean-all` (the full key when two projects share a folder
        name; never a project without backups), and `--clean-backups` adds `all`, in bash, zsh and fish.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        backups: Path = cwd / "global" / PROJECT_BACKUPS_DIRECTORY_NAME
        for key in ("demo-11111111", "demo-22222222", "other-33333333"):
            (backups / key / "20260101T000000Z").mkdir(parents=True)
            (backups / key / "20260101T000000Z" / BACKUP_ORIGIN_FILE_NAME).write_text(f"/home/user/{key}\n", encoding="utf-8")
        (backups / "empty-44444444").mkdir()
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(cwd / "global")}
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            restore: str = _complete(shell, ["jccs", "--restore", ""], cwd, env)
            Assertion.eq(restore, "demo-11111111 demo-22222222 other", f"{shell} --restore")
            Assertion.eq(_complete(shell, ["jccs", "--restore", "ot"], cwd, env), "other", f"{shell} --restore prefix")
            Assertion.eq(_complete(shell, ["jccs", "--clean-backups", ""], cwd, env), "all demo-11111111 demo-22222222 other", f"{shell} --clean-backups")
            Assertion.eq(_complete(shell, ["jccs", "--restore", ""], cwd, {"JCCS_GLOBAL_DIR": str(cwd / "none")}), "", f"{shell} no backups")


def JT_completion_watch_groups() -> None:
    """
        In zsh, the flags `watch` reuses from `check` are offered in their own group (`-- check options --`), after the
        group of its own flags, and the global flags last (`-- global options --`); bash and fish offer them all,
        unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        if shutil.which("bash") is not None:
            Assertion.eq(_complete("bash", ["jccs", "watch", "--fail"], cwd), "--fail-on", "bash offers check flags")
        if shutil.which("zsh") is None:
            Assertion(True, "zsh not installed: skipped")
            return
        script: Path = cwd / "completion.zsh"
        script.write_text(generate_completion(ROOT_COMMAND, Shell.ZSH), encoding="utf-8")
        harness: Path = cwd / "harness.zsh"
        harness.write_text(ZSH_HARNESS.replace('_description() { [[ $1 == -V ]] && shift; set -A $2; }',
                                               '_description() { [[ $1 == -V ]] && shift; set -A $2; print -r -- "group:$3"; }'), encoding="utf-8")
        output: list[str] = subprocess.run(["zsh", "-f", str(harness), str(script), "jccs", "watch", "--"], cwd=cwd, capture_output=True,
                                           text=True, check=False).stdout.split()
        Assertion("group:options" in output and "group:check" in output and output[output.index("group:check") + 1] == "options", f"groups: {output}")
        Assertion("group:global" in output and output.index("group:global") > output.index("group:check"), f"global group not last: {output}")
        own: list[str] = output[output.index("group:options") + 1:output.index("group:check")]
        shared: list[str] = output[output.index("options", output.index("group:check")) + 1:output.index("group:global")]
        common: list[str] = output[output.index("group:global") + 2:]
        Assertion("--interval" in own and "--fail-on" not in own and "--no-color" not in own, f"own group: {own}")
        Assertion("--fail-on" in shared and "--group-by" in shared and "--interval" not in shared, f"check group: {shared}")
        Assertion("--no-color" in common and "--interval" not in common, f"global group: {common}")
        check_output: list[str] = subprocess.run(["zsh", "-f", str(harness), str(script), "jccs", "check", "--"], cwd=cwd, capture_output=True,
                                                 text=True, check=False).stdout.split()
        Assertion("group:check" not in check_output and "group:global" in check_output, f"check: own and global groups only: {check_output}")


def JT_completion_commands() -> None:
    """
        `watch --on-change` completes command names (bash `compgen -c`, zsh `_cmdstring`, fish
        `__fish_complete_command`).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        env: dict[str, str] = {"PATH": os.environ.get("PATH", "")}
        for shell in ("bash", "fish"):
            if shutil.which(shell) is None:
                continue
            offered: list[str] = _complete(shell, ["jccs", "watch", "--on-change", "ech"], cwd, env).split()
            Assertion("echo" in offered, f"{shell} --on-change: {offered}")
        script: str = generate_completion(ROOT_COMMAND, Shell.ZSH)
        Assertion("(command) _cmdstring ;;" in script, "zsh completes a command string")


def JT_completion_themes() -> None:
    """
        `ui --theme` completes the theme names (UI_THEME_NAMES) in bash, zsh and fish, without importing Textual.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            Assertion.eq(_complete(shell, ["jccs", "ui", "--theme", ""], cwd).split(), sorted(UI_THEME_NAMES), f"{shell} --theme")
            Assertion.eq(_complete(shell, ["jccs", "ui", "--theme", "jccs-h"], cwd), "jccs-high-contrast", f"{shell} --theme prefix")


def JT_completion_presets() -> None:
    """
        `init --preset` completes the built-in presets, the presets of the global directory (valid file names only) and `none`, in bash,
        zsh and fish.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        presets: Path = cwd / "global" / "presets"
        presets.mkdir(parents=True)
        for name in ("team", "school", "Bad Name"):
            (presets / f"{name}.ini").write_text("[preset]\n", encoding="utf-8")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(cwd / "global")}
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", ""], cwd, env), "epitech gnu linux none school team", f"{shell} --preset")
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", "t"], cwd, env), "team", f"{shell} --preset prefix")
            builtin: list[str] = _complete(shell, ["jccs", "init", "--preset", ""], cwd, {"JCCS_GLOBAL_DIR": str(cwd / "none")}).split()
            Assertion.eq(builtin, ["epitech", "gnu", "linux", "none"], f"{shell} no global presets")
            Assertion("strict" not in builtin and "relaxed" not in builtin, f"{shell} removed presets offered: {builtin}")


def JT_completion_explain_codes() -> None:
    """
        `jccs explain` completes the codes and qualified IDs of every built-in set and the internal codes in bash, zsh
        and fish.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            Assertion.eq(_complete(shell, ["jccs", "explain", "C-F"], cwd), " ".join(f"C-F{index}" for index in range(1, 9)), f"{shell} codes")
            Assertion.eq(_complete(shell, ["jccs", "explain", "jccs/en"], cwd), "jccs/encoding", f"{shell} internal code")
            Assertion.eq(_complete(shell, ["jccs", "explain", "CLINUX-G"], cwd), " ".join(f"CLINUX-G{index}" for index in range(1, 6)), f"{shell} codes of another set")
            Assertion.eq(_complete(shell, ["jccs", "explain", "jccs:gnu/functions/"], cwd), "jccs:gnu/functions/definition_layout jccs:gnu/functions/function_comments jccs:gnu/functions/line_length", f"{shell} qualified IDs")


def JT_completion_every_flag() -> None:
    """
        In bash, zsh and fish, `<command> -` offers every flag of every command (its own and the global flags it
        inherits, by at least one of its aliases) and nothing else, and every flag whose value has fixed choices
        offers all of them.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            for chain in ROOT_COMMAND.walk():
                command = chain[-1]
                words: list[str] = ["jccs", *(item.name for item in chain[1:])]
                flags = [*command.flags, *(flag for ancestor in chain[:-1] for flag in ancestor.flags if flag.inherited and not command.find_flag(flag.tokens[0]))]
                offered: set[str] = set(_complete(shell, [*words, "-"], cwd).split())
                missing: list[str] = [flag.tokens[-1] for flag in flags if not set(flag.tokens) & offered]
                unknown: set[str] = offered - {token for flag in flags for token in flag.tokens}
                Assertion(not missing and not unknown, f"{shell} {' '.join(words)}: missing {missing}, unknown {sorted(unknown)}")
                for flag in flags:
                    choices = flag.values[0].choices if flag.values else None
                    if choices:
                        values: set[str] = set(_complete(shell, [*words, flag.tokens[-1], ""], cwd).split())
                        Assertion(set(choices) <= values, f"{shell} {' '.join(words)} {flag.tokens[-1]}: {sorted(choices)} not all offered ({sorted(values)})")


# A custom rule file: category and name from its place, code and title from the arguments.
CUSTOM_RULE_TEXT: str = "[rule]\nschema = 4\nid = {category}/{name}\ncode = {code}\ntitle = {title}\nseverity = minor\n"


def JT_completion_custom_rules() -> None:
    """
        The custom rules of the project are read at completion time, in bash, zsh and fish, only when the word
        names one: `project:` gives their qualified IDs, a code prefix no built-in ruleset uses (`PRJ-`, or the
        `[rules] custom_prefix` of the project) gives their codes; `[paths] rules_dir` is followed, from a sub-folder
        of the project too. An empty word, a built-in prefix (`C-`) and a folder outside any project offer no custom
        rule.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve() / "demo"
        (root / "src").mkdir(parents=True)
        (root / ".JCCS" / "team_rules" / "team").mkdir(parents=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nversion = 3\n\n[paths]\nrules_dir = team_rules\n\n[rules]\ncustom_prefix = TEAM-\n", encoding="utf-8")
        (root / ".JCCS" / "team_rules" / "team" / "no_todo.ini").write_text(CUSTOM_RULE_TEXT.format(category="team", name="no_todo", code="TEAM-1", title="No TODO"), encoding="utf-8")
        (root / ".JCCS" / "team_rules" / "team" / "plain.ini").write_text(CUSTOM_RULE_TEXT.format(category="team", name="plain", code="", title="Plain"), encoding="utf-8")
        (root / ".JCCS" / "team_rules" / "team" / "moved.ini").write_text(CUSTOM_RULE_TEXT.format(category="other", name="moved", code="TEAM-2", title="Misplaced"), encoding="utf-8")
        outside: Path = Path(directory).resolve() / "elsewhere"
        outside.mkdir()
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            Assertion.eq(_complete(shell, ["jccs", "rule", "--show", "TEAM"], root / "src"), "TEAM-1", f"{shell}: custom code")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--show", "project:"], root / "src"), "project:team/no_todo project:team/plain", f"{shell}: qualified IDs")
            Assertion.eq(_complete(shell, ["jccs", "check", "-R", "project:team/p"], root), "project:team/plain", f"{shell}: -R")
            Assertion.eq(_complete(shell, ["jccs", "explain", "TEAM-"], root), "TEAM-1", f"{shell}: explain")
            Assertion("TEAM-1" not in _complete(shell, ["jccs", "rule", "--show", ""], root).split(), f"{shell}: empty word read the project")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--show", "C-F4"], root), "C-F4", f"{shell}: built-in prefix")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--show", "TEAM"], outside), "", f"{shell}: outside a project")


def JT_completion_addons() -> None:
    """
        A script generated with installed addons (plan 18, section 11.9) lists them in a `# Addons:` line, completes
        their names after `addons --show` and `addons --check`, their languages after `rule --language`, and their
        presets after `init --preset`, in bash, zsh and fish; `completion_addons` reads them from the manifests;
        without addon the script has no `# Addons:` line.

        Returns
        ----------
        None
            Nothing.
    """
    addons: CompletionAddons = CompletionAddons((("alpha", "1.2.0", "Alpha."), ("beta", "0.1.0", "Beta.")), ("alpha",), (("alpha:strict", "Strict alpha."),))
    for shell in Shell:
        Assertion("\n# Addons: alpha 1.2.0, beta 0.1.0\n" in generate_completion(ROOT_COMMAND, shell, addons), f"{shell.value} header")
        Assertion("# Addons:" not in generate_completion(ROOT_COMMAND, shell), f"{shell.value} vanilla header")
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(cwd / "none")}
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            Assertion.eq(_complete(shell, ["jccs", "addons", "--show", ""], cwd, env, addons), "alpha beta", f"{shell} --show")
            Assertion.eq(_complete(shell, ["jccs", "addons", "--check", "b"], cwd, env, addons), "beta", f"{shell} --check operand")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--language", ""], cwd, env, addons), "alpha c make", f"{shell} --language")
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", ""], cwd, env, addons), "alpha:strict epitech gnu linux none", f"{shell} --preset")
    from sources.setup.addons import completion_addons
    from tests.JT.ADDONS.sandbox import addon_sandbox
    from tests.JT.APPLICATION.addon_fixtures import fake_with_presets

    with addon_sandbox() as sandbox, tempfile.TemporaryDirectory() as directory:
        candidates = sandbox.candidates(fake_with_presets(sandbox, "demo"), sandbox.minimal("broken", api="2"))
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, Path(directory), addon_candidates=candidates)
        found: CompletionAddons = completion_addons(services)
        Assertion.eq((found.addons, found.languages), ((("demo", "1.2.0", "Test addon of the API group."),), ("demo",)), "from manifests (invalid skipped)")
        Assertion.eq(found.presets, (("demo:relaxed", "The demo rules with the default settings."), ("demo:strict", "Every demo rule, no tolerance.")), "presets")
        Assertion.eq(completion_addons(services, no_addons=True), NO_ADDONS, "--no-addons")
        Assertion.eq(completion_addons(Services(io.StringIO(), io.StringIO(), io.StringIO(), {"JCCS_DISABLE_ADDONS": "1"}, Path(directory), addon_candidates=candidates)),
                     NO_ADDONS, "JCCS_DISABLE_ADDONS")


def JT_completion_addon_rules() -> None:
    """
        A script generated with installed addons embeds their rules (plan 18, section 11.9): codes and qualified IDs
        after `check -R` and `explain`, their categories after `rule --create`, their `<package>:<set>/<category>`
        groups after `check -R`, and their rulesets after `--ruleset`; an addon code already used by a built-in rule
        is offered as its qualified ID. `completion_addons` reads the rule and ruleset files of the data directory
        without importing the frontend; a script without addon is the vanilla one.

        Returns
        ----------
        None
            Nothing.
    """
    import sys

    from sources.cli.completion import completion_rules

    rules: tuple[RuleCompletion, ...] = (RuleCompletion("alpha:pep8/naming/function_name", "PY-N1", "Function names"),
                                          RuleCompletion("alpha:pep8/naming/borrowed", "C-F4", "Borrowed code"))
    addons: CompletionAddons = CompletionAddons((("alpha", "1.2.0", "Alpha."),), ("alpha",), (), rules, (("pep8", "alpha", "PEP 8"),), ("PY-",))
    Assertion.eq(completion_rules(addons)[-2:], (rules[0], RuleCompletion("alpha:pep8/naming/borrowed", "alpha:pep8/naming/borrowed", "Borrowed code")),
                 "codes offered once")
    Assertion.eq(completion_rules(NO_ADDONS), builtin_rule_details(), "vanilla rules")
    for shell in Shell:
        Assertion.eq(generate_completion(ROOT_COMMAND, shell, CompletionAddons()), generate_completion(ROOT_COMMAND, shell), f"{shell.value} vanilla script")
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(cwd / "none")}
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                continue
            Assertion.eq(_complete(shell, ["jccs", "check", "-R", "PY-"], cwd, env, addons), "PY-N1", f"{shell} -R code")
            Assertion.eq(_complete(shell, ["jccs", "explain", "PY"], cwd, env, addons), "PY-N1", f"{shell} explain code")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--create", "nam"], cwd, env, addons), "naming", f"{shell} --create category")
            Assertion.eq(_complete(shell, ["jccs", "check", "-R", "alpha:pep8/naming/f"], cwd, env, addons), "alpha:pep8/naming/function_name", f"{shell} -R id")
            Assertion("alpha:pep8/naming" in _complete(shell, ["jccs", "check", "-R", "alpha:"], cwd, env, addons).split(), f"{shell} -R group")
            Assertion.eq(_complete(shell, ["jccs", "check", "--ruleset", "pe"], cwd, env, addons), "pep8", f"{shell} --ruleset")
            Assertion.eq(_complete(shell, ["jccs", "check", "--ruleset", "alpha="], cwd, env, addons), "alpha=pep8", f"{shell} --ruleset language")
            Assertion.eq(_complete(shell, ["jccs", "explain", "PY"], cwd, env), "", f"{shell} vanilla explain")
    from sources.setup.addons import completion_addons
    from tests.JT.ADDONS.sandbox import addon_sandbox

    with addon_sandbox() as sandbox, tempfile.TemporaryDirectory() as directory:
        candidates = sandbox.candidates(sandbox.fake_with_rules("fake"))
        package: str = sandbox.packages[-1]
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, Path(directory), addon_candidates=candidates)
        found: CompletionAddons = completion_addons(services)
        Assertion.eq((found.rules, found.rulesets, found.code_prefixes),
                     ((RuleCompletion("fake:fakelang/lines/marker", "FL-L1", "Marker"), RuleCompletion("fake:fakeset/lines/long_lines", "FK-L1", "Long lines")),
                      (("fakelang", "fake", "Fake language rules"), ("fakeset", "make", "Fake Makefile rules")), ("FK-", "FL-")), "from the data directory")
        Assertion(f"{package}.frontend" not in sys.modules and f"{package}.primitives" not in sys.modules, "frontend or primitives imported")
        script: str = generate_completion(ROOT_COMMAND, Shell.BASH, found)
        Assertion("'FL-L1 fake:fakelang/lines/marker\t\tMarker'" in script and "fake=fakelang" in script, "embedded in the script")


# Zsh harness printing the requirement messages: `_message` and `_description` print their text ("message=...",
# "label=...") instead of nothing.
ZSH_MESSAGE_HARNESS: str = ZSH_HARNESS.replace("_message() { :; }", '_message() { print -r -- "message=${@[-1]}"; }').replace(
    "_description() { [[ $1 == -V ]] && shift; set -A $2; }", '_description() { [[ $1 == -V ]] && shift; print -r -- "label=${@[-1]}"; set -A $2; }'
)

# Addon rule with an enum and a bool argument (`-S <rule> <arg> <value>` completes their values).
ENUM_RULE: RuleCompletion = RuleCompletion(
    "alpha:pep8/naming/suffixes", "PY-S1", "File suffixes",
    (ArgumentCompletion("style", ("consistent", "fixed"), "one of consistent, fixed"), ArgumentCompletion("strict", ("true", "false"), "true or false")),
)


def _zsh_messages(words: list[str], cwd: Path, env: dict[str, str] | None = None, addons: CompletionAddons = NO_ADDONS) -> list[str]:
    """
        Run a zsh completion and keep the requirement texts it shows.

        Parameters
        ----------
        words : list[str]
            Words of the command line (the last one is being completed).
        cwd : Path
            Directory of the shell.
        env : dict[str, str] | None
            Extra environment variables of the shell (default: none).
        addons : CompletionAddons
            Installed addons embedded in the script (default: none).

        Returns
        ----------
        list[str]
            The "label=..." and "message=..." lines.
    """
    script: Path = cwd / "messages.zsh"
    script.write_text(generate_completion(ROOT_COMMAND, Shell.ZSH, addons), encoding="utf-8")
    harness: Path = cwd / "messages-harness.zsh"
    harness.write_text(ZSH_MESSAGE_HARNESS, encoding="utf-8")
    output: str = subprocess.run(["zsh", "-f", str(harness), str(script), *words], cwd=cwd, capture_output=True, text=True, check=False,
                                 env={"HOME": str(cwd), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), **(env or {})}).stdout
    return [line for line in output.splitlines() if line.startswith(("label=", "message="))]


def JT_completion_value_kinds() -> None:
    """
        Every flag value has a completion kind (no free `text` value is left): free values get a `values:` kind with
        the requirement of their ValueSpec (or of its converter), `-S` and `rule --set` complete the rule arguments,
        `rule --category` the categories; the rule arguments are read from the rule files with their requirement.

        Returns
        ----------
        None
            Nothing.
    """
    commands = collect_commands(ROOT_COMMAND)
    flags = {(command.name, flag.tokens[-1]): flag for command in commands for flag in command.flags}
    Assertion.eq([key for key, flag in flags.items() if KIND_TEXT in flag.kinds], [], "free text values left")
    Assertion.eq(flags[("check", "--parallel")].kinds, (KIND_VALUES_PREFIX + "check.parallel",), "--parallel kind")
    Assertion.eq(flags[("check", "--parallel")].requirements, ("number >= 1 or auto",), "--parallel requirement")
    Assertion.eq(flags[("check", "--max-errors")].requirements, ("number >= 0",), "--max-errors requirement")
    Assertion.eq(flags[("history", "--limit")].requirements, ("number >= 0, 0 for all",), "--limit requirement")
    Assertion.eq(flags[("check", "--override")].kinds, ("rule", "rule-argument", "rule-value"), "-S kinds")
    Assertion.eq(flags[("rule", "--set")].kinds, ("rule", "rule-argument", "rule-value"), "--set kinds")
    Assertion.eq(flags[("rule", "--category")].kinds, ("category",), "--category kind")
    Assertion.eq(flags[("rule", "--create")].kinds, ("category", KIND_VALUES_PREFIX + "rule.create.1"), "--create name kind")
    Assertion.eq(ValueSpec("n", non_negative_int).requirement_text, "number >= 0", "converter requirement")
    Assertion.eq(ValueSpec("n", non_negative_int, requirement="0 to 100").requirement_text, "0 to 100", "explicit requirement")
    Assertion.eq(ValueSpec("word").requirement_text, "word", "metavar as requirement")
    Assertion.eq(argument_requirement(ArgumentType.INT, "1"), "integer >= 1", "int minimum")
    Assertion.eq(argument_requirement(ArgumentType.FLOAT, "0", "1.0"), "number, 0 to 1", "float bounds")
    Assertion.eq(argument_requirement(ArgumentType.LIST, "0", "", (), ArgumentType.INT), "comma-separated list of integer >= 0", "list items")
    Assertion.eq(argument_requirement(ArgumentType.ENUM, choices=("a", "b")), "one of a, b", "enum choices")
    rule = next(rule for rule in builtin_rule_details() if rule.code == "C-F4")
    Assertion.eq(rule.arguments, (ArgumentCompletion("max_lines", (), "integer >= 1"),), "arguments of C-F4")
    with tempfile.TemporaryDirectory() as directory:
        Assertion.eq(jartest_groups(Path(directory)), (), "JarTest groups without tests/")
    Assertion("APPLICATION" in jartest_groups(), "JarTest groups of the checkout")
    bash: str = generate_completion(ROOT_COMMAND, Shell.BASH, NO_ADDONS)
    zsh: str = generate_completion(ROOT_COMMAND, Shell.ZSH, NO_ADDONS)
    fish: str = generate_completion(ROOT_COMMAND, Shell.FISH, NO_ADDONS)
    for name, script in (("bash", bash), ("zsh", zsh)):
        Assertion("_jccs_values() {" in script and "_jccs_value_rows() {" in script and "_jccs_rule_arguments() {" in script, f"{name}: value functions missing")
        Assertion("values:*)" in script and "rule-argument)" in script and "rule-value)" in script, f"{name}: new kinds not handled")
        Assertion("'C-F4'|'jccs:epitech/functions/number_of_lines'" in script, f"{name}: rule arguments not embedded")
    Assertion("function __jccs_values" in fish and "__jccs_after 2 -S --override" in fish and "__jccs_after 3 -s --set" in fish, "fish value functions missing")
    Assertion("(progressive adoption) [number >= 0]" in fish, "fish requirement in the description")


def JT_completion_values() -> None:
    """
        In bash, zsh and fish: `--parallel` offers `auto` then 1 to the CPU count, `--rollback` `latest` and the fix
        journals of the project (newest first, from a subfolder too), `--changed-only` `:staged`, `HEAD` and the
        branches and tags, `rule --category` the categories, `-S <rule>` the arguments of the rule and
        `-S <rule> <arg>` the values of an enum or bool argument, `history --since` the durations and today's date,
        `watch --interval` its suggestions, and a free number offers nothing.

        Returns
        ----------
        None
            Nothing.
    """
    cpus: str = subprocess.run(["sh", "-c", "nproc 2>/dev/null || getconf _NPROCESSORS_ONLN"], capture_output=True, text=True, check=False).stdout.strip() or "1"
    today: str = subprocess.run(["date", "+%F"], capture_output=True, text=True, check=False).stdout.strip()
    addons: CompletionAddons = CompletionAddons((("alpha", "1.0.0", "Alpha."),), ("alpha",), (), (ENUM_RULE,), (("pep8", "alpha", "PEP 8"),), ("PY-",))
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
        cwd = Path(directory)
        outside = Path(elsewhere)
        journals: Path = cwd / ".JCCS" / "fix-journal"
        for name in ("20261210T101010Z-abc123", "20261211T090000Z-def456", "notes"):
            (journals / name).mkdir(parents=True)
        (cwd / "src").mkdir()
        git: list[str] = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "init", "-q", "-b", "main"], cwd=cwd, check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "first"], cwd=cwd, check=True)
        subprocess.run([*git, "branch", "feature"], cwd=cwd, check=True)
        subprocess.run([*git, "tag", "v1.0"], cwd=cwd, check=True)
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(cwd / "none")}
        for shell in ("bash", "zsh", "fish"):
            if shutil.which(shell) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            Assertion.eq(_complete(shell, ["jccs", "check", "-p", ""], cwd, env).split(), sorted(["auto", *(str(index) for index in range(1, int(cpus) + 1))]), f"{shell} --parallel")
            Assertion.eq(_complete(shell, ["jccs", "watch", "--parallel", "a"], cwd, env), "auto", f"{shell} --parallel prefix")
            Assertion.eq(_complete(shell, ["jccs", "check", "--rollback", ""], cwd, env), "20261210T101010Z-abc123 20261211T090000Z-def456 latest", f"{shell} --rollback")
            Assertion.eq(_complete(shell, ["jccs", "check", "--rollback", "2026121"], cwd / "src", env), "20261210T101010Z-abc123 20261211T090000Z-def456", f"{shell} --rollback in a subfolder")
            Assertion.eq(_complete(shell, ["jccs", "check", "--rollback", ""], outside, env), "latest", f"{shell} --rollback outside a project")
            Assertion.eq(_complete(shell, ["jccs", "check", "--changed-only", ""], cwd, env), ":staged HEAD HEAD~1 feature main v1.0", f"{shell} --changed-only")
            Assertion.eq(_complete(shell, ["jccs", "watch", "--changed-only", "fe"], cwd, env), "feature", f"{shell} --changed-only branch")
            Assertion("functions" in _complete(shell, ["jccs", "rule", "--category", ""], cwd, env).split(), f"{shell} --category")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--category", "head"], cwd, env), "header_files", f"{shell} --category prefix")
            Assertion.eq(_complete(shell, ["jccs", "check", "-S", "C-F4", ""], cwd, env), "max_lines", f"{shell} -S arguments")
            Assertion.eq(_complete(shell, ["jccs", "check", "-S", "jccs:epitech/functions/number_of_columns", ""], cwd, env), "max_columns tab_width", f"{shell} -S arguments by ID")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--set", "C-F4", "max_lines", ""], cwd, env), "", f"{shell} --set int value")
            Assertion.eq(_complete(shell, ["jccs", "check", "-S", "PY-S1", ""], cwd, env, addons), "strict style", f"{shell} -S addon arguments")
            Assertion.eq(_complete(shell, ["jccs", "check", "-S", "PY-S1", "style", ""], cwd, env, addons), "consistent fixed", f"{shell} -S enum values")
            Assertion.eq(_complete(shell, ["jccs", "rule", "--set", "alpha:pep8/naming/suffixes", "strict", "t"], cwd, env, addons), "true", f"{shell} --set bool value")
            Assertion.eq(_complete(shell, ["jccs", "history", "--since", ""], cwd, env).split(), sorted(["30m", "12h", "1d", "7d", "2w", "30d", today]), f"{shell} --since")
            Assertion.eq(_complete(shell, ["jccs", "watch", "--interval", ""], cwd, env), "0.1 0.2 0.5 1 10 2 5", f"{shell} --interval")
            Assertion.eq(_complete(shell, ["jccs", "test", "--filter", "selftest/r"], cwd, env), "selftest/rules", f"{shell} test --filter")
            Assertion.eq(_complete(shell, ["jccs", "addons", "--filter", "addons/alpha/r"], cwd, env, addons), "addons/alpha/rules", f"{shell} addons --filter")
            Assertion.eq(_complete(shell, ["jccs", "check", "--max-errors", ""], cwd, env), "", f"{shell} free number")


def JT_completion_requirements() -> None:
    """
        Zsh shows the requirement of a free value (`_message`), with the CPU count for `--parallel` and the type of
        the argument for `-S <rule> <arg>`; bash offers nothing for a free number; fish adds the requirement to the
        flag description.

        Returns
        ----------
        None
            Nothing.
    """
    cpus: str = subprocess.run(["sh", "-c", "nproc 2>/dev/null || getconf _NPROCESSORS_ONLN"], capture_output=True, text=True, check=False).stdout.strip() or "1"
    unit: str = "CPU" if cpus == "1" else "CPUs"
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        Assertion.eq(_zsh_messages(["jccs", "check", "--max-errors", ""], cwd), ["label=number >= 0", "message=number >= 0"], "zsh --max-errors")
        Assertion.eq(_zsh_messages(["jccs", "check", "-p", ""], cwd), [f"label=number >= 1 or auto ({cpus} {unit})"], "zsh --parallel label")
        Assertion.eq(_zsh_messages(["jccs", "score", "--fail-under", "1"], cwd)[-1], "message=score, 0 to 100", "zsh --fail-under")
        Assertion.eq(_zsh_messages(["jccs", "check", "-S", "C-F4", "max_lines", ""], cwd)[-1], "message=max_lines: integer >= 1", "zsh -S value")
        Assertion.eq(_zsh_messages(["jccs", "check", "-S", "PRJ-9", ""], cwd)[-1], "message=argument of the rule (none known)", "zsh -S unknown rule")
        Assertion.eq(_zsh_messages(["jccs", "check", "--timeout", ""], cwd)[-1], "message=seconds > 0", "zsh --timeout")
        if shutil.which("fish") is not None:
            script: Path = cwd / "completion.fish"
            script.write_text(generate_completion(ROOT_COMMAND, Shell.FISH), encoding="utf-8")
            output: str = subprocess.run(["fish", "--no-config", "-c", f"source {script}; complete -C 'jccs check --max-e'"], cwd=cwd, capture_output=True, text=True, check=False,
                                         env={"HOME": str(cwd), "PATH": "/usr/bin:/bin"}).stdout
            Assertion("--max-errors\tAllow up to N counted findings before failing (progressive adoption) [number >= 0]" in output, f"fish requirement: {output!r}")


# Canned answers of the release sources for `update --pin` (never the real network): PyPI JSON and GitHub releases,
# each with a pre-release that must not be offered.
RELEASE_ANSWERS: dict[str, str] = {
    "pypi": '{"info": {"version": "3.2.0"}, "releases": {"2.10.0": [], "3.1.0": [], "3.2.0": [{"size": 1}], "3.3.0rc1": []}}',
    "github": '[{"tag_name": "v3.2.0", "prerelease": false}, {"tag_name": "v2.10.0"}, {"tag_name": "v3.1.0"}, {"tag_name": "v3.3.0-beta.1"}]',
}


def JT_completion_release_versions() -> None:
    """
        `update --pin` offers `latest` and the stable versions of the release source of the installation (PyPI JSON
        or GitHub releases, through a stub `curl` on the PATH), newest first, cached for 10 minutes; the base URL
        follows `JCCS_PYPI_URL`; when the fetch fails, zsh shows `failed to fetch versions` and no shell prints an
        error. A git checkout reads the tags of its remote.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.cli.completion as completion

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        Assertion.eq(completion.release_method(root, root / "none.json"), "pypi", "PyPI by default")
        (root / "build_info.json").write_text('{"source": "github-release"}', encoding="utf-8")
        Assertion.eq(completion.release_method(root, root / "build_info.json"), "github", "standalone binary")
        (root / ".git").mkdir()
        Assertion.eq(completion.release_method(root, root / "build_info.json"), "git", "git checkout")
    original = completion.release_method
    try:
        for method, answer in RELEASE_ANSWERS.items():
            completion.release_method = lambda *_, chosen=method: chosen
            with tempfile.TemporaryDirectory() as directory:
                cwd = Path(directory)
                stub: Path = cwd / "bin"
                stub.mkdir()
                (cwd / "answer.json").write_text(answer, encoding="utf-8")
                curl: Path = stub / "curl"
                env: dict[str, str] = {"PATH": f"{stub}:{os.environ.get('PATH', '/usr/bin:/bin')}", "JCCS_PYPI_URL": "https://mirror.example/pypi"}
                for shell in ("bash", "zsh", "fish"):
                    if shutil.which(shell) is None:
                        Assertion(True, f"{shell} not installed: skipped")
                        continue
                    curl.write_text('#!/bin/sh\necho "$@" >> "$HOME/curl.log"\ncat "$HOME/answer.json"\n', encoding="utf-8")
                    curl.chmod(0o755)
                    shutil.rmtree(cwd / ".cache", ignore_errors=True)
                    (cwd / "curl.log").write_text("", encoding="utf-8")
                    Assertion.eq(_complete(shell, ["jccs", "update", "--pin", ""], cwd, env), "2.10.0 3.1.0 3.2.0 latest", f"{method} {shell} --pin")
                    Assertion.eq(_complete(shell, ["jccs", "update", "--pin", "3."], cwd, env), "3.1.0 3.2.0", f"{method} {shell} --pin cached")
                    calls: list[str] = (cwd / "curl.log").read_text(encoding="utf-8").splitlines()
                    Assertion.eq(len(calls), 1, f"{method} {shell}: list not cached ({calls})")
                    Assertion("--max-time 2" in calls[0], f"{method} {shell}: no time limit ({calls})")
                    if method == "pypi":
                        Assertion(calls[0].endswith("https://mirror.example/pypi/jarbin-c-coding-style/json"), f"{shell}: JCCS_PYPI_URL ignored ({calls})")
                    curl.write_text("#!/bin/sh\necho 'curl: (28) timeout' >&2\nsleep 1\nexit 28\n", encoding="utf-8")
                    shutil.rmtree(cwd / ".cache", ignore_errors=True)
                    Assertion.eq(_complete(shell, ["jccs", "update", "--pin", ""], cwd, env), "latest", f"{method} {shell}: fetch failure")
                script: Path = cwd / "order.bash"
                script.write_text(generate_completion(ROOT_COMMAND, Shell.BASH), encoding="utf-8")
                curl.write_text('#!/bin/sh\ncat "$HOME/answer.json"\n', encoding="utf-8")
                shutil.rmtree(cwd / ".cache", ignore_errors=True)
                order = subprocess.run(["bash", "-c", 'source "$1"; _jccs_releases', "_", str(script)], cwd=cwd, capture_output=True, text=True, check=False,
                                       env={"HOME": str(cwd), **env})
                Assertion.eq((order.stdout.split(), order.stderr), (["3.2.0", "3.1.0", "2.10.0"], ""), f"{method}: newest first")
                if shutil.which("zsh") is not None:
                    shutil.rmtree(cwd / ".cache", ignore_errors=True)
                    Assertion.eq(_zsh_messages(["jccs", "update", "--pin", ""], cwd, env), ["label=version, e.g. 3.3.0"], f"{method} zsh label")
                    curl.write_text("#!/bin/sh\nexit 7\n", encoding="utf-8")
                    shutil.rmtree(cwd / ".cache", ignore_errors=True)
                    Assertion.eq(_zsh_messages(["jccs", "update", "--pin", ""], cwd, env), ["label=version, e.g. 3.3.0 (failed to fetch versions: offline?)"], f"{method} zsh failure")
    finally:
        completion.release_method = original


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/completion.py.
JTT_JCCS_APPLICATION_Completion: JarTest = JarTest()
JTT_JCCS_APPLICATION_Completion.fetch()
require(JTT_JCCS_APPLICATION_Completion, "JT_completion_zsh_compsys", program_command("zsh"))
require(JTT_JCCS_APPLICATION_Completion, "JT_completion_zsh_aliases", program_command("zsh"))
require(JTT_JCCS_APPLICATION_Completion, "JT_completion_values", program_command("git"))
require(JTT_JCCS_APPLICATION_Completion, "JT_completion_requirements", program_command("zsh"))

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Completion.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Completion))
