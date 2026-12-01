import shutil
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.completion import _safe, builtin_rule_names, collect_commands, generate_completion
from sources.constants import ROOT_COMMAND
from sources.enums import Shell
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import expect_error, suite_exit_code


# Bash harness: completes the words given as arguments and prints the candidates on one line.
BASH_HARNESS: str = """
source "$1"; shift
COMP_WORDS=("$@"); COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); COMPREPLY=()
_jccs
printf '%s\\n' "${COMPREPLY[*]}"
"""

# Zsh harness: same, with compadd and _files replaced by printers.
ZSH_HARNESS: str = """
compadd() { shift; local word; for word in "$@"; do [[ $word == ${words[CURRENT]}* ]] && print -r -- "$word"; done; }
_files() { print -r -- ${words[CURRENT]}*(N); }
compdef() { :; }
source "$1"; shift
words=("$@"); CURRENT=$#words
_jccs
"""


def _complete(shell: str, words: list[str], cwd: Path) -> str:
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
        output: str = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, env={"HOME": str(cwd), "PATH": "/usr/bin:/bin"}).stdout
        return " ".join(sorted(entry.split("\t")[0] for entry in output.splitlines()))
    harness: Path = cwd / f"harness.{shell}"
    harness.write_text(BASH_HARNESS if shell == "bash" else ZSH_HARNESS, encoding="utf-8")
    arguments: list[str] = ["bash", str(harness)] if shell == "bash" else ["zsh", "-f", str(harness)]
    output = subprocess.run([*arguments, str(script), *words], cwd=cwd, capture_output=True, text=True, check=False).stdout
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
    ]
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        (cwd / "src").mkdir()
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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/completion.py.
JTT_JCCS_APPLICATION_Completion: JarTest = JarTest()
JTT_JCCS_APPLICATION_Completion.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Completion.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Completion))
