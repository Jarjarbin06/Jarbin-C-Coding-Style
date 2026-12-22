import json
from typing import Any

from sources.diagnostics.model import Diagnostic
from sources.enums import SeverityLevel
from sources.outputs.report import ReportView


# Code Climate severity of each JCCS severity (plan 32, TEAM-03).
SEVERITY_BY_LEVEL: dict[SeverityLevel, str] = {
    SeverityLevel.INFO: "info",
    SeverityLevel.MINOR: "minor",
    SeverityLevel.MAJOR: "major",
    SeverityLevel.FATAL: "blocker",
}

# Category of every issue: JCCS checks a coding style.
CATEGORY: str = "Style"


def issue(view: ReportView, item: Diagnostic) -> dict[str, Any]:
    """
        Code Climate issue of one finding, with the keys GitLab Code Quality reads.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The finding.

        Returns
        ----------
        dict[str, Any]
            The issue.
    """
    location: dict[str, Any] = {"path": item.location.path, "lines": {"begin": max(item.location.line, 1)}}
    if item.location.end_line is not None and item.location.end_line > item.location.line:
        location["lines"]["end"] = item.location.end_line
    return {
        "type": "issue",
        "check_name": item.rule_id,
        "description": f"{view.code(item)}: {view.message(item)}",
        "categories": [CATEGORY],
        "severity": SEVERITY_BY_LEVEL[item.severity],
        "fingerprint": item.fingerprint,
        "location": location,
    }


def render_codeclimate(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the Code Climate report of GitLab Code Quality (plan 32, TEAM-03): a JSON array with one issue per shown
        finding (the review items only when `--min-severity info` shows them), sorted like the other reports.

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether the array is left empty.

        Returns
        ----------
        str
            The JSON array, with a final newline.
    """
    items: list[Diagnostic] = [] if summary_only else sorted((*view.findings, *view.review_items), key=lambda item: item.sort_key())
    return json.dumps([issue(view, item) for item in items], indent=2, ensure_ascii=False) + "\n"
