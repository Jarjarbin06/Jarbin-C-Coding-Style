import io
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.enums import ExitCode
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Two files: four rules fire in a.c, two in b.c.
FILES: dict[str, str] = {
    "a.c": "int main(){int a;return 0;}\nvoid f(){}\n",
    "b.c": "void g(){}\n",
}


class TerminalStream(io.StringIO):
    """
        In-memory stream that claims to be a terminal.
        (io.StringIO -> TerminalStream)
    """

    def isatty(self) -> bool:
        """
            Always a terminal.

            Returns
            ----------
            bool
                True.
        """
        return True


def _project(directory: Path) -> tuple[Path, dict[str, str]]:
    """
        A git project with the files of FILES and an isolated global directory.

        Parameters
        ----------
        directory : Path
            Temporary directory.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The root and the environment.
    """
    root: Path = directory / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    for name, text in FILES.items():
        (root / name).write_text(text, encoding="utf-8")
    return root.resolve(), {"HOME": str(directory), "JCCS_GLOBAL_DIR": str(directory / "global"), "PATH": os.environ.get("PATH", "")}


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, str]:
    """
        Run the entry point with in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command line.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env, cwd, addon_candidates=()))
    return code, out.getvalue(), err.getvalue()


def JT_group_by_layouts() -> None:
    """
        `--group-by rule` prints one block per rule (`<code> <rule id> (<count>)`, `path:line:col message`), most
        findings first; `severity` prints fatal to info blocks with `[code]`; `file` keeps the 2.1.0 layout; the config
        key `[jccs] group_by` is the default, and it also shapes `--report text:`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, _ = _run(["check", "--no-history", "--group-by", "rule"], root, env)
        Assertion(code == 84 and out.startswith("C-L4 jccs:epitech/layout_inside_a_function_scope/curly_brackets (6)\n  a.c:1:11 "), out)
        Assertion("\nC-F6 jccs:epitech/functions/functions_without_parameters (3)\n" in out, "second block")
        code, out, _ = _run(["check", "--no-history", "--group-by", "severity"], root, env)
        Assertion(out.startswith("major (4)\n  a.c:1:9 [C-F6] ") and "\nminor (" in out and "\ninfo (" not in out, out)
        _, flat, _ = _run(["check", "--no-history"], root, env)
        _, by_file, _ = _run(["check", "--no-history", "--group-by", "file"], root, env)
        Assertion.eq(by_file, flat, "file is the default layout")
        config: Path = root / ".JCCS" / "jccs.ini"
        config.write_text(config.read_text(encoding="utf-8").replace("group_by = file", "group_by = severity"), encoding="utf-8")
        _, out, _ = _run(["check", "--no-history", "--report", "text:report.txt"], root, env)
        Assertion(out.startswith("major (4)") and (root / "report.txt").read_text(encoding="utf-8").startswith("major (4)"), "config key")
        Assertion.eq(_run(["check", "--no-history", "--group-by", "file", "-f", "json"], root, env)[0], int(ExitCode.USAGE), "--group-by with json (K20)")
        Assertion.eq(_run(["check", "--no-history", "-f", "json"], root, env)[0], 84, "config key never refused with json (K20)")


def JT_top_and_refusals() -> None:
    """
        `--top N` keeps the N largest groups (counted findings first) and names the hidden ones; the summary still counts
        everything. K20 (text layout only), K21 (with --summary-only or the silent levels) and K30 (N < 1) exit 2.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, _ = _run(["check", "--no-history", "--top", "1"], root, env)
        Assertion("a.c:" in out and "\nb.c:" not in out and "... 1 more files hidden (--top 1)" in out, out)
        Assertion("Findings: 14 (" in out, "the summary counts every finding")
        code, out, _ = _run(["check", "--no-history", "--group-by", "rule", "--top", "2"], root, env)
        blocks: list[str] = re.findall(r"^\S+ \S+ \(\d+\)$", out, re.MULTILINE)
        Assertion("... 4 more rules hidden (--top 2)" in out and len(blocks) == 2, out)
        for argv in (["--group-by", "rule", "-f", "json"], ["--top", "2", "-f", "sarif"], ["--group-by", "rule", "--summary-only"],
                     ["--top", "1", "--super-silent"], ["--top", "0"], ["--group-by", "line"]):
            Assertion.eq(_run(["check", "--no-history", *argv], root, env)[0], int(ExitCode.USAGE), f"{argv}")
        Assertion.eq(_run(["check", "--no-history", "--group-by", "rule", "-f", "json", "--report", "text:r.txt"], root, env)[0], 84, "text report makes it valid")


def JT_since_last() -> None:
    """
        `--since-last` without a previous full run notes that every finding is new; after a recorded run it shows only
        the new findings with `New: N  Fixed: M` (text) or `summary.since_last` (JSON, totals of the shown ones), counts
        the findings gone as fixed, and never changes the exit code. K22 refusals exit 2. The file-level C-G1 of the
        rewritten b.c is no new finding: it matches by rule and file (plan 37, HARDEN-19).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, err = _run(["check", "--since-last", "--no-history"], root, env)
        Assertion("no previous run: every finding is new" in err and "New: 14  Fixed: 0  (no previous run)" in out, f"{out}{err}")
        _run(["check"], root, env)
        (root / "b.c").write_text("void g(void)\n{\n}\n", encoding="utf-8")
        (root / "a.c").write_text(FILES["a.c"] + "void h(){}\n", encoding="utf-8")
        code, out, err = _run(["check", "--since-last", "--no-history"], root, env)
        Assertion.eq(code, 84, "exit code of every finding")
        Assertion("a.c:3:" in out and "a.c:1:" not in out and "a.c:2:" not in out and "\nNew: 4  Fixed: " in out, out)
        fixed: int = int(out.split("Fixed: ")[1].split()[0])
        Assertion(fixed >= 2, f"b.c findings fixed: {fixed}")
        code, out, _ = _run(["check", "--since-last", "--no-history", "-f", "json"], root, env)
        document: dict = json.loads(out)
        since: dict = document["summary"]["since_last"]
        Assertion(since["new"] == 4 and since["fixed"] == fixed and since["reference_run"]["selection_changed"] is False, f"{since}")
        Assertion.eq(document["summary"]["diagnostics"]["total"], len(document["diagnostics"]), "totals of the shown ones")
        code, _, err = _run(["check", "--since-last", "--no-history", "-R", "jccs:epitech/functions/*"], root, env)
        Assertion("different rule selection" in err, f"selection note: {err}")
        for argv in (["--diff", "--fix"], ["--rollback", "latest"], ["--stdin", "--stdin-filename", "a.c"]):
            Assertion.eq(_run(["check", "--since-last", *argv], root, env)[0], int(ExitCode.USAGE), f"{argv}")


def JT_interactive_fix() -> None:
    """
        `--fix --interactive` asks before each safe fix on a terminal: `n` keeps the finding, `a` accepts the rest of the
        file, `q` stops (accepted fixes are written and journaled), `?` prints the help, end of input is `q`. It needs
        --fix (K16), refuses --diff and --ci (K17), and a terminal (K19).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        (root / "a.c").write_text("int main(void)\n{\n    return 0;   \n}\n\n\n", encoding="utf-8")
        (root / "b.c").write_text("int f(void)\n{\n    return 1;  \n}\n", encoding="utf-8")
        out: TerminalStream = TerminalStream()
        err: io.StringIO = io.StringIO()
        code: int = main(["check", "--fix", "-i", "--no-history"], Services(TerminalStream("?\nn\na\nq\n"), out, err, env, root, addon_candidates=()))
        Assertion.eq(code, 84, f"exit on the remaining findings: {err.getvalue()}")
        Assertion("Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help" in err.getvalue() and "a: apply this fix and every remaining fix" in err.getvalue(), "prompt and help")
        Assertion.eq((root / "a.c").read_text(encoding="utf-8"), "int main(void)\n{\n    return 0;   \n}\n\n", "n kept the trailing spaces, a fixed the rest")
        Assertion.eq((root / "b.c").read_text(encoding="utf-8"), "int f(void)\n{\n    return 1;  \n}\n", "q stopped before b.c")
        Assertion(any((root / ".JCCS" / "fix-journal").iterdir()), "journal of the accepted fixes")
        main(["check", "--fix", "-i", "--no-history"], Services(TerminalStream(""), TerminalStream(), io.StringIO(), env, root, addon_candidates=()))
        Assertion.eq((root / "b.c").read_text(encoding="utf-8"), "int f(void)\n{\n    return 1;  \n}\n", "end of input is q")
        for argv in (["-i"], ["--fix", "-i", "--diff"], ["--fix", "-i", "--ci"]):
            Assertion.eq(_run(["check", *argv], root, env)[0], int(ExitCode.USAGE), f"{argv}")
        code, _, err = _run(["check", "--fix", "-i"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "--interactive needs a terminal" in err, f"K19: {err}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the 2.2.0 display and fixing flags of `check`: --group-by, --top, --since-last, --interactive.
JTT_JCCS_APPLICATION_Display: JarTest = JarTest()
JTT_JCCS_APPLICATION_Display.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Display.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Display))
