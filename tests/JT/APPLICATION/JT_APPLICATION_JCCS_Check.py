import io
import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.cli.parser import ArgumentParser
from sources.configs.project import ProjectConfig, ensure_project_directory, load_project_config, project_paths
from sources.constants import CACHE_DISABLED, ROOT_COMMAND
from sources.engine.api import CheckOptions, resolve_cache_directory
from sources.errors.config import ProjectConfigError
from sources.outputs.json.renderer import JSON_SCHEMA_VERSION
from sources.services import Services
from sources.subcommands.check.handler import read_options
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
        extreme_code, extreme, extreme_err = run_main(["check", "--no-log", "--extreme-silent"], root)
        Assertion("[C-C3]" in normal and "Findings by rule:" in normal, "normal level incomplete")
        Assertion("[C-C3]" not in silent and "Findings by rule:" in silent, "silent level shows findings")
        Assertion.eq(len(super_silent.strip().splitlines()), 1, "super silent shows more than the result")
        Assertion.eq((extreme_code, extreme, extreme_err), (84, "", ""), "extreme silent printed something or did not run")


def JT_check_json_and_output() -> None:
    """
        The JSON report follows contract v2; --output writes it atomically; --ci removes timing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "-f", "json"], root)
        document = json.loads(out)
        Assertion.eq((code, document["schema_version"], document["run"]["status"]), (84, JSON_SCHEMA_VERSION, "findings"), "invalid JSON run")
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


def JT_check_non_utf8_file() -> None:
    """
        A file that is not UTF-8 (latin-1 `é` in a comment quoted by a finding) is reported as `jccs/encoding`, and
        its bytes show as `\\xe9`: the text and JSON outputs encode as UTF-8, and the cache is written, read again
        and gives the same report.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {})
        (root / "main.c").write_bytes(b"int main(void)\n{\n    return 0; /* caf\xe9 */\n}\n")
        code, out, err = run_main(["check", "--no-log", "-f", "json"], root)
        Assertion.eq((code, err.count("internal error")), (84, 0), f"run failed: {err}")
        out.encode("utf-8")
        document = json.loads(out)
        values: list[str] = [str(item["data"].get("value")) for item in document["diagnostics"] if item["data"].get("value")]
        Assertion("/* caf\\xe9 */" in values, f"quoted bytes: {values}")
        Assertion("jccs/encoding" in {item["code"] for item in document["diagnostics"]}, "no encoding finding")
        again, cached, _ = run_main(["check", "--no-log", "-f", "json"], root)
        Assertion.eq((again, json.loads(cached)["diagnostics"]), (code, document["diagnostics"]), "cached run differs")
        code, text, err = run_main(["check", "--no-log", "--no-cache"], root)
        text.encode("utf-8")
        Assertion.eq((code, err.count("internal error")), (84, 0), f"text run failed: {err}")


def JT_check_selection_and_targets() -> None:
    """
        --only, --override, operands, --exclude and --config change what is checked; selectors and rule references are
        qualified IDs, groups or codes, and a bare 2.x ID is refused (exit 2 on the command line, 3 in a config file).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "lib/tool.c": DIRTY_SOURCE})
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "jccs:epitech/global_scope/*"], root)
        Assertion("[C-G7]" in out and "[C-C3]" not in out, "--only ignored")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "C-C*"], root)
        Assertion("[C-C3]" in out and "[C-G7]" not in out, "--only code pattern ignored")
        _, out, _ = run_main(["check", "--no-log", "--ci", "--only", "C-G7", "jccs:epitech/control_structures/goto"], root)
        Assertion("[C-C3]" in out and "[C-G7]" in out, "--only with a code and a qualified ID ignored")
        code, _, err = run_main(["check", "--no-log", "-R", "global_scope/trailing_spaces"], root)
        Assertion(code == 2 and "'global_scope/trailing_spaces' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/global_scope/trailing_spaces (C-G7)?" in err, "bare --only ID accepted")
        _, out, _ = run_main(["check", "--no-log", "--ci", "lib"], root)
        Assertion("lib/tool.c" in out and "src/main.c:" not in out, "operands ignored")
        code, out, _ = run_main(["check", "--no-log", "--ci", "-e", "lib/**"], root)
        Assertion(code == 84 and "lib/tool.c" not in out and "src/main.c:" in out, "--exclude ignored")
        Assertion.eq(run_main(["check", "--no-log", "-R", "C-F4"], root)[0], 0, "C-F4 failed without --override")
        code, _, _ = run_main(["check", "--no-log", "-R", "jccs:epitech/functions/number_of_lines", "-S", "C-F4", "max_lines", "1"], root)
        Assertion.eq(code, 84, "--override ignored")
        code, _, _ = run_main(["check", "--no-log", "-R", "C-F4", "-S", "jccs:epitech/functions/number_of_lines", "max_lines", "1"], root)
        Assertion.eq(code, 84, "--override by qualified ID ignored")
        (root / "bare.ini").write_text("[rules]\ndisable = functions/number_of_lines\n", encoding="utf-8")
        code, _, err = run_main(["check", "--no-log", "--config", "bare.ini"], root)
        Assertion(code == 3 and "did you mean jccs:epitech/functions/number_of_lines (C-F4)?" in err and "migrating-to-3.md" in err, "bare ID accepted in a config file")
        (root / "custom.ini").write_text("[rules]\ndisable = jccs:epitech/control_structures/*\n[rule:C-G7]\nenabled = false\n", encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--ci", "--config", "custom.ini"], root)
        Assertion(code == 0 and "Result: PASSED" in out and "[C-C3]" not in out and "[C-G7]" not in out, "--config ignored")


def JT_check_rulesets() -> None:
    """
        --ruleset selects the ruleset of C for one run (`linux` or `c=gnu`), wins over `[rulesets]` of the project
        config, and refuses an unknown set (exit 2, known sets in the hint; exit 3 in the config file). A rule of
        an unselected set named by --only joins the run alone.

        Returns
        ----------
        None
            Nothing.
    """
    long_line: str = "int main(void)\n{\n    return 1000000000 + 1000000000 + 1000000000 + 1000000000 + 1000000000 + 1000;\n}\n"
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "--ruleset", "linux"], root)
        Assertion(code == 84 and "src/main.c:12:14: major [CLINUX-G1] trailing whitespace" in out and "[C-" not in out, "--ruleset linux ignored")
        Assertion("Rulesets: c=linux" in out, "header does not name the selected set")
        code, out, _ = run_main(["check", "--no-log", "--ci"], root)
        Assertion("[C-C3]" in out and "[CLINUX-" not in out and "Rulesets:" not in out, "default set is not epitech")
        (root / "src/main.c").write_text(long_line, encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--ci", "--ruleset", "c=gnu"], root)
        Assertion(code == 84 and "src/main.c:3:80: minor [CGNU-F1] line is 81 columns long (max 79)" in out and "Rulesets: c=gnu" in out and "[C-" not in out, "--ruleset c=gnu ignored")
        code, _, err = run_main(["check", "--no-log", "--ruleset", "nope"], root)
        Assertion(code == 2 and "Unknown ruleset 'nope'" in err and "Known rulesets: epitech, gnu, linux, make." in err, "unknown --ruleset accepted")
        (root / "src/main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "C-C3", "CLINUX-G1"], root)
        Assertion("[C-C3]" in out and "[CLINUX-G1]" in out and "[C-G7]" not in out, "rule of an unselected set not added by --only")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS/jccs.ini").write_text("[jccs]\nversion = 3\n\n[rulesets]\nc = linux\n", encoding="utf-8")
        _, out, _ = run_main(["check", "--no-log", "--ci"], root)
        Assertion("[CLINUX-G1]" in out and "[C-" not in out and "Rulesets: c=linux" in out, "[rulesets] c = linux ignored")
        _, out, _ = run_main(["check", "--no-log", "--ci", "--ruleset", "epitech"], root)
        Assertion("[C-C3]" in out and "[CLINUX-" not in out, "--ruleset did not win over [rulesets]")
        (root / ".JCCS/jccs.ini").write_text("[jccs]\nversion = 3\n\n[rulesets]\nc = nope\n", encoding="utf-8")
        code, _, err = run_main(["check", "--no-log"], root)
        Assertion(code == 3 and "Unknown ruleset 'nope' for c in [rulesets]." in err and "epitech, gnu, linux" in err, "unknown [rulesets] set accepted")
        (root / ".JCCS/jccs.ini").write_text("[jccs]\nversion = 2\n", encoding="utf-8")
        code, _, err = run_main(["check", "--no-log"], root)
        Assertion(code == 3 and "configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later." in err, "2.x configuration accepted")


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
        code, out, _ = run_main(["check", "--no-log", "--min-severity", "info", "--only", "jccs:epitech/advanced/static"], root)
        Assertion("C-A4" in out and code == 0, "heuristic review item failed the run without --strict")
        code, out, _ = run_main(["check", "--no-log", "--strict", "--only", "C-A4"], root)
        Assertion.eq(code, 84, "--strict did not count the heuristic review item")
        Assertion("heuristic review item(s)" in out, "result line does not explain the counted review items")
        code, _, _ = run_main(["check", "--no-log", "--strict", "--only", "jccs:epitech/functions/coherence_of_functions"], root)
        Assertion.eq(code, 0, "--strict counted a manual review item")


def JT_check_min_severity() -> None:
    """
        --min-severity (default minor) hides lower diagnostics from the output and every report, including the ones that
        count toward failure, says how many it hid and how many of them count, and never changes the exit code.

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
        Assertion(code == 84 and "[C-L3" not in out and "[C-C3]" not in out, "a finding below fatal was shown")
        Assertion(" counted)" in out and "Result: FAILED" in out, f"hidden counted findings not named: {out}")
        code, out, _ = run_main(["check", "--no-log", "--fail-on", "major", "--min-severity", "major"], root)
        Assertion(code == 84 and "[C-L3" not in out and "[C-C3]" in out, "minor finding shown above the minimum")
        target: Path = Path(reports) / "r.json"
        Assertion.eq(run_main(["check", "--no-log", "-s", "--report", f"json:{target}"], root)[0], 84, "json run failed")
        document = json.loads(target.read_text(encoding="utf-8"))
        Assertion(document["run"]["min_severity"] == "minor" and document["summary"]["hidden"] > 0, "json lacks min_severity or hidden")
        Assertion(all(item["severity"] != "info" for item in document["diagnostics"]), "json report kept hidden diagnostics")
        Assertion.eq(run_main(["check", "--no-log", "--min-severity", "high"], root)[0], 2, "invalid level accepted")


def JT_check_timeout() -> None:
    """
        `--timeout`: a budget spent at once leaves every file with a `jccs/timeout` line, says `TIMEOUT` with the
        reason and exits 5, which `--exit-zero` keeps; the JSON status is `timeout`; the run is not recorded in the
        history; a budget not spent changes nothing; a value <= 0, `--fix` and `--rollback` are refused (exit 2).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/util.c": CLEAN_SOURCE})
        global_directory: Path = Path(directory) / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(global_directory)}

        def run(argv: list[str]) -> tuple[int, str, str]:
            out: io.StringIO = io.StringIO()
            err: io.StringIO = io.StringIO()
            code: int = main(argv, Services(io.StringIO(), out, err, env, root, addon_candidates=()))
            return code, out.getvalue(), err.getvalue()

        code, out, err = run(["check", "--no-color", "--no-log", "--timeout", "0.000001"])
        lines: list[str] = [line for line in out.splitlines() if "[jccs/timeout]" in line]
        Assertion.eq((code, len(lines)), (5, 2), f"cut run: {out}")
        Assertion("Result: TIMEOUT (time budget of 1e-06 s exceeded: 2 file(s) not analysed;" in out and "no file to analyse" not in err, f"result line: {out} {err}")
        Assertion.eq(run(["check", "--no-log", "--timeout", "0.000001", "--exit-zero"])[0], 5, "--exit-zero keeps 5")
        code, out, _ = run(["check", "--no-log", "--timeout", "0.000001", "-f", "json"])
        document: dict[str, Any] = json.loads(out)
        Assertion.eq((document["run"]["status"], document["run"]["exit_code"]), ("timeout", 5), "json status")
        Assertion.eq(sorted(item["path"] for item in document["diagnostics"] if item["rule"] == "jccs/timeout"), ["src/main.c", "src/util.c"], "json files")
        Assertion(not any(global_directory.glob("history*.sqlite")), "a cut run was recorded")
        code, out, _ = run(["check", "--no-color", "--no-log", "--timeout", "600"])
        Assertion.eq((code, "jccs/timeout" in out), (84, False), "a budget not spent")
        for argv in (["check", "--timeout", "0"], ["check", "--timeout", "soon"], ["check", "--timeout", "5", "--fix"], ["check", "--timeout", "5", "--rollback"]):
            Assertion.eq(run(argv)[0], 2, f"{argv} accepted")


def JT_check_usage_errors() -> None:
    """
        A missing baseline file, invalid combinations and missing paths are refused with the right exit codes.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        code, _, err = run_main(["check", "--baseline", "b.json"], root)
        Assertion(code == 3 and "baseline file 'b.json' does not exist" in err, f"missing baseline accepted: {err}")
        Assertion.eq(run_main(["check", "--strict", "--fail-on", "major"], root)[0], 2, "--strict conflict accepted")
        Assertion.eq(run_main(["check", "--strict", "--fail-on", "info", "--no-log"], root)[0], 0, "--strict with --fail-on info refused")
        Assertion.eq(run_main(["check", "--extreme-silent", "-f", "json"], root)[0], 2, "K3 not enforced")
        Assertion.eq(run_main(["check", "missing.c"], root)[0], 4, "missing operand not an environment error")
        Assertion.eq(run_main(["check", "-r", "nowhere"], root)[0], 4, "missing root not an environment error")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS/jccs.ini").write_text("[jccs]\nfail_onn = minor\n", encoding="utf-8")
        code, _, err = run_main(["check", "--no-log"], root)
        Assertion(code == 3 and "hint: Did you mean 'fail_on'?" in err, "invalid config not exit 3")


def JT_check_limits_outputs() -> None:
    """
        `[limits]` shows in every output: the Limits line of the text report (REJECTED, then ACCEPTED), the
        machine-readable `jccs: limits:` line on stderr under `--ci`, the `limits` object of JSON and SARIF, and the
        GitHub annotation, job summary and `limits` step output; a run over a limit exits 84.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / ".git").mkdir()
        (root / ".JCCS").mkdir()
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = fatal\n\n[limits]\nname = Epitech TA\nfatal = 0\nmajor = 0\n", encoding="utf-8")
        (root / "a.c").write_text("int helper(void)\n{\n    goto x;\nx:\n    return 1;\n}\n", encoding="utf-8")
        code, out, _ = run_main(["check", "--no-history"], root)
        Assertion(code == 84 and "Limits (Epitech TA): REJECTED - fatal 0/0, major " in out and "Epitech TA would reject this project: major " in out, f"text: {out}")
        code, _, err = run_main(["check", "--ci", "--no-history"], root)
        Assertion(code == 84 and 'jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=' in err, f"--ci line: {err}")
        code, out, _ = run_main(["check", "-f", "json", "--no-history"], root)
        limits: dict[str, Any] = json.loads(out)["run"]["limits"]
        Assertion(limits["status"] == "rejected" and limits["exceeded"] == ["major"] and limits["severities"]["fatal"] == {"findings": 0, "tolerated": 0}, f"json: {limits}")
        code, out, _ = run_main(["check", "-f", "sarif", "--no-history"], root)
        Assertion.eq(json.loads(out)["runs"][0]["properties"]["limits"]["status"], "rejected", "sarif")
        run_main(["check", "--report", "html:report.html", "-s", "--no-history"], root)
        Assertion("limits\">Limits (Epitech TA): REJECTED - fatal 0/0, major " in (root / "report.html").read_text(encoding="utf-8"), "html paragraph")
        output: Path = root / "github-output"
        summary: Path = root / "github-summary"
        services_env: dict[str, str] = {"GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
        stdout: io.StringIO = io.StringIO()
        stderr: io.StringIO = io.StringIO()
        main(["check", "--ci", "--no-history"], Services(io.StringIO(), stdout, stderr, services_env, root, addon_candidates=()))
        Assertion("::error title=Epitech TA limits::Epitech TA would reject this project" in stdout.getvalue(), f"annotation: {stdout.getvalue()}")
        Assertion("limits=rejected" in output.read_text(encoding="utf-8") and "**Epitech TA limits: rejected**" in summary.read_text(encoding="utf-8"), "step output and summary")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = fatal\n\n[limits]\nname = Epitech TA\nmajor = 50\n", encoding="utf-8")
        code, out, _ = run_main(["check", "--no-history"], root)
        Assertion(code == 0 and "Limits (Epitech TA): ACCEPTED - major " in out and "Epitech TA would accept this project." in out, f"accepted: {out}")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = fatal\n", encoding="utf-8")
        code, out, err = run_main(["check", "--ci", "-f", "json", "--no-history"], root)
        Assertion(json.loads(out)["run"]["limits"] is None and "Limits (" not in out and "limits:" not in err, "no limits")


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
        logs = list((root / ".JCCS/logs").glob("*.jsonl"))
        Assertion(len(logs) == 1 and json.loads(logs[0].read_text(encoding="utf-8").splitlines()[0])["message"] == "check started", "JSON log missing")
        Assertion("check started" in err, "--show-log ignored")


def _cache_options(argv: list[str], cwd: Path) -> CheckOptions:
    """
        Check options read from a `check` command line.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments, `check` included.
        cwd : Path
            Working directory.

        Returns
        ----------
        CheckOptions
            The options.
    """
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, cwd, addon_candidates=())
    return read_options(ArgumentParser(ROOT_COMMAND).parse(argv), services)


def JT_check_cache_config_keys() -> None:
    """
        `[jccs] cache` and `cache_dir` default to true and .JCCS/cache, are read from the file, rejected with
        exit 3 (file and line) when invalid, and documented in the generated template.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        defaults: ProjectConfig = load_project_config(None)
        Assertion(defaults.cache is True and defaults.cache_dir == Path(".JCCS/cache"), "invalid cache defaults")
        jccs: Path = ensure_project_directory(root)
        template: str = (jccs / "jccs.ini").read_text(encoding="utf-8")
        Assertion("\ncache = true\n" in template and "\ncache_dir = .JCCS/cache\n" in template, "cache keys missing from the template")
        generated: ProjectConfig = load_project_config(jccs)
        Assertion(generated.cache is True and generated.cache_dir == Path(".JCCS/cache"), "template values differ from the defaults")
        (jccs / "jccs.ini").write_text("[jccs]\ncache = false\ncache_dir = build/jccs-cache\n", encoding="utf-8")
        config: ProjectConfig = load_project_config(jccs)
        Assertion(config.cache is False and config.cache_dir == Path("build/jccs-cache"), "cache keys not read")
        Assertion.eq(config.cache_directory(root), root / "build/jccs-cache", "cache_dir not resolved against the root")
        (jccs / "jccs.ini").write_text("[jccs]\nfail_on = minor\n\ncache = maybe\n", encoding="utf-8")
        try:
            load_project_config(jccs)
            Assertion(False, "invalid cache value accepted")
        except ProjectConfigError as error:
            Assertion(error.line == 4 and "'cache'" in str(error), f"invalid location: {error}")
        code, _, err = run_main(["check", "--no-log"], root)
        Assertion(code == 3 and f"{jccs / 'jccs.ini'}:4: Invalid value 'maybe' for 'cache' in [jccs]" in err, f"invalid cache value not exit 3: {err}")


def JT_check_cache_flags() -> None:
    """
        `--cache DIR` and `--no-cache` are accepted and conflict (exit 2); `--ci` turns the cache off unless
        `--cache` is given.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        default: CheckOptions = _cache_options(["check"], root)
        Assertion(default.use_cache is None and default.cache_directory is None, "cache decided without flag")
        off: CheckOptions = _cache_options(["check", "--no-cache"], root)
        Assertion(off.use_cache is False and off.cache_directory is None, "--no-cache ignored")
        given: CheckOptions = _cache_options(["check", "--cache", "tmp/cache"], root / "src")
        Assertion(given.use_cache is True and given.cache_directory == root / "src/tmp/cache", "--cache not relative to the current directory")
        Assertion(_cache_options(["check", "--ci"], root).use_cache is False, "--ci keeps the cache")
        ci_given: CheckOptions = _cache_options(["check", "--ci", "--cache", "c"], root)
        Assertion(ci_given.use_cache is True and ci_given.cache_directory == root / "c", "--ci --cache refused the cache")
        for argv in (["check", "--no-log", "--no-cache"], ["check", "--no-log", "--cache", "c"]):
            Assertion.eq(run_main(argv, root)[0], 0, f"{argv} refused")
        for argv in (["check", "--cache", "c", "--no-cache"], ["check", "--no-cache", "--cache", "c"]):
            code, _, err = run_main(argv, root)
            Assertion(code == 2 and "--cache" in err and "--no-cache" in err, f"{argv} conflict not exit 2")


def JT_check_cache_directory_resolution() -> None:
    """
        resolve_cache_directory: --no-cache wins, then --cache, then the config.

        Returns
        ----------
        None
            Nothing.
    """
    root: Path = Path("/project")
    flag: Path = Path("/elsewhere/cache")
    enabled: ProjectConfig = ProjectConfig()
    disabled: ProjectConfig = ProjectConfig(cache=False)
    absolute: ProjectConfig = ProjectConfig(cache_dir=Path("/var/cache/jccs"))
    cases: list[tuple[ProjectConfig, CheckOptions, Path | None]] = [
        (enabled, CheckOptions(), root / ".JCCS/cache"),
        (disabled, CheckOptions(), None),
        (absolute, CheckOptions(), Path("/var/cache/jccs")),
        (enabled, CheckOptions(use_cache=False), None),
        (disabled, CheckOptions(use_cache=False), None),
        (enabled, CheckOptions(use_cache=False, cache_directory=flag), None),
        (enabled, CheckOptions(use_cache=True, cache_directory=flag), flag),
        (disabled, CheckOptions(use_cache=True, cache_directory=flag), flag),
        (disabled, CheckOptions(cache_directory=flag), flag),
        (disabled, CheckOptions(use_cache=True), root / ".JCCS/cache"),
        (enabled, CheckOptions(use_cache=True), root / ".JCCS/cache"),
    ]
    for config, options, expected in cases:
        Assertion.eq(resolve_cache_directory(root, config, options), expected, f"invalid cache directory for {config.cache}, {options.use_cache}, {options.cache_directory}")


def JT_check_cache_paths() -> None:
    """
        --paths lists the cache directory, or says it is disabled.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE})
        code, out, _ = run_main(["--paths"], root / "src")
        Assertion(code == 0 and f"cache: {root / '.JCCS' / 'cache'}" in out.splitlines(), f"cache path missing: {out}")
        (root / ".JCCS").mkdir()
        (root / ".JCCS/jccs.ini").write_text("[jccs]\ncache_dir = /var/tmp/jccs\n", encoding="utf-8")
        Assertion(("cache", Path("/var/tmp/jccs")) in project_paths(root), "absolute cache_dir not kept")
        (root / ".JCCS/jccs.ini").write_text("[jccs]\ncache = false\n", encoding="utf-8")
        code, out, _ = run_main(["--paths"], root)
        Assertion(code == 0 and f"cache: {CACHE_DISABLED}" in out.splitlines(), f"disabled cache not reported: {out}")


def _comparable(document: dict[str, Any]) -> dict[str, Any]:
    """
        Part of a JSON report that must not depend on the cache: diagnostics, fixes and summary without the cache
        counter.

        Parameters
        ----------
        document : dict[str, Any]
            The JSON report.

        Returns
        ----------
        dict[str, Any]
            The comparable part.
    """
    summary: dict[str, Any] = json.loads(json.dumps(document["summary"]))
    del summary["files"]["cache_hits"]
    return {"diagnostics": document["diagnostics"], "fixes": document["fixes"], "summary": summary, "status": document["run"]["status"]}


def JT_check_cache_runs() -> None:
    """
        `check` reuses its cache: same JSON report cold, warm and with `--no-cache`, `cache_hits` and `run.cache`
        filled, a `--verbose` trace line; `--ci` writes no cache unless `--cache` names a directory.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"src/main.c": DIRTY_SOURCE, "src/lib.c": HEADER + "int lib_value(void)\n{\n    return 1;\n}\n", "src/lib.h": HEADER + "int lib_value(void);\n"}
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, files)
        cold: dict[str, Any] = json.loads(run_main(["check", "--no-log", "-f", "json", "--min-severity", "info"], root)[1])
        code, out, err = run_main(["check", "--no-log", "-f", "json", "--min-severity", "info", "-V"], root)
        warm: dict[str, Any] = json.loads(out)
        fresh: dict[str, Any] = json.loads(run_main(["check", "--no-log", "-f", "json", "--min-severity", "info", "--no-cache"], root)[1])
        Assertion(code == 84 and _comparable(cold) == _comparable(warm) == _comparable(fresh), "cached report differs")
        Assertion.eq((cold["summary"]["files"]["cache_hits"], warm["summary"]["files"]["cache_hits"], fresh["summary"]["files"]["cache_hits"]), (0, 3, 0), "invalid cache_hits")
        Assertion.eq(warm["run"]["cache"], {"enabled": True, "directory": str(root / ".JCCS/cache")}, "invalid run.cache")
        Assertion.eq(fresh["run"]["cache"], {"enabled": False, "directory": None}, "invalid run.cache without cache")
        Assertion(f"jccs: info: cache: 3/3 file(s) from cache ({root / '.JCCS/cache'})" in err.splitlines(), f"cache trace missing: {err}")
        Assertion("jccs: info: cache: off" in run_main(["check", "--no-log", "--no-cache", "-V"], root)[2].splitlines(), "disabled cache not traced")
        text_cold: str = run_main(["check", "--no-log", "--no-cache"], root)[1]
        Assertion.eq(run_main(["check", "--no-log"], root)[1], text_cold, "text output changed by the cache")
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, files)
        run_main(["check", "--no-log", "--ci"], root)
        Assertion(not (root / ".JCCS/cache").exists(), "--ci wrote the cache")
        code, out, _ = run_main(["check", "--no-log", "--ci", "--cache", "ci-cache", "-f", "json"], root)
        Assertion((root / "ci-cache/cache.sqlite").is_file() and not (root / ".JCCS/cache").exists(), "--ci --cache did not write its directory")
        second: dict[str, Any] = json.loads(run_main(["check", "--no-log", "--ci", "--cache", "ci-cache", "-f", "json"], root)[1])
        Assertion.eq(second["summary"]["files"]["cache_hits"], 3, "--ci --cache did not read its directory")
        Assertion.eq(_comparable(second), _comparable(json.loads(out)), "--ci --cache report differs")


def JT_check_cache_after_fix() -> None:
    """
        `check --fix` stores the analysis of the fixed files: the next check serves them from the cache, with the
        same report as without cache.

        Returns
        ----------
        None
            Nothing.
    """
    fixable: str = HEADER + "int main(void)\n{\n    int a = 1+2;\n\n    return a; \n}"
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/main.c": fixable, "src/lib.c": HEADER + "int lib_value(void)\n{\n    return 1;\n}\n"})
        run_main(["check", "--no-log"], root)
        fixed: dict[str, Any] = json.loads(run_main(["check", "--no-log", "--fix", "--no-backup", "-f", "json", "--min-severity", "info"], root)[1])
        Assertion(fixed["summary"]["fixed"] > 0, "nothing fixed")
        after: dict[str, Any] = json.loads(run_main(["check", "--no-log", "-f", "json", "--min-severity", "info"], root)[1])
        fresh: dict[str, Any] = json.loads(run_main(["check", "--no-log", "--no-cache", "-f", "json", "--min-severity", "info"], root)[1])
        Assertion.eq(after["summary"]["files"]["cache_hits"], 2, "fixed file not stored in the cache")
        Assertion.eq(_comparable(after), _comparable(fresh), "cached report after --fix differs")
        Assertion.eq(fixed["diagnostics"], fresh["diagnostics"], "--fix report differs from the next check")



def JT_check_long_run_warning() -> None:
    """
        A check estimated to last `LONG_RUN_SECONDS` or more warns on stderr before the analysis (file count,
        duration, source), even with `--format json` (stdout stays the report); `--silent` hides it; a short run
        prints nothing.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.engine.forecast as forecast

    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE, "src/other.c": CLEAN_SOURCE})
        short: str = run_main(["check", "--no-log", "--no-cache"], root)[2]
        saved: float = forecast.LONG_RUN_SECONDS
        forecast.LONG_RUN_SECONDS = 0.0
        try:
            code, out, err = run_main(["check", "--no-log", "--no-cache"], root)
            json_code, json_out, json_err = run_main(["check", "--no-log", "--no-cache", "--format", "json"], root)
            silent: str = run_main(["check", "--no-log", "--no-cache", "-s"], root)[2]
        finally:
            forecast.LONG_RUN_SECONDS = saved
        Assertion("files to analyse" not in short, f"short run warned: {short}")
        Assertion(code == 0 and "jccs: warning: 2 files to analyse: this check may take about 1 s (estimated from the file sizes)" in err,
                  f"warning: {err}")
        Assertion(json_code == 0 and json.loads(json_out) and "files to analyse" in json_err, "json run")
        Assertion("files to analyse" not in silent, f"--silent printed it: {silent}")


class _Terminal(io.StringIO):
    """
        In-memory stream that says it is a terminal.
        (StringIO -> _Terminal)
    """

    def isatty(self) -> bool:
        """
            Claim to be a terminal.

            Returns
            ----------
            bool
                Always True.
        """
        return True


def _run_on_terminal(argv: list[str], root: Path, stdin: str = "", env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with a stderr that is a terminal.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        root : Path
            Working directory.
        stdin : str
            Standard input.
        env : dict[str, str] | None
            Environment variables (none by default).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: _Terminal = _Terminal()
    code: int = main(argv, Services(io.StringIO(stdin), stdout, stderr, env or {}, root, addon_candidates=()))
    return code, stdout.getvalue(), stderr.getvalue()


def JT_check_progress_line() -> None:
    """
        On a terminal stderr without colours, `jccs check` rewrites one progress line in place (carriage return, erase line)
        through every step of the run: `Configuring`, `Loading`, `Building context`, `Reading`, `Parsing`, `Checking <done>/<total> files (<percent>%)` from
        0, `Checking project rules`, `Finishing` (files, then findings), and erases it before the report, which it
        announces with `Writing report`; stdout never gets it. Not printed when stderr is not a terminal, with `--silent`, `--ci` or `--stdin`.

        Returns
        ----------
        None
            Nothing.
    """
    erase: str = "\r\x1b[2K"
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE, "src/other.c": DIRTY_SOURCE})
        code, out, err = _run_on_terminal(["check", "--no-log", "--no-cache", "--no-history", "--no-color"], root)
        steps: list[str] = ["Configuring 0/3 steps (0%)", "Configuring 1/3 steps (33%)", "Configuring 2/3 steps (66%)", "Configuring 3/3 steps (100%)",
                            "Loading 0/2 files (0%)", "Loading 2/2 files (100%)", "Building context 0/2 files (0%)", "Building context 2/2 files (100%)",
                            "Reading 1/2 files (50%)", "Reading 2/2 files (100%)", "Parsing 1/2 files (50%)",
                            "Parsing 2/2 files (100%)", "Checking 0/2 files (0%)", "Checking 1/2 files (50%)", "Checking 2/2 files (100%)",
                            "Checking project rules 0/2 checks (0%)", "Checking project rules 1/2 checks (50%)", "Checking project rules 2/2 checks (100%)",
                            "Finishing 0/2 files (0%)", "Finishing 1/2 files (50%)", "Finishing 2/2 files (100%)", "Finishing 0/11 findings (0%)",
                            "Finishing 11/11 findings (100%)"]
        Assertion.eq(err, "".join(erase + step + (erase if "(100%)" in step else "") for step in steps) + erase + "Writing report 0/1 report (0%)" + erase,
                     "progress line, erased at the end of each step")
        Assertion(code == 84 and erase not in out and "Checking" not in out, f"stdout: {out!r}")
        _, _, err = _run_on_terminal(["check", "--no-log", "--no-history", "--no-color"], root)
        Assertion("Reading cache 0/2 files (0%)" in err and "Saving cache 2/2 files (100%)" in err, f"first cached run: {err!r}")
        _, _, err = _run_on_terminal(["check", "--no-log", "--no-history", "--no-color"], root)
        Assertion("Indexing 6/6 files (100%)" in err and "Reading cache 2/2 files (100%)" in err and "Saving cache" not in err, f"warm run: {err!r}")
        _, _, err = _run_on_terminal(["check", "--no-log", "--no-color"], root, env={"JCCS_GLOBAL_DIR": str(Path(directory) / "global")})
        Assertion(err.endswith(erase + "Recording history 0/1 run (0%)" + erase), f"history step: {err[-120:]!r}")
        for argv in (["-s"], ["--ci"]):
            Assertion(erase not in _run_on_terminal(["check", "--no-log", "--no-cache", "--no-history", *argv], root)[2], f"{argv} printed the line")
        Assertion(erase not in _run_on_terminal(["check", "--no-log", "--no-cache", "--stdin", "--stdin-filename", "src/main.c"], root, CLEAN_SOURCE)[2], "--stdin printed it")
        Assertion(erase not in run_main(["check", "--no-log", "--no-cache", "--no-history"], root)[2], "not a terminal")


def JT_check_progress_bar() -> None:
    """
        With colours, the progress line is a bar as wide as the terminal minus one column: the label, then the bar,
        whose done part goes from red to green, with the percentage in its middle drawn in the opposite colour of the
        cell under it; a terminal too narrow gets the label and the percentage alone; the line is erased before any
        other write (`ClearingStream`) and when its step is done; `jccs check` draws it on a colour terminal and erases
        it before the report.

        Returns
        ----------
        None
            Nothing.
    """
    import re

    from sources.engine.progress import CheckProgress
    from sources.outputs.terminal.progress import ClearingStream, ProgressLine, render_bar

    def visible(text: str) -> str:
        return re.sub(r"\x1b\[[0-9;]*m", "", text)

    line: str = render_bar("Checking 1/2 files", 50, 60)
    Assertion.eq(len(visible(line)), 59, "bar width")
    Assertion(visible(line).startswith("Checking 1/2 files ") and "50%" in visible(line), f"label and percentage: {visible(line)!r}")
    Assertion("\x1b[48;2;127;127;0m" in line and "\x1b[48;2;48;48;48m" in line, f"done and empty backgrounds: {line!r}")
    Assertion("\x1b[38;2;207;207;207m" in line or "\x1b[38;2;128;128;255m" in line, f"percentage in the opposite colour: {line!r}")
    full: str = render_bar("Checking 2/2 files", 100, 60)
    Assertion("\x1b[48;2;0;255;0m" in full and "\x1b[38;2;255;0;255m" in full and "48;2;48;48;48" not in full, f"full bar: {full!r}")
    Assertion.eq(render_bar("Checking 1/2 files", 50, 25), "Checking 1/2 files (50%)", "narrow terminal")
    stream: io.StringIO = io.StringIO()
    progress_line: ProgressLine = ProgressLine(stream, color=True, width=40)
    progress_line.update(CheckProgress("Checking", 1, 2))
    progress_line.update(CheckProgress("Checking", 1, 2))
    Assertion.eq(stream.getvalue().count("\r"), 1, "same state written twice")
    warned: ClearingStream = ClearingStream(stream, progress_line)
    warned.write("jccs: warning: slow\n")
    Assertion(stream.getvalue().endswith("\r\x1b[2Kjccs: warning: slow\n") and progress_line.shown is None, f"warning after the bar: {stream.getvalue()!r}")
    warned.write("more\n")
    Assertion(stream.getvalue().endswith("slow\nmore\n"), "no erase when the line is not shown")
    progress_line.update(CheckProgress("Checking", 2, 2))
    Assertion(stream.getvalue().endswith("\r\x1b[2K") and progress_line.shown is None, "a finished step is erased")
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE, "src/other.c": DIRTY_SOURCE})
        code, out, err = _run_on_terminal(["check", "--no-log", "--no-cache", "--no-history"], root)
        Assertion(code == 84 and "\x1b[48;2;" in err and err.endswith("\r\x1b[2K") and "\x1b[48;2;" not in out, f"stderr: {err!r}")


def JT_check_fix_progress_line() -> None:
    """
        With `--fix`, the progress line of a terminal stderr goes on with the fix passes: `Collecting fixes` over the
        files with fixable diagnostics, `Fixing <done>/<total> files` over the files with fixes, then `Checking` over the
        fixed contents, and is erased before the summary; stdout never gets it. Not printed when stderr is not a
        terminal.

        Returns
        ----------
        None
            Nothing.
    """
    erase: str = "\r\x1b[2K"
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": CLEAN_SOURCE, "src/other.c": DIRTY_SOURCE})
        code, out, err = _run_on_terminal(["check", "--no-log", "--no-cache", "--no-history", "--fix", "--diff", "--no-color"], root)
        fixing: list[str] = ["Collecting fixes 0/1 file (0%)", "Collecting fixes 1/1 file (100%)", "Fixing 0/1 file (0%)", "Fixing 1/1 file (100%)",
                             "Checking 1/2 files (50%)", "Checking 2/2 files (100%)",
                             "Collecting fixes (pass 2) 0/1 file (0%)", "Collecting fixes (pass 2) 1/1 file (100%)"]
        Assertion(("".join(erase + step + (erase if "(100%)" in step else "") for step in fixing) + "jccs: 1 file(s) would change") in err, f"stderr: {err!r}")
        Assertion(code == 84 and "Fixing" not in out, f"stdout: {out!r}")
        Assertion("Fixing" not in run_main(["check", "--no-log", "--no-cache", "--no-history", "--fix", "--diff"], root)[2], "not a terminal")


def _parallel_project(directory: str) -> Path:
    """
        A small C project of twelve files, clean and dirty, for the `--parallel` tests.

        Parameters
        ----------
        directory : str
            Temporary directory.

        Returns
        ----------
        Path
            The project root.
    """
    files: dict[str, str] = {f"src/file_{index:02}.c": DIRTY_SOURCE if index % 3 == 0 else CLEAN_SOURCE for index in range(12)}
    files["include/lib.h"] = HEADER + "int lib_value(void);\n"
    return _project(directory, files)


def JT_check_parallel_same_report() -> None:
    """
        `--parallel 1`, `--parallel 4`, `-p auto` and the default give the same text and JSON reports and exit code.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _parallel_project(directory)
        base: list[str] = ["check", "--no-log", "--no-cache", "--no-history", "--min-severity", "info"]
        code, text, _ = run_main(base, root)
        document: dict[str, Any] = json.loads(run_main([*base, "-f", "json"], root)[1])
        Assertion(code == 84 and "src/file_00.c" in text, f"default run: {code}")
        for argv in (["--parallel", "1"], ["--parallel", "4"], ["-p", "auto"], ["-p", "2"]):
            other_code, other_text, _ = run_main([*base, *argv], root)
            Assertion.eq((other_code, other_text), (code, text), f"{argv} changed the text report")
            other: dict[str, Any] = json.loads(run_main([*base, *argv, "-f", "json"], root)[1])
            Assertion.eq(_comparable(other), _comparable(document), f"{argv} changed the JSON report")


def JT_check_parallel_options() -> None:
    """
        `--parallel` reaches the check options: None without the flag and for `auto`, the number otherwise, 1 for a
        `--stdin` buffer whatever the flag.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        Assertion(_cache_options(["check"], root).parallel is None, "default not auto")
        Assertion(_cache_options(["check", "--parallel", "auto"], root).parallel is None, "auto not None")
        Assertion.eq(_cache_options(["check", "-p", "1"], root).parallel, 1, "-p 1 lost")
        Assertion.eq(_cache_options(["check", "--parallel", "4"], root).parallel, 4, "--parallel 4 lost")
        Assertion.eq(_cache_options(["check", "-p", "4", "--stdin", "--stdin-filename", "a.c"], root).parallel, 1, "--stdin not serial")


def JT_check_parallel_refusals() -> None:
    """
        `--parallel 0`, a negative or a non-number value, and a missing value exit 2 with the expected message.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/main.c": CLEAN_SOURCE})
        for value in ("0", "x", "-3", "AUTO", "1.5"):
            code, out, err = run_main(["check", "--no-log", "--parallel", value], root)
            Assertion(code == 2 and out == "", f"--parallel {value} not refused")
            Assertion(f"Invalid value '{value}' for <n> of '--parallel': expected a number >= 1 or auto" in err, f"--parallel {value}: {err}")
        Assertion.eq(run_main(["check", "--no-log", "--parallel"], root)[0], 2, "missing value accepted")


def JT_check_parallel_stdin_and_log() -> None:
    """
        `--stdin` with `--parallel 4` checks the buffer in one process; the run log and `-V` record the worker count.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _parallel_project(directory)
        argv: list[str] = ["check", "--no-log", "--no-cache", "-V", "--parallel", "4", "--stdin", "--stdin-filename", "src/file_00.c"]
        code, out, err = _run_on_terminal(argv, root, DIRTY_SOURCE)
        Assertion(code == 84 and "src/file_00.c:10:5: major [C-C3]" in out, f"--stdin with --parallel 4: {code} {out}")
        Assertion("jccs: info: workers: 1" in err.splitlines(), f"--stdin not serial: {err}")
        _, _, err = run_main(["check", "--no-cache", "--no-history", "-V", "--parallel", "4"], root)
        Assertion("jccs: info: workers: 4" in err.splitlines(), f"worker count not traced: {err}")
        logs: list[Path] = list((root / ".JCCS/logs").glob("*.jar-log"))
        Assertion(len(logs) == 1 and "workers: 4" in logs[0].read_text(encoding="utf-8"), "worker count missing from the run log")
        _, _, err = run_main(["check", "--no-log", "--no-cache", "--no-history", "-V", "-p", "1"], root)
        Assertion("jccs: info: workers: 1" in err.splitlines(), f"-p 1 not serial: {err}")
        _, _, err = run_main(["check", "--no-log", "--no-cache", "--no-history", "-V"], root)
        Assertion("jccs: info: workers: 1" in err.splitlines(), f"small auto run not serial: {err}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `check` subcommand (sources/subcommands/check/ and sources/outputs/).
JTT_JCCS_APPLICATION_Check: JarTest = JarTest()
JTT_JCCS_APPLICATION_Check.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Check.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Check))
