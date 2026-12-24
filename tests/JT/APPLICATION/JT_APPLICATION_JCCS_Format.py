import dataclasses
import io
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.enums import ExitCode
from sources.fixers.journal import list_journals
from sources.services import Services
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import CLEAN_SOURCE, HEADER, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# A file with layout findings (C-L3 spacing, C-G7 trailing space, C-L4 brace, C-A3 final newline) and a token one
# (`()` without `void`, fixed by `void_parameter_list`, never by `format`).
LAYOUT_SOURCE: str = HEADER + "int helper()\n{\n    return 1+2;}\n\nint main(void)\n{\n    return helper(); \n}"

# The same file once formatted: the layout is fixed, `()` stays.
FORMATTED_SOURCE: str = HEADER + "int helper()\n{\n    return 1 + 2;\n}\n\nint main(void)\n{\n    return helper();\n}\n"



def _format(root: Path, *argv: str, stdin: str | None = None) -> tuple[int, str, str]:
    """
        Run `jccs format` in a project.

        Parameters
        ----------
        root : Path
            Project root (working directory).
        *argv : str
            Extra arguments.
        stdin : str | None
            Standard input, or None for an empty one.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    code: int = main(["format", *argv], Services(io.StringIO(stdin or ""), stdout, stderr, {}, root, addon_candidates=()))
    return code, stdout.getvalue(), stderr.getvalue()


def JT_format_in_place() -> None:
    """
        Plan 34, EDIT-01: `jccs format` rewrites the files with their layout fixed and nothing else (the token fix of
        `()` is left to `check --fix`), one line per file on stdout, the summary and the rollback command on stderr,
        exit 0; a journal is written, and `check --rollback latest` restores the files.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/a.c": LAYOUT_SOURCE, "src/clean.c": CLEAN_SOURCE, "notes.txt": "text  \n"})
        code, out, err = _format(root)
        Assertion.eq(code, int(ExitCode.OK), err)
        Assertion.eq((root / "src/a.c").read_text(encoding="utf-8"), FORMATTED_SOURCE, "formatted")
        Assertion.eq((root / "src/clean.c").read_text(encoding="utf-8"), CLEAN_SOURCE, "clean file untouched")
        Assertion.eq((root / "notes.txt").read_text(encoding="utf-8"), "text  \n", "file of no language untouched")
        Assertion.eq(out, "formatted src/a.c\n", "one line per file")
        Assertion("jccs: format: 1 file formatted, 1 unchanged\n" in err and "undo with jccs check --rollback" in err, err)
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "journal")
        code, out, err = run_main(["check", "--rollback", "latest", "--no-log", "--no-history"], root)
        Assertion.eq(code, int(ExitCode.OK), err)
        Assertion.eq((root / "src/a.c").read_text(encoding="utf-8"), LAYOUT_SOURCE, "rolled back")


def JT_format_idempotent() -> None:
    """
        Plan 34, section 13: a second format changes nothing and writes no journal.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": LAYOUT_SOURCE})
        Assertion.eq(_format(root)[0], int(ExitCode.OK), "first")
        code, out, err = _format(root)
        Assertion.eq((code, out), (int(ExitCode.OK), ""), err)
        Assertion.eq(err, "jccs: format: 0 files formatted, 1 unchanged\n", "summary")
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "no second journal")
        Assertion.eq(_format(root, "--check")[0], int(ExitCode.OK), "--check of a formatted project")


def JT_format_check_and_diff() -> None:
    """
        Plan 34, section 2.3: `--check` lists the files that would change and `--diff` prints their diff; both write
        nothing and exit 84 when a file would change; `--quiet` prints no file line and no summary.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": LAYOUT_SOURCE, "b.c": CLEAN_SOURCE})
        code, out, err = _format(root, "--check")
        Assertion.eq((code, out), (int(ExitCode.FINDINGS), "would format a.c\n"), err)
        Assertion("1 file would be formatted, 1 unchanged" in err, err)
        code, out, err = _format(root, "--diff")
        Assertion.eq(code, int(ExitCode.FINDINGS), err)
        Assertion(out.startswith("--- a/a.c\n+++ b/a.c\n") and "+    return 1 + 2;\n" in out and "-int helper()" not in out, out)
        code, out, err = _format(root, "--check", "--quiet")
        Assertion.eq((code, out, err), (int(ExitCode.FINDINGS), "", ""), "quiet")
        Assertion.eq((root / "a.c").read_text(encoding="utf-8"), LAYOUT_SOURCE, "nothing written")
        Assertion(not (root / ".JCCS" / "fix-journal").exists() or not list_journals(root / ".JCCS"), "no journal")
        code, out, err = _format(root, "b.c", "--check")
        Assertion.eq((code, out), (int(ExitCode.OK), ""), f"a path limits the run: {err}")


def JT_format_stdin() -> None:
    """
        Plan 34, section 2.3: `--stdin` prints the formatted buffer on stdout (the file on disk is not read nor
        written); with `--check` it prints nothing and exits 84 when the buffer would change; paths, `--diff` and `-p`
        are refused.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": CLEAN_SOURCE})
        code, out, err = _format(root, "--stdin", "--stdin-filename", "a.c", stdin=LAYOUT_SOURCE)
        Assertion.eq((code, out), (int(ExitCode.OK), FORMATTED_SOURCE), err)
        Assertion.eq((root / "a.c").read_text(encoding="utf-8"), CLEAN_SOURCE, "disk untouched")
        code, out, err = _format(root, "--stdin", "--stdin-filename", "a.c", "--check", stdin=LAYOUT_SOURCE)
        Assertion.eq((code, out), (int(ExitCode.FINDINGS), ""), err)
        code, out, err = _format(root, "--stdin", "--stdin-filename", "a.c", "--check", stdin=FORMATTED_SOURCE)
        Assertion.eq((code, out), (int(ExitCode.OK), ""), err)
        code, out, err = _format(root, "--stdin", "--stdin-filename", "new.c", stdin=LAYOUT_SOURCE)
        Assertion.eq((code, out), (int(ExitCode.OK), FORMATTED_SOURCE), f"a buffer of a new file: {err}")
        for extra in (["a.c"], ["--diff"], ["-p", "2"]):
            code, out, err = _format(root, "--stdin", "--stdin-filename", "a.c", *extra, stdin=LAYOUT_SOURCE)
            Assertion.eq(code, int(ExitCode.USAGE), f"{extra}: {err}")


def JT_format_select_and_ignore() -> None:
    """
        Plan 34, section 2.3: `--select` keeps the layout fixes of the rules named, and refuses a rule without a
        layout fix (exit 2); `--ignore` leaves the fixes of a rule out; an unknown selector is refused.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": LAYOUT_SOURCE})
        code, out, err = _format(root, "--diff", "--select", "C-L3")
        Assertion(code == int(ExitCode.FINDINGS) and "+    return 1 + 2;}\n" in out and "return helper();\n" not in out, out)
        code, out, err = _format(root, "--check", "--select", "C-F4")
        Assertion(code == int(ExitCode.USAGE) and "C-F4 has no layout fix" in err, err)
        code, out, err = _format(root, "--diff", "--ignore", "C-L3")
        Assertion(code == int(ExitCode.FINDINGS) and "1 + 2" not in out and "+    return 1+2;\n" in out, out)
        code, out, err = _format(root, "--check", "--ignore", "C-NOPE")
        Assertion(code != int(ExitCode.OK) and "C-NOPE" in err, f"{code} {err}")


def JT_format_not_settled() -> None:
    """
        Plan 34, section 2.1: a run that does not reach the fixpoint (an oscillation between two fixers) writes what it
        has, names the files on stderr and exits 1.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.subcommands.format.handler as handler

    original: Any = handler.fix_project

    def oscillating(*args: Any, **kwargs: Any) -> Any:
        """
            The fix engine, with its outcome marked as not converged.

            Parameters
            ----------
            *args : Any
                Arguments of `fix_project`.
            **kwargs : Any
                Keyword arguments of `fix_project`.

            Returns
            ----------
            FixOutcome
                The outcome, `converged` False.
        """
        return dataclasses.replace(original(*args, **kwargs), converged=False)

    handler.fix_project = oscillating
    try:
        with tempfile.TemporaryDirectory() as directory:
            root: Path = _project(directory, {"a.c": LAYOUT_SOURCE})
            code, out, err = _format(root)
            Assertion.eq(code, int(ExitCode.INTERNAL), err)
            Assertion("did not settle after 10 passes" in err and "bug of JCCS" in err, err)
            Assertion.eq((root / "a.c").read_text(encoding="utf-8"), FORMATTED_SOURCE, "written anyway")
            Assertion.eq(_format(root, "--check")[0], int(ExitCode.INTERNAL), "--check too")
    finally:
        handler.fix_project = original


def JT_format_refusals() -> None:
    """
        Plan 34, section 2.3: a root that is not a directory, and an invalid configuration, stop with the exit codes
        of `check`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": LAYOUT_SOURCE})
        code, out, err = _format(root, "-r", "a.c")
        Assertion.eq(code, int(ExitCode.USAGE), err)
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nmax_memory = lots\n", encoding="utf-8")
        code, out, err = _format(root)
        Assertion(code == int(ExitCode.CONFIG) and "Invalid max_memory" in err, err)
        Assertion.eq((root / "a.c").read_text(encoding="utf-8"), LAYOUT_SOURCE, "nothing written")


# Root of the repository (action.yml, .pre-commit-hooks.yaml).
REPOSITORY: Path = Path(__file__).resolve().parents[3]


def _action_step(name: str) -> list[str]:
    """
        The shell script of a step of the GitHub Action.

        Parameters
        ----------
        name : str
            The step name.

        Returns
        ----------
        list[str]
            Its lines, without their indentation.
    """
    lines: list[str] = (REPOSITORY / "action.yml").read_text(encoding="utf-8").splitlines()
    step: int = next(index for index, line in enumerate(lines) if line.strip() == f"- name: {name}")
    start: int = next(index for index in range(step, len(lines)) if lines[index].strip() == "run: |") + 1
    indent: str = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    body: list[str] = []
    for line in lines[start:]:
        if line.strip() and not line.startswith(indent):
            break
        body.append(line[len(indent):])
    return body


def JT_format_action_input() -> None:
    """
        Plan 34, EDIT-05: the input `format-check` of the GitHub Action runs `jccs format --check` with the root, the
        config and the paths, turns each `would format` line into an error annotation (its path relative to the
        repository, so the root is prepended) and records the exit code; the
        last step fails with it when the check itself passed.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (REPOSITORY / "action.yml").read_text(encoding="utf-8")
    Assertion("  format-check:\n" in text and "if: inputs.format-check == 'true'" in text, "input and condition")
    with tempfile.TemporaryDirectory() as directory:
        env_file: Path = Path(directory) / "env"
        fake: str = 'jccs() { echo "args: $*" >&2; printf "would format src/a.c\\nwould format b.c\\n"; return 84; }\n'
        env: dict[str, str] = {"PATH": os.environ.get("PATH", ""), "JCCS_PATHS": "src b.c", "JCCS_ROOT": ".", "JCCS_CONFIG": "", "GITHUB_ENV": str(env_file)}
        result: subprocess.CompletedProcess[str] = subprocess.run(["bash", "-c", fake + "\n".join(_action_step("Run jccs format --check"))], env=env, cwd=directory,
                                                                  capture_output=True, text=True, check=False)
        Assertion.eq(result.returncode, 0, result.stderr)
        Assertion("args: format --check --root . src b.c" in result.stderr, result.stderr)
        Assertion.eq(result.stdout.splitlines(), ["::error file=src/a.c,title=jccs format::jccs format would change this file: run jccs format",
                                                  "::error file=b.c,title=jccs format::jccs format would change this file: run jccs format"], "annotations")
        Assertion.eq(env_file.read_text(encoding="utf-8"), "jccs_format_exit=84\n", "exit recorded")
        env["JCCS_ROOT"] = "sub/"
        result = subprocess.run(["bash", "-c", fake + "\n".join(_action_step("Run jccs format --check"))], env=env, cwd=directory, capture_output=True, text=True,
                                check=False)
        Assertion(result.stdout.startswith("::error file=sub/src/a.c,"), f"paths of a root: {result.stdout}")
    report: str = "\n".join(_action_step("Report result"))
    for check, formatted, expected in (("0", "84", 84), ("84", "0", 84), ("0", "0", 0), ("1", "84", 1)):
        code: int = subprocess.run(["bash", "-c", report], env={"PATH": os.environ.get("PATH", ""), "jccs_exit": check, "jccs_format_exit": formatted},
                                   check=False).returncode
        Assertion.eq(code, expected, f"check {check}, format {formatted}")


def JT_format_pre_commit_hook() -> None:
    """
        Plan 34, EDIT-05: the pre-commit hook `jccs-format` runs `jccs format --check` on the staged C files.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (REPOSITORY / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    block: str = text.split("- id: jccs-format\n", 1)[1].split("\n- id:", 1)[0] if "- id: jccs-format\n" in text else ""
    for line in ("entry: jccs format --check", "language: system", "types_or: [c, header]", "pass_filenames: true"):
        Assertion(line in block, line)
    Assertion("stages:" not in block, "runs at commit time")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs format` (plan 34, EDIT-01).
JTT_JCCS_APPLICATION_Format: JarTest = JarTest()
JTT_JCCS_APPLICATION_Format.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Format.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Format))
