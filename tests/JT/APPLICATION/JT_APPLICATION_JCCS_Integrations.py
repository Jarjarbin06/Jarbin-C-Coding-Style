import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.integrations.ci.github import step_outputs, step_summary
from sources.services import Services
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import CLEAN_SOURCE, DIRTY_SOURCE, HEADER
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Root of the repository.
REPOSITORY: Path = Path(__file__).resolve().parents[3]

# A file with one minor finding (C-G7).
TRAILING_SOURCE: str = HEADER + "int f(void)\n{\n    return 0; \n}\n"


def _git(root: Path, *arguments: str) -> None:
    """
        Run git in a test repository.

        Parameters
        ----------
        root : Path
            Repository.
        *arguments : str
            git arguments.

        Returns
        ----------
        None
            Nothing.
    """
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *arguments], check=True, capture_output=True)


def _repository(directory: str) -> Path:
    """
        A git repository: main has a.c, b.c, old.c committed; feature changes b.c, renames old.c to new.c,
        deletes a.c, adds the untracked u.c.

        Parameters
        ----------
        directory : str
            Empty directory.

        Returns
        ----------
        Path
            The repository root.
    """
    root: Path = Path(directory).resolve()
    (root / "src").mkdir()
    for name in ("a.c", "b.c", "old.c"):
        (root / "src" / name).write_text(TRAILING_SOURCE, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "init")
    _git(root, "checkout", "-qb", "feature")
    (root / "src/b.c").write_text(DIRTY_SOURCE, encoding="utf-8")
    _git(root, "mv", "src/old.c", "src/new.c")
    _git(root, "rm", "-q", "src/a.c")
    _git(root, "commit", "-qam", "change")
    (root / "src/u.c").write_text(TRAILING_SOURCE, encoding="utf-8")
    return root


def _run(argv: list[str], cwd: Path, *, stdin: str = "", env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with a given stdin and environment.

        Parameters
        ----------
        argv : list[str]
            Arguments.
        cwd : Path
            Working directory.
        stdin : str
            Standard input.
        env : dict[str, str] | None
            Environment.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(stdin), stdout, stderr, env or {}, cwd))
    return code, stdout.getvalue(), stderr.getvalue()


def _reported(out: str) -> set[str]:
    """
        Files with at least one non-review finding in a flat text report.

        Parameters
        ----------
        out : str
            The report.

        Returns
        ----------
        set[str]
            The paths.
    """
    return {line.split(":", 1)[0] for line in out.splitlines() if re.match(r"^\S+:\d+:\d+: ", line) and not line.endswith("(to review)")}


def JT_integrations_changed_only() -> None:
    """
        --changed-only: merge-base diff plus untracked files, renames under the new name, deletions left out,
        :staged for hooks; unknown refs, option-like refs and missing repositories exit 4.

        Returns
        ----------
        None
            Nothing.
    """
    if shutil.which("git") is None:
        return
    with tempfile.TemporaryDirectory() as directory:
        root = _repository(directory)
        code, out, _ = run_main(["check", "--no-log", "--ci", "--changed-only", "main"], root)
        Assertion(code == 84 and _reported(out) == {"src/b.c", "src/new.c", "src/u.c"}, f"changed files wrong: {_reported(out)}")
        (root / "src/b.c").write_text(CLEAN_SOURCE.replace("main", "f"), encoding="utf-8")
        (root / "src/new.c").write_text(TRAILING_SOURCE + "\n", encoding="utf-8")
        _git(root, "add", "src/new.c")
        _, out, _ = run_main(["check", "--no-log", "--ci", "--changed-only", ":staged"], root)
        Assertion(_reported(out) == {"src/new.c"}, f":staged wrong: {_reported(out)}")
        code, _, err = run_main(["check", "--no-log", "--changed-only", "nope"], root)
        Assertion(code == 4 and "Unknown git ref 'nope'" in err, "unknown ref")
        code, _, _ = run_main(["check", "--no-log", "--changed-only=--output=pwned"], root)
        Assertion(code == 4 and not (root / "pwned").exists(), "option-like ref reached git as an option")
        code, out, _ = _run(["check", "--no-log", "--ci", "--changed-only", "main"], root, env={"GIT_DIR": "/nonexistent", "PATH": "/usr/bin:/bin"})
        Assertion(code == 84 and "src/new.c" in _reported(out), "GIT_DIR not removed from the environment")
    with tempfile.TemporaryDirectory() as directory:
        plain: Path = Path(directory).resolve()
        (plain / ".JCCS").mkdir()
        (plain / "a.c").write_text(TRAILING_SOURCE, encoding="utf-8")
        code, _, err = run_main(["check", "--no-log", "--changed-only", "main"], plain)
        Assertion(code == 4 and "git" in err, "missing repository not exit 4")


def JT_integrations_stdin_filelist() -> None:
    """
        --stdin-filelist reads one path per line, or NUL-separated paths with --null.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "src").mkdir()
        for name in ("a.c", "b.c", "c.c"):
            (root / "src" / name).write_text(TRAILING_SOURCE, encoding="utf-8")
        _, out, _ = _run(["check", "--no-log", "--ci", "--stdin-filelist"], root, stdin="src/a.c\n\n  src/b.c  \n")
        Assertion(_reported(out) == {"src/a.c", "src/b.c"}, f"line list wrong: {_reported(out)}")
        _, out, _ = _run(["check", "--no-log", "--ci", "--stdin-filelist", "--null"], root, stdin="src/c.c\0")
        Assertion(_reported(out) == {"src/c.c"}, "NUL list wrong")
        _, out, _ = _run(["check", "--no-log", "--ci", "--stdin-filelist", "src/a.c"], root, stdin="src/c.c\n")
        Assertion(_reported(out) == {"src/a.c", "src/c.c"}, "positional paths not combined")
        Assertion.eq(_run(["check", "--no-log", "--stdin-filelist"], root, stdin="\n")[0], 2, "empty list accepted")
        Assertion.eq(_run(["check", "--no-log", "--null"], root)[0], 2, "--null without --stdin-filelist accepted")
        Assertion.eq(_run(["check", "--no-log", "--stdin-filelist"], root, stdin="missing.c\n")[0], 4, "missing file not exit 4")


def JT_integrations_stdin_buffer() -> None:
    """
        --stdin analyses a buffer under --stdin-filename; --fix needs --diff; paths are refused.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "src").mkdir()
        (root / "src/main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
        code, out, _ = _run(["check", "--no-log", "--ci", "--stdin", "--stdin-filename", "src/main.c"], root, stdin=TRAILING_SOURCE)
        Assertion(code == 84 and _reported(out) == {"src/main.c"} and "C-G7" in out, "buffer not analysed")
        Assertion((root / "src/main.c").read_text(encoding="utf-8") == CLEAN_SOURCE, "file on disk changed")
        code, out, _ = _run(["check", "--no-log", "--stdin", "--stdin-filename", "src/unsaved.c", "--fix", "--diff"], root, stdin=TRAILING_SOURCE)
        Assertion(code == 84 and out.startswith("--- a/src/unsaved.c") and "+    return 0;\n" in out, "buffer diff wrong")
        Assertion.eq(_run(["check", "--no-log", "--stdin", "--stdin-filename", "a.c", "--fix"], root, stdin="")[0], 2, "--fix on a buffer accepted")
        Assertion.eq(_run(["check", "--no-log", "--stdin", "--stdin-filename", "a.c", "src/main.c"], root, stdin="")[0], 2, "paths with --stdin accepted")
        Assertion.eq(_run(["check", "--no-log", "--stdin"], root, stdin="")[0], 2, "--stdin without --stdin-filename accepted")
        Assertion.eq(_run(["check", "--no-log", "--stdin", "--stdin-filename", "/elsewhere/a.c"], root, stdin="")[0], 4, "buffer outside the root accepted")


def JT_integrations_github() -> None:
    """
        --max-annotations caps annotations; under --ci in GitHub Actions the job summary and outputs are written.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as runner:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "src").mkdir()
        (root / "src/main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "github", "--max-annotations", "1"], root)
        annotations: list[str] = [line for line in out.splitlines() if line.startswith("::")]
        Assertion(annotations[0].startswith("::error file=src/main.c") and "not annotated (--max-annotations 1)" in annotations[-1] and len(annotations) == 2, "cap wrong")
        summary: Path = Path(runner) / "summary.md"
        outputs: Path = Path(runner) / "output"
        env: dict[str, str] = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs)}
        _run(["check", "--no-log"], root, env=env)
        Assertion(not summary.exists(), "files written without --ci")
        code, out, _ = _run(["check", "--no-log", "--ci"], root, env=env)
        Assertion(code == 84 and out.startswith("::"), "github format not selected")
        text: str = summary.read_text(encoding="utf-8")
        Assertion(text.startswith("## jccs: failed") and "`C-C3` control_structures/goto" in text, "summary wrong")
        Assertion("findings=" in outputs.read_text(encoding="utf-8") and "exit_code=84" in outputs.read_text(encoding="utf-8"), "outputs wrong")
    report = {
        "run": {"status": "findings", "exit_reason": "a | b\nc", "exit_code": 84},
        "summary": {"files": {"scanned": 1}, "diagnostics": {"total": 1, "fatal": 0, "major": 1, "minor": 0, "info": 0}, "review": 0, "fixed": 0, "counted": 1, "by_rule": {"x/y": 1}},
    }
    Assertion("a \\| b c" in step_summary(report, {"x/y": "C-X"}), "table cell not escaped")
    Assertion("exit_reason=a | b c\n" in step_outputs(report), "output line not single-line")


def JT_integrations_files() -> None:
    """
        The action never interpolates inputs into its scripts, and the pre-commit hooks exist.

        Returns
        ----------
        None
            Nothing.
    """
    action: str = (REPOSITORY / "action.yml").read_text(encoding="utf-8")
    scripts: list[str] = re.findall(r"run: \|\n((?:        .*\n|\n)+)", action)
    Assertion(len(scripts) == 3 and not any("${{" in script for script in scripts), "an action script interpolates an expression")
    hooks: str = (REPOSITORY / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    Assertion("id: jccs-check" in hooks and "id: jccs-fix" in hooks and "stages: [manual]" in hooks, "pre-commit hooks missing")
    for name in ("ci-github.md", "ci-other.md", "git-hooks.md", "editors.md", "ci-trust.md"):
        Assertion((REPOSITORY / "docs/user" / name).is_file(), f"docs/user/{name} missing")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the integrations (git, stdin, GitHub Actions, shipped files).
JTT_JCCS_APPLICATION_Integrations: JarTest = JarTest()
JTT_JCCS_APPLICATION_Integrations.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Integrations.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Integrations))
