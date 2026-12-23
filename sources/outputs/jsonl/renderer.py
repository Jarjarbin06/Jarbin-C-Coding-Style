import json
from collections.abc import Callable
from typing import Any

from sources.constants import JSONL_SCHEMA_VERSION
from sources.outputs.json.renderer import diagnostic_object, json_document, shown_diagnostics
from sources.outputs.report import ReportView
from sources.outputs.stream import collect


def render_jsonl(view: ReportView, *, include_timing: bool, summary_only: bool) -> str:
    """
        Render the JSON Lines report as one string (`write_jsonl`).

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
    return collect(lambda write: write_jsonl(view, write, include_timing=include_timing, summary_only=summary_only))


def write_jsonl(view: ReportView, write: Callable[[str], None], *, include_timing: bool, summary_only: bool) -> None:
    """
        Write the JSON Lines report (plan 08, OUT-06; plan 36, POLISH-16), one line at a time (plan 38, MEM-04): one
        JSON object per line, for tools that read a stream (`jq -c`, log shippers). The first line is the run (`kind:
        run`, with `schema_version`, `tool` and the `run` object of the JSON report), then one line per diagnostic of
        the JSON report (`kind: diagnostic`, the same keys), then the summary (`kind: summary`, the `summary` object of
        the JSON report).

        Parameters
        ----------
        view : ReportView
            The report.
        write : Callable[[str], None]
            Called with each line.
        include_timing : bool
            Whether `run.timing` is written (omitted under `--ci`).
        summary_only : bool
            Whether the diagnostic lines are left out.

        Returns
        ----------
        None
            Nothing.
    """
    document: dict[str, Any] = json_document(view, include_timing=include_timing, summary_only=True)
    write(_line({"kind": "run", "schema_version": JSONL_SCHEMA_VERSION, "tool": document["tool"], "run": document["run"]}))
    if not summary_only:
        for item in shown_diagnostics(view):
            write(_line({"kind": "diagnostic", **diagnostic_object(view, item)}))
    write(_line({"kind": "summary", **document["summary"]}))


def _line(data: dict[str, Any]) -> str:
    """
        One line of the JSON Lines report.

        Parameters
        ----------
        data : dict[str, Any]
            The object.

        Returns
        ----------
        str
            Its compact JSON text with a final newline.
    """
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
