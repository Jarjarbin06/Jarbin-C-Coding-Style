import json
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Header every sample C file starts with (C-G1).
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** sample\n** File description:\n** Sample file.\n*/\n\n"

# A clean source file.
CLEAN_SOURCE: str = HEADER + "int main(void)\n{\n    return 0;\n}\n"

# A source file with one major finding (C-C3 goto) and one minor finding (C-G7 trailing space).
DIRTY_SOURCE: str = HEADER + "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"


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


def JT_check_exit_codes() -> None:
    """
        A clean project exits 0, findings exit 84, --exit-zero masks 84, --max-errors gives a budget.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log"], root)
        Assertion(code == 0 and "Result: PASSED" in out, "clean project failed")
        (root / "src/main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--ci"], root)
        Assertion(code == 84 and "src/main.c:10:5: major [C-C3] the goto keyword is forbidden" in out, "findings not reported")
        Assertion.eq(run_main(["check", "--no-log", "--exit-zero"], root)[0], 0, "--exit-zero ignored")
        Assertion.eq(run_main(["check", "--no-log", "--max-errors", "2"], root)[0], 0, "--max-errors ignored")
        Assertion.eq(run_main(["check", "--no-log", "--fail-on", "fatal"], root)[0], 0, "--fail-on ignored")


def JT_check_console_levels() -> None:
    """
        Silent levels reduce the text report down to nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        _, normal, _ = run_main(["check", "--no-log", "--ci"], root)
        _, silent, _ = run_main(["check", "--no-log", "-s"], root)
        _, super_silent, _ = run_main(["check", "--no-log", "--super-silent"], root)
        _, extreme, _ = run_main(["check", "--no-log", "--extreme-silent"], root)
        Assertion("[C-C3]" in normal and "Findings by rule:" in normal, "normal level incomplete")
        Assertion("[C-C3]" not in silent and "Findings by rule:" in silent, "silent level shows findings")
        Assertion.eq(len(super_silent.strip().splitlines()), 1, "super silent shows more than the result")
        Assertion.eq(extreme, "", "extreme silent printed something")


def JT_check_json_and_output() -> None:
    """
        The JSON report follows contract v1; --output writes it atomically; --ci removes timing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "-f", "json"], root)
        document = json.loads(out)
        Assertion.eq((code, document["schema_version"], document["run"]["status"]), (84, 1, "findings"), "invalid JSON run")
        Assertion("timing" in document["run"], "timing missing without --ci")
        Assertion.eq(document["summary"]["diagnostics"]["major"], 1, "invalid totals")
        codes = {item["code"] for item in document["diagnostics"] if not item["review"]}
        Assertion.eq(codes, {"C-C3", "C-G7"}, "invalid diagnostics")
        with tempfile.TemporaryDirectory() as elsewhere:
            target: Path = Path(elsewhere) / "out" / "report.json"
            code, out, err = run_main(["check", "--no-log", "-f", "json", "--ci", "-o", str(target)], root)
            Assertion.eq(out, "", "report also printed on stdout")
            written = json.loads(target.read_text(encoding="utf-8"))
            Assertion("timing" not in written["run"] and "exceeded" in err, "invalid --ci report or missing stderr summary")
            first: str = target.read_text(encoding="utf-8")
            run_main(["check", "--no-log", "-f", "json", "--ci", "-o", str(target)], root)
            Assertion.eq(target.read_text(encoding="utf-8"), first, "--ci report not deterministic")


def JT_check_selection_and_targets() -> None:
    """
        --only, --override, operands, --exclude and --config change what is checked.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "lib/tool.c": DIRTY_SOURCE})
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "global_scope", "*"], root)
        Assertion("[C-G7]" in out and "[C-C3]" not in out, "--only ignored")
        _, out, _ = run_main(["check", "--no-log", "--ci", "lib"], root)
        Assertion("lib/tool.c" in out and "src/main.c:" not in out, "operands ignored")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-e", "lib/**"], root)
        Assertion("lib/tool.c" not in out, "--exclude ignored")
        code, _, _ = run_main(["check", "--no-log", "-R", "functions", "number_of_lines", "-S", "functions", "number_of_lines", "max_lines", "1"], root)
        Assertion.eq(code, 84, "--override ignored")
        (root / "custom.ini").write_text("[rules]\ndisable = control_structures\n[rule:C-G7]\nenabled = false\n", encoding="utf-8")
        _, out, _ = run_main(["check", "--no-log", "--ci", "--config", "custom.ini"], root)
        Assertion("[C-C3]" not in out and "[C-G7]" not in out, "--config ignored")


def JT_check_strict_counts_heuristics() -> None:
    """
        --strict counts heuristic review items toward failure (and says so in the result line); without it, they
        never fail the run. Manual review items never count.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = HEADER + "int helper(void)\n{\n    return 0;\n}\n\nint main(void)\n{\n    return helper();\n}\n"
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": source})
        code, out, _ = run_main(["check", "--no-log", "--min-severity", "info", "--only", "advanced", "static"], root)
        Assertion("C-A4" in out and code == 0, "heuristic review item failed the run without --strict")
        code, out, _ = run_main(["check", "--no-log", "--strict", "--only", "advanced", "static"], root)
        Assertion.eq(code, 84, "--strict did not count the heuristic review item")
        Assertion("heuristic review item(s)" in out, "result line does not explain the counted review items")
        code, _, _ = run_main(["check", "--no-log", "--strict", "--only", "functions", "coherence_of_functions"], root)
        Assertion.eq(code, 0, "--strict counted a manual review item")


def JT_check_min_severity() -> None:
    """
        --min-severity (default minor) hides lower diagnostics from the output and every report, says how many it hid,
        never hides a diagnostic that counts toward failure, and never changes the exit code.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = HEADER + "int helper(int a)\n{\n    return a+3;\n}\n\nint main(void)\n{\n    goto end;\nend:\n    return helper(2);\n}\n"
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root = _project(directory, {"src/main.c": source})
        code, out, _ = run_main(["check", "--no-log"], root)
        Assertion(code == 84 and "(to review)" not in out and "[C-L3" in out and "[C-C3]" in out, "default minimum is not minor")
        Assertion("Hidden: " in out and "below minor" in out, "hidden count missing from the summary")
        code, out, _ = run_main(["check", "--no-log", "--min-severity", "info"], root)
        Assertion(code == 84 and "(to review)" in out and "Hidden" not in out, "--min-severity info hid diagnostics")
        code, out, _ = run_main(["check", "--no-log", "--min-severity", "fatal"], root)
        Assertion(code == 84 and "[C-L3" in out and "[C-C3]" in out, "a counted finding was hidden")
        code, out, _ = run_main(["check", "--no-log", "--fail-on", "major", "--min-severity", "major"], root)
        Assertion(code == 84 and "[C-L3" not in out and "[C-C3]" in out, "minor finding shown above the minimum")
        target: Path = Path(reports) / "r.json"
        Assertion.eq(run_main(["check", "--no-log", "-s", "--report", f"json:{target}"], root)[0], 84, "json run failed")
        document = json.loads(target.read_text(encoding="utf-8"))
        Assertion(document["run"]["min_severity"] == "minor" and document["summary"]["hidden"] > 0, "json lacks min_severity or hidden")
        Assertion(all(item["severity"] != "info" for item in document["diagnostics"]), "json report kept hidden diagnostics")
        Assertion.eq(run_main(["check", "--no-log", "--min-severity", "high"], root)[0], 2, "invalid level accepted")


def JT_check_usage_errors() -> None:
    """
        Unavailable flags, invalid combinations and missing paths are refused with the right exit codes.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        for argv in (["check", "--no-cache"], ["check", "--baseline", "b.json"], ["check", "--timeout", "5"], ["check", "-p", "2"]):
            code, _, err = run_main(argv, root)
            Assertion(code == 2 and "not available yet" in err, f"{argv} not refused")
        Assertion.eq(run_main(["check", "--strict", "--fail-on", "major"], root)[0], 2, "--strict conflict accepted")
        Assertion.eq(run_main(["check", "--strict", "--fail-on", "info", "--no-log"], root)[0], 0, "--strict with --fail-on info refused")
        Assertion.eq(run_main(["check", "--extreme-silent", "-f", "json"], root)[0], 2, "K3 not enforced")
        Assertion.eq(run_main(["check", "missing.c"], root)[0], 4, "missing operand not an environment error")
        Assertion.eq(run_main(["check", "-r", "nowhere"], root)[0], 4, "missing root not an environment error")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS/.jccs.ini").write_text("[jccs]\nfail_onn = minor\n", encoding="utf-8")
        code, _, err = run_main(["check", "--no-log"], root)
        Assertion(code == 3 and "hint: Did you mean 'fail_on'?" in err, "invalid config not exit 3")


def JT_check_logs() -> None:
    """
        A JAR-LOG file is written in .JCCS/logs unless --no-log; --json-log writes JSON lines; --show-log prints it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        run_main(["check", "--no-log"], root)
        Assertion(not (root / ".JCCS/logs").exists(), "--no-log wrote a log")
        run_main(["check"], root)
        Assertion(len(list((root / ".JCCS/logs").glob("*.jar-log"))) == 1, "JAR-LOG missing")
        _, _, err = run_main(["check", "--json-log", "--show-log"], root)
        logs = list((root / ".JCCS/logs").glob("*.json"))
        Assertion(len(logs) == 1 and json.loads(logs[0].read_text(encoding="utf-8").splitlines()[0])["message"] == "check started", "JSON log missing")
        Assertion("check started" in err, "--show-log ignored")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `check` subcommand (sources/subcommands/check/ and sources/outputs/).
JTT_JCCS_APPLICATION_Check: JarTest = JarTest()
JTT_JCCS_APPLICATION_Check.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Check.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Check))
