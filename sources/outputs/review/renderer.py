import json
from typing import Any

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION, REVIEW_COMMENT_LIMIT, REVIEW_MARKER, REVIEW_SCHEMA_VERSION
from sources.outputs.report import ReportView


def review_document(view: ReportView) -> dict[str, Any]:
    """
        Document of the `review:` report (plan 36, POLISH-06): the fix suggestions of the run inside its changed
        lines, for a pull request review (`sources/integrations/review/post.py` posts them).

        Parameters
        ----------
        view : ReportView
            The report (its `review` suggestions, computed by the check handler).

        Returns
        ----------
        dict[str, Any]
            `schema_version`, `generated_by`, `marker`, `comment_limit`, `ref` and `suggestions`.
    """
    report: Any = view.report
    suggestions: tuple[Any, ...] = report.review or ()
    return {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "generated_by": f"{PROGRAM_NAME} {PROGRAM_VERSION}",
        "marker": REVIEW_MARKER,
        "comment_limit": REVIEW_COMMENT_LIMIT,
        "ref": report.changed_lines.ref if report.changed_lines is not None else None,
        "suggestions": [
            {
                "path": item.path, "start_line": item.start_line, "end_line": item.end_line, "rule": item.rule, "code": item.code,
                "severity": item.severity, "message": item.message, "fix": item.fix, "description": item.description,
                "replacement": item.replacement, "fingerprint": item.fingerprint,
            }
            for item in suggestions
        ],
    }


def render_review(view: ReportView, summary_only: bool = False) -> str:
    """
        The `review:` report as indented JSON (an empty list of suggestions with `--summary-only`).

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether the suggestions are left out.

        Returns
        ----------
        str
            The JSON text, with a final line break.
    """
    document: dict[str, Any] = review_document(view)
    if summary_only:
        document["suggestions"] = []
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
