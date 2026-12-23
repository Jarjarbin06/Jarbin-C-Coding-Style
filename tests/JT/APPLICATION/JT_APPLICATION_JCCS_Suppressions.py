import json
import tempfile
import xml.etree.ElementTree as ElementTree
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import REPORT_SCHEMA_FILE
from sources.outputs.json.renderer import JSON_SCHEMA_VERSION
from sources.utils.schema import schema_errors
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# C file whose `1+2` (C-L3) is suppressed by a trailing JCCS directive with a reason; the directive is no comment for
# C-F8 (plan 37, HARDEN-16), and C-L6 (no blank line after the declarations) still fails the run.
SUPPRESSED_SOURCE: str = (
    "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"
    "int main(void)\n{\n    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n    return value;\n}\n"
)

# Project file whose `[suppressions] policy` honours no directive.
FORBID_CONFIG: str = "[jccs]\nversion = 4\n\n[suppressions]\npolicy = forbid\n"

# Display code of the suppressed finding.
SUPPRESSED_CODE: str = "C-L3:binary_operator"

# Base command of every run (no history record).
CHECK: list[str] = ["check", "--no-log"]


def _codes(document: dict[str, Any]) -> list[str]:
    """
        Display codes of the diagnostics of a JSON report.

        Parameters
        ----------
        document : dict[str, Any]
            The JSON report.

        Returns
        ----------
        list[str]
            The codes, in report order.
    """
    return [item["code"] for item in document["diagnostics"]]


def _sarif_results(root: Path, *flags: str) -> list[dict[str, Any]]:
    """
        Results of a SARIF report of a project.

        Parameters
        ----------
        root : Path
            The project root.
        *flags : str
            Extra flags of the run.

        Returns
        ----------
        list[dict[str, Any]]
            The results of the single run.
    """
    return json.loads(run_main([*CHECK, "-f", "sarif", *flags], root)[1])["runs"][0]["results"]


def JT_suppressions_text() -> None:
    """
        The text report hides the suppressed finding, prints the `Suppressed:` summary line, and lists the finding in
        a `Suppressed findings` section with the form, scope and reason under `--show-suppressed`; the exit code still
        follows the other findings.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        code, out, _ = run_main(CHECK, root)
        Assertion.eq(code, 84, "C-L6 still fails the run")
        Assertion("[C-L3" not in out and "[C-F8" not in out and "[C-L6:after_declarations]" in out, f"suppressed finding shown: {out}")
        Assertion("Suppressed: 1 inline\n" in out and "Suppressed findings" not in out, f"summary line: {out}")
        code, out, _ = run_main([*CHECK, "--show-suppressed"], root)
        Assertion.eq(code, 84, "--show-suppressed changes the exit code")
        Assertion("Suppressed findings (1):\n" in out, f"section missing: {out}")
        Assertion(f"main.c:10:18: minor [{SUPPRESSED_CODE}] operator '+' must have one space on both sides  [jccs line, line 10: aligned]" in out,
                  f"suppressed line: {out}")


def JT_suppressions_no_suppressions() -> None:
    """
        `--no-suppressions` honours no directive (the finding counts, no `Suppressed:` line, `run.suppressions.honoured`
        false, empty SARIF arrays) and cannot be combined with `--show-suppressed` (exit 2).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        code, out, _ = run_main([*CHECK, "--no-suppressions"], root)
        Assertion(code == 84 and f"[{SUPPRESSED_CODE}]" in out and "Suppressed" not in out, f"directive honoured: {out}")
        document: dict[str, Any] = json.loads(run_main([*CHECK, "--no-suppressions", "-f", "json"], root)[1])
        Assertion.eq(document["run"]["suppressions"]["honoured"], False, "honoured under --no-suppressions")
        Assertion.eq(document["summary"]["suppressed"]["total"], 0, "suppressed total under --no-suppressions")
        Assertion(SUPPRESSED_CODE in _codes(document) and all(item["suppressed"] is None for item in document["diagnostics"]), "JSON diagnostics")
        results: list[dict[str, Any]] = _sarif_results(root, "--no-suppressions")
        Assertion(results and all(result["suppressions"] == [] for result in results), "SARIF arrays not empty")
        code, _, err = run_main([*CHECK, "--show-suppressed", "--no-suppressions"], root)
        Assertion(code == 2 and "cannot be used together" in err, f"conflict not refused: {code} {err}")


def JT_suppressions_json() -> None:
    """
        JSON report schema 3: `run.suppressions`, `summary.suppressed`, `suppressed` null on every shown diagnostic;
        with `--show-suppressed`, the suppressed diagnostic joins `diagnostics[]` (sorted) with its directive, and the
        counts stay those of the unsuppressed findings. Both reports validate against the shipped schema.

        Returns
        ----------
        None
            Nothing.
    """
    schema: dict[str, Any] = json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        document: dict[str, Any] = json.loads(run_main([*CHECK, "-f", "json"], root)[1])
        Assertion.eq(document["schema_version"], JSON_SCHEMA_VERSION, "schema version")
        Assertion.eq(document["run"]["suppressions"], {"policy": "allow", "native": "all", "honoured": True}, "run.suppressions")
        Assertion.eq(document["summary"]["suppressed"], {"total": 1, "by_form": {"jccs": 1}, "unused": 0, "invalid": 0, "ignored": 0}, "summary.suppressed")
        Assertion(SUPPRESSED_CODE not in _codes(document) and all(item["suppressed"] is None for item in document["diagnostics"]), "default diagnostics")
        Assertion(not schema_errors(schema, document), f"default report invalid: {schema_errors(schema, document)[:3]}")
        shown: dict[str, Any] = json.loads(run_main([*CHECK, "-f", "json", "--show-suppressed"], root)[1])
        Assertion.eq(_codes(shown), [SUPPRESSED_CODE, *_codes(document)], "suppressed diagnostic not listed in order")
        Assertion.eq(shown["diagnostics"][0]["suppressed"],
                     {"kind": "inline", "form": "jccs", "scope": "line", "line": 10, "column": 25, "reason": "aligned"}, "suppressed object")
        Assertion.eq((shown["summary"]["diagnostics"], shown["summary"]["counted"], shown["summary"]["by_rule"]),
                     (document["summary"]["diagnostics"], document["summary"]["counted"], document["summary"]["by_rule"]), "counts changed")
        Assertion(not schema_errors(schema, shown), f"--show-suppressed report invalid: {schema_errors(schema, shown)[:3]}")
        summary: dict[str, Any] = json.loads(run_main([*CHECK, "-f", "json", "--show-suppressed", "--summary-only"], root)[1])
        Assertion.eq((summary["diagnostics"], summary["summary"]["suppressed"]["total"]), ([], 1), "--summary-only")


def JT_suppressions_sarif() -> None:
    """
        SARIF: every result carries `suppressions`; the suppressed result is always present, with one `inSource`,
        `accepted` object holding the reason and the directive location, whatever `--show-suppressed` says.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        results: list[dict[str, Any]] = _sarif_results(root)
        Assertion(all("suppressions" in result for result in results), "a result without suppressions")
        suppressed: list[dict[str, Any]] = [result for result in results if result["suppressions"]]
        Assertion.eq(len(suppressed), 1, "suppressed result missing")
        Assertion.eq(suppressed[0]["suppressions"], [{
            "kind": "inSource", "status": "accepted", "justification": "aligned",
            "location": {"physicalLocation": {"artifactLocation": {"uri": "main.c", "uriBaseId": "%SRCROOT%"}, "region": {"startLine": 10, "startColumn": 25}}},
        }], "suppression object")
        Assertion.eq((suppressed[0]["properties"]["code"], suppressed[0]["properties"]["counted"]), (SUPPRESSED_CODE, False), "suppressed result counted")
        Assertion.eq(_sarif_results(root, "--show-suppressed"), results, "--show-suppressed changes SARIF")
        (root / "main.c").write_text(SUPPRESSED_SOURCE.replace(" -- aligned", ""), encoding="utf-8")
        bare: list[dict[str, Any]] = [result for result in _sarif_results(root) if result["suppressions"]]
        Assertion("justification" not in bare[0]["suppressions"][0], "justification without a reason")


def JT_suppressions_junit() -> None:
    """
        JUnit leaves the suppressed finding out by default; with `--show-suppressed` it is one skipped test case whose
        message names the form, scope and reason, counted in `skipped`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        suites: ElementTree.Element = ElementTree.fromstring(run_main([*CHECK, "-f", "junit"], root)[1].split("\n", 1)[1])
        Assertion(suites.find(".//skipped") is None and suites.get("skipped") is None, "skipped case by default")
        Assertion(all(not case.get("name", "").startswith("C-L3") for case in suites.iter("testcase")), "suppressed case by default")
        suites = ElementTree.fromstring(run_main([*CHECK, "-f", "junit", "--show-suppressed"], root)[1].split("\n", 1)[1])
        skipped: list[ElementTree.Element] = [case for case in suites.iter("testcase") if case.find("skipped") is not None]
        Assertion.eq([case.get("name") for case in skipped], [f"{SUPPRESSED_CODE} 10:18"], "skipped cases")
        Assertion.eq(skipped[0].find("skipped").get("message"), "suppressed (jccs line): aligned", "skipped message")
        Assertion.eq((suites.get("skipped"), suites.find("testsuite").get("skipped"), suites.get("failures")), ("1", "1", "1"), "totals")


def JT_suppressions_github_html() -> None:
    """
        GitHub annotations never name the suppressed finding and the summary gains the `Suppressed:` line; the HTML
        report has a collapsed `Suppressed` section (form, scope, line, reason) and the summary line, with or without
        `--show-suppressed`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE})
        for flags in ([], ["--show-suppressed"]):
            out: str = run_main([*CHECK, "-f", "github", *flags], root)[1]
            Assertion("C-L3" not in out and out.endswith("jccs: Suppressed: 1 inline\n"), f"github {flags}: {out}")
            page_path: Path = Path(reports) / "r.html"
            run_main([*CHECK, "-s", *flags, "--report", f"html:{page_path}"], root)
            page: str = page_path.read_text(encoding="utf-8")
            HTMLParser().feed(page)
            Assertion('<h2 id="suppressed-title">Suppressed</h2>' in page and '<details class="group" id="suppressed">' in page, f"html section {flags}")
            Assertion("<td>jccs</td><td>line</td><td class=\"num\">10</td><td>aligned</td>" in page, f"html row {flags}")
            Assertion('<p class="suppressed-line">Suppressed: 1 inline</p>' in page, f"html summary {flags}")
        (root / "main.c").write_text(SUPPRESSED_SOURCE.replace(" // jccs: ignore[C-L3] -- aligned", ""), encoding="utf-8")
        run_main([*CHECK, "-s", "--report", f"html:{page_path}"], root)
        Assertion('id="suppressed"' not in page_path.read_text(encoding="utf-8"), "html section without suppressions")
        Assertion("Suppressed" not in run_main([*CHECK, "-f", "github"], root)[1], "github line without suppressions")


def JT_suppressions_policy_forbid() -> None:
    """
        A project with `[suppressions] policy = forbid` honours no directive: the finding counts, the directive is
        reported as `jccs/ignored-suppression` (never counted), and the run fails on the findings.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"main.c": SUPPRESSED_SOURCE, ".JCCS/jccs.ini": FORBID_CONFIG})
        code, out, _ = run_main([*CHECK, "--min-severity", "info"], root)
        Assertion(code == 84 and f"[{SUPPRESSED_CODE}]" in out and "jccs/ignored-suppression" in out, f"forbid not applied: {out}")
        document: dict[str, Any] = json.loads(run_main([*CHECK, "-f", "json"], root)[1])
        Assertion.eq(document["run"]["suppressions"]["policy"], "forbid", "run policy")
        Assertion.eq((document["summary"]["suppressed"]["total"], document["summary"]["suppressed"]["ignored"]), (0, 1), "forbid counts")
        ignored: list[dict[str, Any]] = [item for item in document["diagnostics"] if item["rule"] == "jccs/ignored-suppression"]
        Assertion(len(ignored) == 1 and ignored[0]["line"] == 10, f"ignored diagnostic: {ignored}")
        Assertion.eq(document["summary"]["counted"], 2, "counted findings (C-L3 and C-L6; the directive is no C-F8 comment)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of inline suppression on the command line and in every report format (plan 25).
JTT_JCCS_APPLICATION_Suppressions: JarTest = JarTest()
JTT_JCCS_APPLICATION_Suppressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Suppressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Suppressions))
