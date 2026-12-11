import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.enums import PromptShell, PromptSymbols, RunState
from sources.integrations.shell.snippets import render_snippet
from sources.integrations.shell.status import PromptStatus, find_status, parse_status, render_segment
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Header every sample C file starts with (C-G1).
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** sample\n** File description:\n** Sample file.\n*/\n\n"

# A clean source file.
CLEAN_SOURCE: str = HEADER + "int main(void)\n{\n    return 0;\n}\n"

# A source file with one major finding (C-C3 goto) and one minor finding (C-G7 trailing space).
DIRTY_SOURCE: str = HEADER + "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"

# Shell commands that run a hook from a project subdirectory and print the segment variables, by shell. `{snippet}`
# and `{directory}` are replaced; the bash and zsh commands source the snippet twice (it must stay idempotent).
SHELL_RUNS: dict[str, tuple[list[str], str]] = {
    "bash": (["bash", "--norc", "--noprofile", "-c"], (
        "PS1='$ '; source {snippet}; source {snippet}; cd {directory}; (exit 7); _jccs_prompt; kept=$?; "
        "printf '%s|%s|%s|%s|%s\\n' \"$JCCS_PROMPT\" \"$JCCS_PROMPT_FAIL\" \"$kept\" \"${{PS1@P}}\" \"$PROMPT_COMMAND\""
    )),
    "zsh": (["zsh", "-f", "-c"], (
        "PROMPT='$ '; source {snippet}; source {snippet}; cd {directory}; _jccs_prompt; "
        "print -r -- \"$JCCS_PROMPT|$JCCS_PROMPT_FAIL|0|${{(%)PROMPT}}|$precmd_functions\""
    )),
    "fish": (["fish", "--no-config", "-c"], (
        "source {snippet}; cd {directory}; emit fish_prompt; "
        "echo \"$JCCS_PROMPT|$JCCS_PROMPT_FAIL|0|\"(fish_right_prompt)\"|_jccs_prompt\""
    )),
}


def _project(directory: str, files: dict[str, str]) -> Path:
    """
        Create a project (git root marker plus files).

        Parameters
        ----------
        directory : str
            Temporary directory.
        files : dict[str, str]
            Content by relative path.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")
    return root


def _status(root: Path) -> list[str]:
    """
        Fields of the status file of a project.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[str]
            The fields, or an empty list without a status file.
    """
    path: Path = root / ".JCCS" / "status"
    return path.read_text(encoding="ascii").split() if path.exists() else []


def JT_prompt_usage() -> None:
    """
        `prompt` needs --shell or --status, never both, and takes no positional argument.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(run_main(["prompt"])[0], 2, "no action accepted")
    Assertion.eq(run_main(["prompt", "--shell", "bash", "--status"])[0], 2, "--shell with --status accepted")
    Assertion.eq(run_main(["prompt", "--shell", "tcsh"])[0], 2, "unknown shell accepted")
    Assertion.eq(run_main(["prompt", "--status", "--symbols", "emoji"])[0], 2, "unknown symbols accepted")
    Assertion.eq(run_main(["prompt", "--status", "src"])[0], 2, "positional argument accepted")
    for shell in PromptShell:
        code, out, _ = run_main(["prompt", "--shell", shell.value])
        Assertion(code == 0 and "_jccs_prompt" in out and f"for {shell.value} " in out, f"no {shell.value} snippet")


def JT_prompt_check_writes_status() -> None:
    """
        `check` writes `.JCCS/status` (state, counted, review, score, epoch, scope), also with --exit-zero, and
        `prompt --status` reads it from any subdirectory.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/main.c": CLEAN_SOURCE})
        Assertion.eq(run_main(["check"], cwd=root)[0], 0, "clean exit code")
        fields: list[str] = _status(root)
        Assertion.eq([fields[0], fields[1], fields[3], fields[5]], ["pass", "0", "100", "full"], "clean status")
        Assertion(fields[2].isdigit() and int(fields[2]) > 0, "review items not counted")
        Assertion(abs(int(fields[4]) - time.time()) < 60, "epoch")
        Assertion.eq(run_main(["prompt", "--status"], cwd=root / "src")[1], "JCCS(✔)\n", "segment from a subdirectory")
        (root / "src" / "main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        Assertion.eq(run_main(["check", "--exit-zero"], cwd=root)[0], 0, "exit-zero")
        fields = _status(root)
        Assertion.eq((fields[0], fields[1], fields[5]), ("fail", "2", "full"), "dirty status")
        Assertion(int(fields[3]) < 100, "score not lowered")
        Assertion.eq(run_main(["prompt", "--status", "--symbols", "ascii"], cwd=root)[1], "JCCS(x 2)\n", "ascii segment")
        run_main(["check", "src/main.c"], cwd=root)
        Assertion.eq(_status(root)[5], "partial", "paths give a partial scope")
        run_main(["check", "src/main.c"], cwd=root)
        run_main(["check"], cwd=root)
        Assertion.eq(_status(root)[5], "full", "full scope")
        run_main(["check", "--only", "jccs:epitech/control_structures/goto"], cwd=root)
        Assertion.eq(_status(root)[5], "partial", "--only gives a partial scope")


def JT_prompt_status_skipped() -> None:
    """
        No status under --ci, for a --stdin buffer or with --fix --diff; an error status after a config error;
        nothing outside a project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/main.c": DIRTY_SOURCE})
        run_main(["check", "--ci"], cwd=root)
        Assertion(not _status(root), "status written under --ci")
        run_main(["check", "--stdin", "--stdin-filename", "src/main.c"], cwd=root)
        Assertion(not _status(root), "status written for --stdin")
        run_main(["check", "--fix", "--diff"], cwd=root)
        Assertion(not _status(root), "status written for --diff")
        (root / ".JCCS" / ".jccs.ini").write_text("[jccs]\nfail_on = never\n", encoding="utf-8")
        Assertion.eq(run_main(["check"], cwd=root)[0], 3, "config error exit code")
        fields: list[str] = _status(root)
        Assertion.eq(fields[:4], ["error", "-", "-", "-"], "error status")
        Assertion.eq(run_main(["prompt", "--status"], cwd=root)[1], "JCCS(!)\n", "error segment")
    with tempfile.TemporaryDirectory() as elsewhere:
        code, out, _ = run_main(["prompt", "--status"], cwd=Path(elsewhere))
        Assertion.eq((code, out), (0, ""), "segment outside a project")


def JT_prompt_segment_rules() -> None:
    """
        Segment of each state and symbol set, stale suffix after one hour, unknown states and extra fields.

        Returns
        ----------
        None
            Nothing.
    """
    now: int = 10_000
    fresh: PromptStatus | None = parse_status(f"fail 12 3 70 {now - 60} full extra fields\n")
    Assertion(fresh is not None, "extra fields refused")
    Assertion.eq(render_segment(fresh, PromptSymbols.UNICODE, now), "JCCS(✘ 12)", "fail segment")
    Assertion.eq(render_segment(PromptStatus(RunState.PASS, "0", now - 3601), PromptSymbols.UNICODE, now), "JCCS(✔~)", "stale")
    Assertion.eq(render_segment(PromptStatus(RunState.PASS, "0", now - 3600), PromptSymbols.ASCII, now), "JCCS(+)", "one hour is fresh")
    Assertion.eq(render_segment(PromptStatus(RunState.ERROR, "-", None), PromptSymbols.NERD, now), "JCCS(\uf071)", "nerd error")
    Assertion(parse_status("bogus 1 2 3 4 full") is None, "unknown state accepted")
    Assertion(parse_status("") is None, "empty line accepted")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "a" / "b").mkdir(parents=True)
        Assertion(find_status(root / "a" / "b") is None, "status found")
        (root / ".JCCS").mkdir()
        (root / ".JCCS" / "status").write_text("pass 0 0 100 1 full\n", encoding="ascii")
        Assertion.eq(find_status(root / "a" / "b"), root / ".JCCS" / "status", "walk-up")


def JT_prompt_snippets_builtins_only() -> None:
    """
        The hooks start no process: no command substitution of an external command, no backquote, no subshell
        call to `date`, `cat`, `stat` or `jccs` (plan 14, section 5.10).

        Returns
        ----------
        None
            Nothing.
    """
    for shell in PromptShell:
        for symbols in PromptSymbols:
            snippet: str = render_snippet(shell, symbols, "9.9.9")
            code: list[str] = [line for line in snippet.splitlines() if not line.lstrip().startswith("#")]
            body: str = "\n".join(code)
            Assertion("`" not in body, f"{shell}: backquote")
            Assertion("$(" not in body, f"{shell}: command substitution")
            for command in ("date", "cat", "stat", "jccs ", "awk", "sed", "head"):
                Assertion(re.search(rf"(^|[\s;(|]){command}\b", body) is None, f"{shell}: calls {command}")
            Assertion("@@" not in snippet, f"{shell}: placeholder left")
            Assertion(f"symbols: {symbols.value}" in snippet, f"{shell}: header")


def JT_prompt_snippets_in_shells() -> None:
    """
        Each snippet runs in its real shell (when installed): segment and variables from a subdirectory, exit status
        of the last command kept (bash), prompt prefixed once, nothing outside a project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "project" / "src").mkdir(parents=True)
        (root / "project" / ".JCCS").mkdir()
        (root / "project" / ".JCCS" / "status").write_text(f"fail 3 1 80 {int(time.time())} full\n", encoding="ascii")
        (root / "outside").mkdir()
        for shell, (command, script) in SHELL_RUNS.items():
            if shutil.which(command[0]) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            snippet: Path = root / f"snippet.{shell}"
            snippet.write_text(render_snippet(PromptShell(shell), PromptSymbols.UNICODE, "9.9.9"), encoding="utf-8")
            line: str = script.format(snippet=snippet, directory=root / "project" / "src")
            output: str = subprocess.run([*command, line], capture_output=True, text=True, check=False, timeout=30).stdout.strip()
            segment, fail, kept, prompt, hooks = output.split("|")
            Assertion.eq((segment, fail), ("JCCS(✘ 3)", "JCCS(✘ 3)"), f"{shell}: segment")
            if shell == "bash":
                Assertion.eq(kept, "7", "bash: exit status not kept")
            Assertion(prompt.startswith("[JCCS(✘ 3)] ") or prompt == "JCCS(✘ 3)", f"{shell}: prompt {prompt!r}")
            Assertion.eq(prompt.count("✘"), 1, f"{shell}: segment added twice")
            Assertion.eq(hooks.count("_jccs_prompt"), 1, f"{shell}: hook added twice")
            outside: str = script.format(snippet=snippet, directory=root / "outside")
            result: str = subprocess.run([*command, outside], capture_output=True, text=True, check=False, timeout=30).stdout.strip()
            Assertion.eq(result.split("|")[0], "", f"{shell}: segment outside a project")


def JT_prompt_snippet_p10k() -> None:
    """
        The powerlevel10k segment calls `p10k segment` with the colour of the state and the segment text.

        Returns
        ----------
        None
            Nothing.
    """
    if shutil.which("zsh") is None:
        Assertion(True, "zsh not installed: skipped")
        return
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".JCCS").mkdir()
        snippet: Path = root / "snippet.zsh"
        snippet.write_text(render_snippet(PromptShell.P10K, PromptSymbols.UNICODE, "9.9.9"), encoding="utf-8")
        for line, expected in ((f"fail 4 0 70 {int(time.time())} full", "-f 1 -t JCCS(✘ 4)"), (f"pass 0 0 100 {int(time.time())} full", "-f 2 -t JCCS(✔)")):
            (root / ".JCCS" / "status").write_text(line + "\n", encoding="ascii")
            script: str = f"p10k() {{ print -r -- \"${{@:2}}\"; }}; source {snippet}; cd {root}; prompt_jccs; instant_prompt_jccs"
            output: list[str] = subprocess.run(["zsh", "-f", "-c", script], capture_output=True, text=True, check=False, timeout=30).stdout.splitlines()
            Assertion.eq(output, [expected, expected], f"p10k segment of {line.split()[0]}")


def JT_prompt_snippet_budget() -> None:
    """
        A hook takes well under a millisecond: 1000 runs from a project subdirectory in under one second (bash, zsh).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        deep: Path = root / "a" / "b" / "c" / "d" / "e" / "f" / "g" / "h"
        deep.mkdir(parents=True)
        (root / ".JCCS").mkdir()
        (root / ".JCCS" / "status").write_text(f"pass 0 0 100 {int(time.time())} full\n", encoding="ascii")
        loops: dict[str, list[str]] = {
            "bash": ["bash", "--norc", "--noprofile", "-c", "source {snippet}; cd {deep}; for i in {{1..1000}}; do _jccs_prompt; done"],
            "zsh": ["zsh", "-f", "-c", "source {snippet}; cd {deep}; for i in {{1..1000}}; do _jccs_prompt; done"],
        }
        for shell, command in loops.items():
            if shutil.which(shell) is None:
                Assertion(True, f"{shell} not installed: skipped")
                continue
            snippet: Path = root / f"snippet.{shell}"
            snippet.write_text(render_snippet(PromptShell(shell), PromptSymbols.UNICODE, "9.9.9"), encoding="utf-8")
            started: float = time.perf_counter()
            subprocess.run([*command[:-1], command[-1].format(snippet=snippet, deep=deep)], capture_output=True, check=False, timeout=60)
            Assertion(time.perf_counter() - started < 1.0, f"{shell}: 1000 hooks took more than 1 s")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/subcommands/prompt/, sources/integrations/shell/ and the status written by check.
JTT_JCCS_APPLICATION_Prompt: JarTest = JarTest()
JTT_JCCS_APPLICATION_Prompt.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Prompt.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Prompt))
