import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.diagnostics.model import Diagnostic, Location
from sources.enums import ExitCode, SeverityLevel
from sources.insights.changed_lines import touches_change
from sources.integrations.git.repository import parse_unified_zero
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import HEADER
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Integrations import _git
from tests.JT.helpers import suite_exit_code


# Flags of every run of this group: no colour, no log, no history.
QUIET: tuple[str, ...] = ("--no-color", "--no-log", "--no-history")

# A committed source file with one trailing space (C-G7) on line 10.
OLD_SOURCE: str = HEADER + "int main(void)\n{\n    return 0; \n}\n"

# The same file with a new line 10 that has a trailing space too; the old one moves to line 11, unchanged.
EDITED_SOURCE: str = HEADER + "int main(void)\n{\n    int a = 1; \n    return 0; \n}\n"

# The GitHub Action of the repository.
ACTION: Path = Path(__file__).resolve().parents[3] / "action.yml"

# A diff with a changed hunk, a pure deletion and a new file.
SAMPLE_DIFF: str = (
    "diff --git a/x.c b/x.c\n--- a/x.c\n+++ b/x.c\n@@ -3 +3,2 @@\n-a\n+b\n+c\n@@ -10,2 +11,0 @@\n-d\n-e\n"
    "diff --git a/n.c b/n.c\nnew file mode 100644\n--- /dev/null\n+++ b/n.c\n@@ -0,0 +1,3 @@\n+1\n+2\n+3\n"
)


def _repository(directory: str) -> Path:
    """
        A git repository with `main.c` committed, then edited (line 10 changed, line 11 unchanged but for its number).

        Parameters
        ----------
        directory : str
            Empty directory.

        Returns
        ----------
        Path
            The repository root.
    """
    root: Path = Path(directory).resolve() / "repository"
    root.mkdir()
    (root / "main.c").write_text(OLD_SOURCE, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "init")
    (root / "main.c").write_text(EDITED_SOURCE, encoding="utf-8")
    return root


def _diagnostic(path: str, line: int, end_line: int | None = None) -> Diagnostic:
    """
        A minor finding at a place.

        Parameters
        ----------
        path : str
            Project path.
        line : int
            First line.
        end_line : int | None
            Last line of the span.

        Returns
        ----------
        Diagnostic
            The finding.
    """
    return Diagnostic("jccs:epitech/x/y", None, "C-X1", SeverityLevel.MINOR, "m", Location(path, line, 1, end_line))


def JT_changed_lines_parse_diff() -> None:
    """
        `git diff -U0` parsing: the new-side range of each hunk, nothing for a pure deletion, and new files.

        Returns
        ----------
        None
            Nothing.
    """
    lines, new_files = parse_unified_zero(SAMPLE_DIFF)
    Assertion.eq(lines, {"x.c": {3, 4}, "n.c": {1, 2, 3}}, "changed lines")
    Assertion.eq(new_files, {"n.c"}, "new files")


def JT_changed_lines_span_overlap() -> None:
    """
        A finding counts when its span overlaps a changed line, or when its file is new; never otherwise.

        Returns
        ----------
        None
            Nothing.
    """
    lines: dict[str, frozenset[int]] = {"a.c": frozenset({12})}
    Assertion(touches_change(_diagnostic("a.c", 12), lines, frozenset()), "finding on the changed line")
    Assertion(touches_change(_diagnostic("a.c", 5, 30), lines, frozenset()), "function grown by a changed line")
    Assertion(not touches_change(_diagnostic("a.c", 13), lines, frozenset()), "finding on an unchanged line")
    Assertion(not touches_change(_diagnostic("b.c", 12), lines, frozenset()), "finding of an unchanged file")
    Assertion(touches_change(_diagnostic("n.c", 1), lines, frozenset({"n.c"})), "finding of a new file")


def JT_changed_lines_check() -> None:
    """
        `check --changed-lines <ref>` shows only the finding of the changed line, with the summary line; the JSON
        report has `summary.changed_lines`; `:staged` reads the index; new untracked files count entirely.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _repository(directory)
        code, out, err = run_main(["check", *QUIET, "--changed-lines", "main"], root)
        Assertion.eq(code, int(ExitCode.FINDINGS), f"exit code: {err}")
        Assertion("main.c:10:" in out and "main.c:11:" not in out, f"findings: {out}")
        Assertion("Changed lines: 1 file(s), 1 line(s) since main" in out, f"summary: {out}")
        code, out, _ = run_main(["check", *QUIET, "--changed-lines", ":staged", "-f", "json"], root)
        document: dict[str, Any] = json.loads(out)
        Assertion.eq(code, int(ExitCode.OK), "nothing staged: nothing reported")
        Assertion.eq(document["summary"]["changed_lines"], {"ref": ":staged", "files": 0, "lines": 0, "hidden": 0}, "nothing staged")
        _git(root, "add", "main.c")
        _, out, _ = run_main(["check", *QUIET, "--changed-lines", ":staged", "-f", "json"], root)
        document = json.loads(out)
        Assertion.eq([(item["path"], item["line"]) for item in document["diagnostics"] if item["code"] == "C-G7"], [("main.c", 10)], "staged findings")
        (root / "new.c").write_text(OLD_SOURCE.replace("main", "other"), encoding="utf-8")
        _, out, _ = run_main(["check", *QUIET, "--changed-lines", "main", "-f", "json"], root)
        paths: set[str] = {item["path"] for item in json.loads(out)["diagnostics"]}
        Assertion("new.c" in paths, f"untracked file left out: {paths}")


def JT_changed_lines_staged_content() -> None:
    """
        Plan 37 HARDEN-11: `--changed-lines :staged` checks the index version of the staged files, so an unstaged
        line added above the staged change neither moves its findings nor brings the finding of an unchanged line.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _repository(directory)
        _git(root, "add", "main.c")
        (root / "main.c").write_text(EDITED_SOURCE.replace("{\n", "{\n    int unstaged = 2;\n", 1), encoding="utf-8")
        _, out, _ = run_main(["check", *QUIET, "--changed-lines", ":staged", "-f", "json"], root)
        found = [(item["path"], item["line"], item["code"]) for item in json.loads(out)["diagnostics"] if item["code"] == "C-G7"]
        Assertion.eq(found, [("main.c", 10, "C-G7")], "findings of the index version")
        _, out, _ = run_main(["check", *QUIET, "--changed-only", ":staged", "-f", "json"], root)
        Assertion("unstaged" not in out, "unstaged content checked by --changed-only :staged")


def JT_changed_lines_fix() -> None:
    """
        Plan 37 HARDEN-03: `--fix --changed-lines <ref>` applies only the fixes whose edits stay inside the changed
        lines (the trailing space of line 10), never those of the unchanged lines (line 11 keeps its trailing space);
        HARDEN-04: the safe finding left on line 11 gets no `jccs/fix-rejected`, being out of reach, and HARDEN-05:
        `jccs/fix-rejected` items follow `--min-severity`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _repository(directory)
        code, out, err = run_main(["check", *QUIET, "--fix", "--changed-lines", "main", "--min-severity", "info"], root)
        lines: list[str] = (root / "main.c").read_text(encoding="utf-8").splitlines()
        Assertion.eq((lines[9], lines[10]), ("    int a = 1;", "    return 0; "), f"fixed lines: {err}")
        Assertion("jccs/fix-rejected" not in out, f"rejected items for unchanged lines: {out}")
        Assertion("Fixed: 1 fix(es) in 1 file(s)" in out, f"fixed count: {out}")


def JT_changed_lines_refusals() -> None:
    """
        `--changed-lines` refuses `--changed-only`, `--stdin-filelist`, `--stdin` and `--baseline-write` (exit 2), an
        unknown ref and a folder outside a git work tree (exit 4).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _repository(directory)
        for flags in (("--changed-only", "main"), ("--stdin-filelist",), ("--baseline-write", "b.json")):
            code, _, err = run_main(["check", *QUIET, "--changed-lines", "main", *flags], root)
            Assertion.eq(code, int(ExitCode.USAGE), f"{flags}: {err}")
        code, _, err = run_main(["check", *QUIET, "--changed-lines", "no-such-ref"], root)
        Assertion(code == ExitCode.ENVIRONMENT and "Unknown git ref 'no-such-ref'" in err, f"unknown ref: {code} {err}")
        outside: Path = Path(directory) / "plain"
        outside.mkdir()
        (outside / "main.c").write_text(OLD_SOURCE, encoding="utf-8")
        code, _, err = run_main(["check", *QUIET, "--changed-lines", "main"], outside)
        Assertion(code == ExitCode.ENVIRONMENT and "git work tree" in err, f"outside git: {code} {err}")


def JT_changed_lines_with_baseline() -> None:
    """
        `--changed-lines` composes with `--baseline`: a known finding on a changed line stays hidden.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _repository(directory)
        code, _, err = run_main(["check", *QUIET, "--baseline-write", "base.json", "-s"], root)
        Assertion.eq(code, int(ExitCode.OK), f"baseline: {err}")
        code, out, _ = run_main(["check", *QUIET, "--changed-lines", "main", "--baseline", "base.json"], root)
        Assertion.eq(code, int(ExitCode.OK), f"known finding on a changed line shown: {out}")
        Assertion("known finding(s) hidden, 0 fixed" in out and "Changed lines: " in out, f"summary: {out}")


def _action_arguments(changed_only: str, changed_lines: str, event: str, review: str = "false") -> list[str]:
    """
        Arguments the `jccs` step of the GitHub Action passes, run with a fake `jccs` that prints them.

        Parameters
        ----------
        changed_only : str
            Input `changed-only`.
        changed_lines : str
            Input `changed-lines`.
        event : str
            `github.event_name`.
        review : str
            Input `review` (plan 36, POLISH-06).

        Returns
        ----------
        list[str]
            The arguments, one per line of the fake output.
    """
    lines: list[str] = ACTION.read_text(encoding="utf-8").splitlines()
    start: int = next(index for index, line in enumerate(lines) if "args=(check --ci" in line)
    indent: str = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    body: list[str] = []
    for line in lines[start:]:
        if line.strip() and not line.startswith(indent):
            break
        body.append(line[len(indent):])
    with tempfile.TemporaryDirectory() as directory:
        fake: Path = Path(directory) / "jccs"
        fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n", encoding="utf-8")
        fake.chmod(0o755)
        env: dict[str, str] = {"PATH": f"{directory}:{os.environ.get('PATH', '')}", "GITHUB_ENV": str(Path(directory) / "env"), "JCCS_ROOT": ".",
                               "JCCS_CHANGED_ONLY": changed_only, "JCCS_CHANGED_LINES": changed_lines, "JCCS_EVENT": event, "JCCS_PR_BASE": "abc123",
                               "JCCS_REVIEW": review}
        for name in ("JCCS_PATHS", "JCCS_CONFIG", "JCCS_FAIL_ON_INPUT", "JCCS_MAX_ERRORS_INPUT", "JCCS_MAX_ANNOTATIONS", "JCCS_SARIF", "JCCS_EXIT_ZERO"):
            env[name] = ""
        result: subprocess.CompletedProcess[str] = subprocess.run(["bash", "-c", "\n".join(body)], env=env, capture_output=True, text=True, check=False)
    return result.stdout.splitlines()


def JT_changed_lines_action_input() -> None:
    """
        GitHub Action: `changed-lines` (default `none`) replaces `changed-only` when set; `auto` takes the pull
        request base.

        Returns
        ----------
        None
            Nothing.
    """
    arguments: list[str] = _action_arguments("auto", "none", "pull_request")
    Assertion("--changed-only" in arguments and "--changed-lines" not in arguments, f"default: {arguments}")
    arguments = _action_arguments("auto", "auto", "pull_request")
    Assertion(arguments[arguments.index("--changed-lines") + 1] == "abc123" and "--changed-only" not in arguments, f"auto: {arguments}")
    arguments = _action_arguments("none", "origin/main", "push")
    Assertion(arguments[arguments.index("--changed-lines") + 1] == "origin/main", f"ref: {arguments}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `check --changed-lines` (plan 32, TEAM-02).
JTT_JCCS_APPLICATION_ChangedLines: JarTest = JarTest()
JTT_JCCS_APPLICATION_ChangedLines.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_ChangedLines.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_ChangedLines))
