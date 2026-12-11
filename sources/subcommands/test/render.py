import json
import xml.etree.ElementTree as ElementTree
from itertools import groupby
from typing import Any

from sources.constants import (
    INVALID_XML_CHARACTERS,
    PROGRAM_NAME,
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_LABELS,
    STATUS_PASSED,
    STATUS_SKIPPED,
)
from sources.subcommands.test.runner import TestCase, TestResult


# Version of the `test --format json` output.
TEST_REPORT_VERSION: int = 2

# Style method of each status in the text report.
STATUS_STYLES: dict[str, str] = {STATUS_PASSED: "success", STATUS_FAILED: "failure", STATUS_ERROR: "error", STATUS_SKIPPED: "notice"}

# Longest captured output kept per failing test in the text report, in characters.
TEXT_OUTPUT_LIMIT: int = 2000


def _xml(text: str) -> str:
    """
        Make text safe for XML 1.0.

        Parameters
        ----------
        text : str
            Raw text.

        Returns
        ----------
        str
            The text with forbidden characters replaced.
    """
    return INVALID_XML_CHARACTERS.sub("�", text)


def counts(results: list[TestResult]) -> dict[str, int]:
    """
        Number of tests per status.

        Parameters
        ----------
        results : list[TestResult]
            The results.

        Returns
        ----------
        dict[str, int]
            total, passed, failed, errors, skipped.
    """
    return {
        "total": len(results),
        "passed": sum(1 for result in results if result.status == STATUS_PASSED),
        "failed": sum(1 for result in results if result.status == STATUS_FAILED),
        "errors": sum(1 for result in results if result.status == STATUS_ERROR),
        "skipped": sum(1 for result in results if result.status == STATUS_SKIPPED),
    }


def summary_line(results: list[TestResult], seed: int | None) -> str:
    """
        One-line summary of a run.

        Parameters
        ----------
        results : list[TestResult]
            The results.
        seed : int | None
            Ordering seed.

        Returns
        ----------
        str
            e.g. "Tests: 380 passed, 0 failed, 0 errors (380 total) in 12.345 s".
    """
    total: dict[str, int] = counts(results)
    seconds: float = sum(result.duration for result in results)
    seeded: str = f", seed {seed}" if seed is not None else ""
    skipped: str = f", {total['skipped']} skipped" if total["skipped"] else ""
    return f"Tests: {total['passed']} passed, {total['failed']} failed, {total['errors']} errors{skipped} ({total['total']} total) in {seconds:.3f} s{seeded}"


def result_line(result: TestResult, index: int, total: int, paint: Any) -> str:
    """
        Line of one test, printed as soon as it has run: its position among the selected tests, its status, its
        ID and its duration, e.g. `[ 12/499] PASS  jartest/CLI/Parser/parse_flags  (1.2 ms)`.

        Parameters
        ----------
        result : TestResult
            The result.
        index : int
            1-based position in execution order.
        total : int
            Number of tests that run.
        paint : Any
            Callable (style name, text) -> text.

        Returns
        ----------
        str
            The line, without newline.
    """
    position: str = f"[{str(index).rjust(len(str(total)))}/{total}]"
    label: str = paint(STATUS_STYLES[result.status], STATUS_LABELS[result.status].ljust(5))
    return f"{paint('dim', position)} {label} {result.case.id}  ({result.duration * 1000:.1f} ms)"


def render_text(results: list[TestResult], seed: int | None, paint: Any, *, with_lines: bool = True) -> str:
    """
        Text report: one line per test (unless they were already printed one by one), then the details of every
        test that did not pass, then the summary.

        Parameters
        ----------
        results : list[TestResult]
            The results, in execution order.
        seed : int | None
            Ordering seed.
        paint : Any
            Callable (style name, text) -> text.
        with_lines : bool
            Whether the per-test lines are included (False when they were streamed while the tests ran).

        Returns
        ----------
        str
            The report.
    """
    lines: list[str] = [result_line(result, index, len(results), paint) for index, result in enumerate(results, start=1)] if with_lines else []
    problems: list[TestResult] = [result for result in results if result.status not in (STATUS_PASSED, STATUS_SKIPPED)]
    skipped: list[TestResult] = [result for result in results if result.status == STATUS_SKIPPED]
    if problems:
        lines.append("")
        for result in problems:
            lines.append(paint(STATUS_STYLES[result.status], f"{STATUS_LABELS[result.status]} {result.case.id}"))
            lines.extend(f"    {line}" for line in result.message.splitlines() or [""])
            output: str = result.output.strip()
            if output:
                if len(output) > TEXT_OUTPUT_LIMIT:
                    output = "..." + output[-TEXT_OUTPUT_LIMIT:]
                lines.append("    output:")
                lines.extend(f"      {line}" for line in output.splitlines())
    if skipped:
        lines.append("")
        for result in skipped:
            lines.append(paint(STATUS_STYLES[STATUS_SKIPPED], f"{STATUS_LABELS[STATUS_SKIPPED]} {result.case.id}"))
            lines.extend(f"    {line}" for line in result.message.splitlines() or [""])
    lines.append("")
    lines.append(paint("success" if not problems else "failure", summary_line(results, seed)))
    return "\n".join(lines) + "\n"


def render_json(results: list[TestResult], seed: int | None) -> str:
    """
        JSON report.

        Parameters
        ----------
        results : list[TestResult]
            The results, in execution order.
        seed : int | None
            Ordering seed.

        Returns
        ----------
        str
            The document, with a final newline.
    """
    document: dict[str, Any] = {
        "schema_version": TEST_REPORT_VERSION,
        "seed": seed,
        "summary": {**counts(results), "duration_ms": round(sum(result.duration for result in results) * 1000, 3)},
        "tests": [
            {
                "id": result.case.id,
                "suite": result.case.suite,
                "status": result.status,
                "duration_ms": round(result.duration * 1000, 3),
                "message": result.message,
                "output": result.output,
            }
            for result in results
        ],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def render_junit(results: list[TestResult]) -> str:
    """
        JUnit XML report: one test suite per group (ID without its last part), one test case per test.

        Parameters
        ----------
        results : list[TestResult]
            The results.

        Returns
        ----------
        str
            The XML document, with a final newline.
    """
    root: ElementTree.Element = ElementTree.Element("testsuites", {"name": PROGRAM_NAME})
    ordered: list[TestResult] = sorted(results, key=lambda result: result.case.id)
    for group, items in groupby(ordered, key=lambda result: result.case.group):
        members: list[TestResult] = list(items)
        total: dict[str, int] = counts(members)
        suite: ElementTree.Element = ElementTree.SubElement(root, "testsuite", {
            "name": _xml(group), "tests": str(total["total"]), "failures": str(total["failed"]), "errors": str(total["errors"]),
            "skipped": str(total["skipped"]), "time": f"{sum(member.duration for member in members):.6f}",
        })
        for result in members:
            case: ElementTree.Element = ElementTree.SubElement(suite, "testcase", {
                "name": _xml(result.case.name), "classname": _xml(group), "time": f"{result.duration:.6f}",
            })
            if result.status == STATUS_SKIPPED:
                ElementTree.SubElement(case, "skipped", {"message": _xml(result.message)})
            elif result.status != STATUS_PASSED:
                tag: str = "failure" if result.status == STATUS_FAILED else "error"
                ElementTree.SubElement(case, tag, {"message": _xml(result.message.splitlines()[0] if result.message else tag)}).text = _xml(result.message)
            if result.output:
                ElementTree.SubElement(case, "system-out").text = _xml(result.output)
    total = counts(results)
    root.set("tests", str(total["total"]))
    root.set("failures", str(total["failed"]))
    root.set("errors", str(total["errors"]))
    root.set("skipped", str(total["skipped"]))
    ElementTree.indent(root, space="  ")
    return ElementTree.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def render_list(cases: list[TestCase], as_json: bool, unavailable: dict[str, str]) -> str:
    """
        `--list`: the IDs of the selected tests.

        Parameters
        ----------
        cases : list[TestCase]
            Selected tests, in declaration order.
        as_json : bool
            JSON output.
        unavailable : dict[str, str]
            Unavailable suites, with the reason.

        Returns
        ----------
        str
            One ID per line, or a JSON document.
    """
    if as_json:
        return json.dumps({"schema_version": TEST_REPORT_VERSION, "tests": [case.id for case in cases], "unavailable": unavailable}, indent=2) + "\n"
    return "".join(f"{case.id}\n" for case in cases)
