import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.completion import _safe, builtin_rule_details, builtin_rule_names, collect_commands, generate_completion
from sources.constants import BACKUP_ORIGIN_FILE_NAME, PROJECT_BACKUPS_DIRECTORY_NAME, ROOT_COMMAND, UI_THEME_NAMES
from sources.enums import Shell
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import expect_error, suite_exit_code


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


def _complete(shell: str, words: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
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

        Returns
        ----------
        str
            Candidates separated by spaces.
    """
    script: Path = cwd / f"completion.{shell}"
    script.write_text(generate_completion(ROOT_COMMAND, Shell(shell)), encoding="utf-8")
    if shell == "fish":
        line: str = " ".join(words)
        command: list[str] = ["fish", "--no-config", "-c", f"source {script}; complete -C '{line}'"]
        output: str = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": "/usr/bin:/bin", **(env or {})}).stdout
        return " ".join(sorted(entry.split("\t")[0] for entry in output.splitlines()))
    harness: Path = cwd / f"harness.{shell}"
    harness.write_text(BASH_HARNESS if shell == "bash" else ZSH_HARNESS, encoding="utf-8")
    arguments: list[str] = ["bash", str(harness)] if shell == "bash" else ["zsh", "-f", str(harness)]
    output = subprocess.run([*arguments, str(script), *words], cwd=cwd, capture_output=True, text=True, check=False, env={**os.environ, **(env or {})}).stdout
    return " ".join(sorted(output.split()))


def JT_completion_generation() -> None:
    """
        `--completion` prints a script for each shell, generated from the specifications.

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
    Assertion("number_of_lines" in builtin_rule_names()["functions"], "rule names missing")
    Assertion(("goto", "C-C3 goto") in builtin_rule_details()["control_structures"], "rule description missing")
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
        Each installed shell completes subcommands, flags, choices, categories, rule names and files, and never
        runs words typed on the command line.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[list[str], str]] = [
        (["jccs", "ch"], "check"),
        (["jccs", "--completion", ""], "bash fish zsh"),
        (["jccs", "check", "--fail-on", "m"], "major minor"),
        (["jccs", "rule", "--show", "control_structures", ""], "conditional_branching goto ternary_operators"),
        (["jccs", "check", "sr"], "src"),
        (["jccs", "check", "--min-severity", ""], "fatal info major minor"),
        (["jccs", "check", "--cache", ""], "src"),
        (["jccs", "check", "--no-"], "--no-backup --no-cache --no-color --no-history --no-log"),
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
            flags: str = _complete(shell, ["jccs", "check", "-R", "functions", "number_of_lines", "--fa"], cwd)
            Assertion.eq(flags, "--fail-on", f"{shell}: flag after a variadic group")
            _complete(shell, ["jccs", "check", f"$(touch {canary})", ""], cwd)
            Assertion(not canary.exists(), f"{shell}: command line executed")


# Zsh driver: starts an interactive zsh with compinit and the script in $fpath, types the words given as
# argument followed by a tab, and prints what the terminal shows.
ZSH_COMPSYS_DRIVER: str = """
zmodload zsh/zpty || exit 3
zpty -b z "env HOME=$1 ZDOTDIR=$1 TERM=dumb zsh -f -i"
zpty -w z "PS1='> '; fpath=($1/functions \\$fpath); autoload -Uz compinit; compinit -u -D; jccs() { :; }; cd $1/project; print READY"
zpty -r -m z out '*READY*'
sleep 0.5
zpty -r -t z out
zpty -w -n z "$2"$'\\t'
sleep 1.5
while zpty -r -t z out; do print -rn -- "$out"; done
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
    if shutil.which("zsh") is None:
        Assertion(True, "zsh not installed: skipped")
        return
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        (home / "functions").mkdir()
        (home / "project" / "src").mkdir(parents=True)
        (home / "functions" / "_jccs").write_text(generate_completion(ROOT_COMMAND, Shell.ZSH), encoding="utf-8")
        driver: Path = home / "driver.zsh"
        driver.write_text(ZSH_COMPSYS_DRIVER, encoding="utf-8")
        result = subprocess.run(["zsh", "-f", str(driver), str(home), "jccs check "], capture_output=True, text=True, check=False, timeout=30)
        if result.returncode == 3:
            Assertion(True, "zsh/zpty not available: skipped")
            return
        screen: str = result.stdout + result.stderr
        Assertion("no matches found" not in screen and "(eval)" not in screen, f"zsh completion error: {screen!r}")
        Assertion("jccs check src/" in screen, f"file not completed: {screen!r}")
        menu = subprocess.run(["zsh", "-f", str(driver), str(home), "jccs -"], capture_output=True, text=True, check=False, timeout=30)
        plain: str = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", menu.stdout + menu.stderr)
        Assertion("-- option --" in plain, f"zsh group header missing: {plain!r}")
        Assertion(re.search(r"-v, --version +Print program name", plain) is not None, f"zsh aliases or description missing: {plain!r}")
        Assertion(re.search(r"--completion <bash\|zsh\|fish> +Print a shell completion script", plain) is not None, f"zsh hint missing: {plain!r}")
        Assertion("\x1b[1;36m--completion" in menu.stdout, "zsh default colors missing")


def JT_completion_descriptions() -> None:
    """
        Bash shows one described line per candidate when several match, and the bare word when one matches; fish
        describes rules and categories.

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
            rules = subprocess.run(["bash", "-c", harness, "_", str(script), "jccs", "rule", "--show", "control_structures", "go"], capture_output=True, text=True, check=False).stdout.splitlines()
            Assertion.eq(rules, ["goto"], "bash rule")
        if shutil.which("fish") is not None:
            assert_fish: Path = cwd / "completion.fish"
            assert_fish.write_text(generate_completion(ROOT_COMMAND, Shell.FISH), encoding="utf-8")
            command: list[str] = ["fish", "--no-config", "-c", f"source {assert_fish}; complete -C 'jccs rule --show control_structures go'; complete -C 'jccs check -R func'"]
            output: str = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": "/usr/bin:/bin"}).stdout
            Assertion("goto\tC-C3 goto" in output, f"fish rule description: {output!r}")
            Assertion(re.search(r"functions\t[0-9]+ rules", output) is not None, f"fish category description: {output!r}")


def JT_completion_zsh_aliases() -> None:
    """
        Zsh adds one match per flag (the first alias matching the typed prefix), never its other aliases: menu
        selection would list them on an extra line.

        Returns
        ----------
        None
            Nothing.
    """
    if shutil.which("zsh") is None:
        Assertion(True, "zsh not available: skipped")
        return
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
        In zsh, the flags `watch` reuses from `check` are offered in their own group (`-- check option --`), after the
        group of its own flags; bash and fish offer them all, unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    if shutil.which("zsh") is None:
        return
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        script: Path = cwd / "completion.zsh"
        script.write_text(generate_completion(ROOT_COMMAND, Shell.ZSH), encoding="utf-8")
        harness: Path = cwd / "harness.zsh"
        harness.write_text(ZSH_HARNESS.replace('_description() { [[ $1 == -V ]] && shift; set -A $2; }',
                                               '_description() { [[ $1 == -V ]] && shift; set -A $2; print -r -- "group:$3"; }'), encoding="utf-8")
        output: list[str] = subprocess.run(["zsh", "-f", str(harness), str(script), "jccs", "watch", "--"], cwd=cwd, capture_output=True,
                                           text=True, check=False).stdout.split()
        Assertion("group:option" in output and "group:check" in output and output[output.index("group:check") + 1] == "option", f"groups: {output}")
        own: list[str] = output[output.index("group:option") + 1:output.index("group:check")]
        shared: list[str] = output[output.index("option", output.index("group:check")) + 1:]
        Assertion("--interval" in own and "--fail-on" not in own, f"own group: {own}")
        Assertion("--fail-on" in shared and "--group-by" in shared and "--interval" not in shared, f"check group: {shared}")
        check_output: list[str] = subprocess.run(["zsh", "-f", str(harness), str(script), "jccs", "check", "--"], cwd=cwd, capture_output=True,
                                                 text=True, check=False).stdout.split()
        Assertion("group:check" not in check_output, "check keeps one group")
    Assertion.eq(_complete("bash", ["jccs", "watch", "--fail"], Path(tempfile.gettempdir())), "--fail-on", "bash offers check flags")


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
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", ""], cwd, env), "epitech none relaxed school strict team", f"{shell} --preset")
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", "t"], cwd, env), "team", f"{shell} --preset prefix")
            Assertion.eq(_complete(shell, ["jccs", "init", "--preset", ""], cwd, {"JCCS_GLOBAL_DIR": str(cwd / "none")}), "epitech none relaxed strict", f"{shell} no global presets")


def JT_completion_explain_codes() -> None:
    """
        `jccs explain` completes the built-in codes and the internal codes in bash, zsh and fish.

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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/completion.py.
JTT_JCCS_APPLICATION_Completion: JarTest = JarTest()
JTT_JCCS_APPLICATION_Completion.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Completion.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Completion))
