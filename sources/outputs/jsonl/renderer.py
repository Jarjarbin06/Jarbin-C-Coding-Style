import json
from typing import Any

from sources.constants import JSONL_SCHEMA_VERSION
from sources.outputs.json.renderer import diagnostic_object, json_document, shown_diagnostics
from sources.outputs.report import ReportView


def render_jsonl(view: ReportView, *, include_timing: bool, summary_only: bool) -> str:
    """
        Render the JSON Lines report (plan 08, OUT-06; plan 36, POLISH-16): one JSON object per line, for tools that
        read a stream (`jq -c`, log shippers). The first line is the run (`kind: run`, with `schema_version`, `tool`
        and the `run` object of the JSON report), then one line per diagnostic of the JSON report (`kind: diagnostic`,
        the same keys), then the summary (`kind: summary`, the `summary` object of the JSON report).

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether `run.timing` is written (omitted under `--ci`).
        summary_only : bool
            Whether the diagnostic lines are left out.

        Returns
        ----------
        str
            The lines, each ending with a newline.
    """
    document: dict[str, Any] = json_document(view, include_timing=include_timing, summary_only=True)
    lines: list[dict[str, Any]] = [{"kind": "run", "schema_version": JSONL_SCHEMA_VERSION, "tool": document["tool"], "run": document["run"]}]
    if not summary_only:
        lines.extend({"kind": "diagnostic", **diagnostic_object(view, item)} for item in shown_diagnostics(view))
    lines.append({"kind": "summary", **document["summary"]})
    return "".join(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n" for line in lines)
