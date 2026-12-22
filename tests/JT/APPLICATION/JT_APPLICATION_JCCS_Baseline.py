import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import BASELINE_SCHEMA_VERSION
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.enums import ExitCode, SeverityLevel
from sources.insights.baseline import apply_baseline, hideable
from sources.utils.schema import schema_errors
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import DIRTY_SOURCE, HEADER, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Flags of every run of this group: no colour, no log, no history.
QUIET: tuple[str, ...] = ("--no-color", "--no-log", "--no-history")

# A second source file with one minor finding (C-G7 trailing space), added after the baseline is written.
NEW_SOURCE: str = HEADER + "int other(void)\n{\n    return 1; \n}\n"

# JSON schema of the report (summary.baseline).
REPORT_SCHEMA: Path = Path(__file__).resolve().parents[3] / "sources" / "outputs" / "json" / "report.schema.json"


def _check(root: Path, *flags: str) -> tuple[int, str, str]:
    """
        Run `jccs check` in a project with the quiet flags.

        Parameters
        ----------
        root : Path
            Project root (working directory).
        *flags : str
            Extra flags and paths.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    return run_main(["check", *QUIET, *flags], root)


def _written(root: Path) -> Path:
    """
        Write the baseline file `base.json` of a project with one major and one minor finding.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        Path
            The baseline file.
    """
    code, _, err = _check(root, "--baseline-write", "base.json", "-s")
    Assertion.eq(code, int(ExitCode.OK), f"--baseline-write exit code: {err}")
    return root / "base.json"


def JT_baseline_write_file() -> None:
    """
        `--baseline-write` exits 0 although the run has findings, says how many it wrote, and writes a sorted JSON file
        with one finding per line (fingerprint, rule, path) and the schema version.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        code, _, err = _check(root, "--baseline-write", "base.json", "-s")
        Assertion.eq(code, int(ExitCode.OK), "exit code")
        Assertion("baseline written to base.json: 2 finding(s)" in err, f"stderr: {err}")
        text: str = (root / "base.json").read_text(encoding="utf-8")
        document: dict[str, Any] = json.loads(text)
        Assertion.eq(document["schema_version"], BASELINE_SCHEMA_VERSION, "schema version")
        Assertion.eq(sorted(document), ["created", "findings", "jccs_version", "schema_version"], "keys")
        Assertion.eq([sorted(entry) for entry in document["findings"]], [["fingerprint", "path", "rule"]] * 2, "entry keys")
        Assertion.eq(document["findings"], sorted(document["findings"], key=lambda entry: (entry["path"], entry["rule"], entry["fingerprint"])), "sorted")
        rows: list[str] = [line for line in text.splitlines() if '"fingerprint"' in line]
        Assertion.eq(len(rows), 2, "one finding per line")


def JT_baseline_hides_known() -> None:
    """
        `--baseline` hides the known findings: exit 0, no finding shown, the summary line counts them; a new finding is
        the only one shown and fails the run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        _written(root)
        code, out, _ = _check(root, "--baseline", "base.json")
        Assertion.eq(code, int(ExitCode.OK), f"known findings still fail: {out}")
        Assertion("Baseline: 2 known finding(s) hidden, 0 fixed\n" in out, f"summary: {out}")
        Assertion("C-C3" not in out and "C-G7" not in out, f"known finding shown: {out}")
        (root / "other.c").write_text(NEW_SOURCE, encoding="utf-8")
        code, out, _ = _check(root, "--baseline", "base.json")
        Assertion.eq(code, int(ExitCode.FINDINGS), "a new finding must fail")
        Assertion("other.c" in out and "main.c:" not in out, f"only the new finding is shown: {out}")
        Assertion("Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)" in out, f"outcome: {out}")


def JT_baseline_fixed_and_prune() -> None:
    """
        A known finding that is gone counts as fixed, with the advice to prune; writing the file again prunes it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        baseline: Path = _written(root)
        (root / "main.c").write_text(DIRTY_SOURCE.replace("return 0; \n", "return 0;\n"), encoding="utf-8")
        code, out, _ = _check(root, "--baseline", "base.json")
        Assertion.eq(code, int(ExitCode.OK), "exit code")
        Assertion("Baseline: 1 known finding(s) hidden, 1 fixed (run --baseline-write to prune them)" in out, f"summary: {out}")
        _written(root)
        Assertion.eq(len(json.loads(baseline.read_text(encoding="utf-8"))["findings"]), 1, "pruned file")
        _, out, _ = _check(root, "--baseline", "base.json")
        Assertion("Baseline: 1 known finding(s) hidden, 0 fixed\n" in out, f"after the prune: {out}")


def JT_baseline_partial_run() -> None:
    """
        A run limited to one path counts as fixed only the entries of the analysed files.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE, "other.c": NEW_SOURCE})
        _written(root)
        code, out, _ = _check(root, "--baseline", "base.json", "other.c")
        Assertion.eq(code, int(ExitCode.OK), "exit code")
        Assertion("Baseline: 1 known finding(s) hidden, 0 fixed\n" in out, f"entries of main.c counted as fixed: {out}")


def JT_baseline_config_key() -> None:
    """
        `[jccs] baseline` (relative to the project root) applies to every run, also from a subfolder; `--no-baseline`
        turns it off; `--baseline` wins over the key.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE, "src/keep.txt": ""})
        _written(root)
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nbaseline = base.json\n", encoding="utf-8")
        code, out, _ = run_main(["check", *QUIET, "--root", ".."], root / "src")
        Assertion.eq(code, int(ExitCode.OK), f"key not applied: {out}")
        Assertion("Baseline: 2 known finding(s) hidden" in out, f"summary: {out}")
        code, out, _ = _check(root, "--no-baseline")
        Assertion.eq(code, int(ExitCode.FINDINGS), "--no-baseline must show every finding")
        Assertion("Baseline:" not in out, f"baseline line with --no-baseline: {out}")
        (root / "empty.json").write_text(json.dumps({"schema_version": 1, "findings": []}), encoding="utf-8")
        code, out, _ = _check(root, "--baseline", "empty.json")
        Assertion.eq(code, int(ExitCode.FINDINGS), "the flag must win over the key")
        Assertion("Baseline: 0 known finding(s) hidden, 0 fixed" in out, f"summary: {out}")


def JT_baseline_refusals() -> None:
    """
        Conflicting flags exit 2; a missing, invalid or newer baseline file exits 3 with its path; a run cut by its
        time budget writes no baseline and exits 5.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        for flags in (("--baseline", "a.json", "--baseline-write", "b.json"), ("--baseline", "a.json", "--since-last"),
                      ("--baseline", "a.json", "--no-baseline"), ("--stdin", "--stdin-filename", "main.c", "--baseline-write", "b.json")):
            code, _, err = _check(root, *flags)
            Assertion.eq(code, int(ExitCode.USAGE), f"{flags}: {err}")
        code, _, err = _check(root, "--baseline", "missing.json")
        Assertion(code == ExitCode.CONFIG and "baseline file 'missing.json' does not exist" in err, f"missing: {code} {err}")
        (root / "bad.json").write_text("{", encoding="utf-8")
        code, _, err = _check(root, "--baseline", "bad.json")
        Assertion(code == ExitCode.CONFIG and "'bad.json' is not valid JSON" in err, f"invalid: {code} {err}")
        (root / "new.json").write_text(json.dumps({"schema_version": BASELINE_SCHEMA_VERSION + 1, "findings": []}), encoding="utf-8")
        code, _, err = _check(root, "--baseline", "new.json")
        Assertion(code == ExitCode.CONFIG and "schema_version" in err, f"newer schema: {code} {err}")
        (root / "entry.json").write_text(json.dumps({"schema_version": 1, "findings": [{"rule": "x"}]}), encoding="utf-8")
        code, _, err = _check(root, "--baseline", "entry.json")
        Assertion(code == ExitCode.CONFIG and "finding 1 needs" in err, f"bad entry: {code} {err}")
        code, _, err = _check(root, "--baseline-write", "cut.json", "--timeout", "0.000001")
        Assertion(code == ExitCode.TIMEOUT and "baseline not written" in err and not (root / "cut.json").exists(), f"timeout: {code} {err}")


def JT_baseline_reports() -> None:
    """
        The JSON report has `summary.baseline` and stays valid against its schema; SARIF lists the known findings with
        `baselineState: unchanged` and an external suppression, and the new ones with `baselineState: new`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        _written(root)
        (root / "other.c").write_text(NEW_SOURCE, encoding="utf-8")
        _, out, _ = _check(root, "--baseline", "base.json", "-f", "json")
        document: dict[str, Any] = json.loads(out)
        Assertion.eq(document["summary"]["baseline"], {"path": "base.json", "hidden": 2, "fixed": 0}, "summary.baseline")
        Assertion.eq(document["summary"]["diagnostics"]["total"], 1, "only the new finding is listed")
        Assertion.eq(schema_errors(json.loads(REPORT_SCHEMA.read_text(encoding="utf-8")), document), [], "schema")
        _, out, _ = _check(root, "--baseline", "base.json", "-f", "sarif")
        results: list[dict[str, Any]] = json.loads(out)["runs"][0]["results"]
        states: list[str] = sorted(result["baselineState"] for result in results)
        Assertion.eq(states, ["new", "unchanged", "unchanged"], "baseline states")
        known: list[dict[str, Any]] = [result for result in results if result["baselineState"] == "unchanged"]
        Assertion(all(result["suppressions"][0]["kind"] == "external" for result in known), "external suppressions")
        _, out, _ = _check(root, "-f", "sarif")
        Assertion(all("baselineState" not in result for result in json.loads(out)["runs"][0]["results"]), "baselineState without a baseline")


def JT_baseline_fix() -> None:
    """
        `--fix` with `--baseline` fixes the known findings too; the summary counts them as fixed.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        _written(root)
        code, out, err = _check(root, "--baseline", "base.json", "--fix", "--no-backup")
        Assertion.eq(code, int(ExitCode.OK), f"exit code: {err}")
        Assertion("return 0;\n" in (root / "main.c").read_text(encoding="utf-8"), "the known trailing space was not fixed")
        Assertion("Baseline: 1 known finding(s) hidden, 1 fixed" in out, f"summary: {out}")


def JT_baseline_once_per_entry() -> None:
    """
        An entry hides one finding: two entries of one fingerprint and one finding hide it once and count one fixed;
        fatal findings and review items are never held by a baseline.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": DIRTY_SOURCE})
        report: CheckReport = check_project(root, CheckOptions(use_cache=False))
        item = next(diagnostic for diagnostic in report.result.diagnostics if diagnostic.code == "C-G7")
        entry: tuple[str, str, str] = (item.fingerprint, item.rule_id, item.location.path)
        result: CheckReport = apply_baseline(report, (entry, entry), "b.json")
        Assertion(result.baseline is not None and len(result.baseline.hidden) == 1 and result.baseline.fixed == 1, f"{result.baseline}")
        Assertion.eq(len(result.result.diagnostics), len(report.result.diagnostics) - 1, "one finding hidden")
        Assertion(not hideable(report, replace(item, severity=SeverityLevel.FATAL)), "fatal finding hideable")
        Assertion(not hideable(report, replace(item, review=True)), "review item hideable")
        Assertion(hideable(report, item), "minor finding not hideable")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `check --baseline`, `--baseline-write`, `--no-baseline` and `[jccs] baseline` (plan 32, TEAM-01).
JTT_JCCS_APPLICATION_Baseline: JarTest = JarTest()
JTT_JCCS_APPLICATION_Baseline.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Baseline.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Baseline))
