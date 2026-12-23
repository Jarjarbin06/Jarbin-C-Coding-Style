import json
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import limits_payload
from sources.enums import ExitCode
from sources.outputs.report import ReportView
from sources.outputs.stream import STREAM_MARKER, collect, stream_document


# Version of the JSON report contract (plan 08, OUT-08); 2 since JCCS 3.0.0: qualified rule IDs, `run.rulesets`
# (plan 22, section 7.1); 3 since JCCS 3.5.0: `run.suppressions`, `summary.suppressed`, `diagnostics[].suppressed`
# (plan 25, section 8); 4 since JCCS 3.8.0: `summary.baseline` and `summary.changed_lines` (plan 32).
JSON_SCHEMA_VERSION: int = 4

# `run.status` value of each exit code (plan 08, section 4).
STATUS_BY_EXIT_CODE: dict[ExitCode, str] = {
    ExitCode.OK: "ok",
    ExitCode.FINDINGS: "findings",
    ExitCode.TIMEOUT: "timeout",
    ExitCode.INTERRUPTED: "interrupted",
}


def diagnostic_object(view: ReportView, item: Diagnostic) -> dict[str, Any]:
    """
        JSON object of one diagnostic (also a line of the `jsonl` report).

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        dict[str, Any]
            The object (fixed key order; `language` only when the report shows languages, `explanation` only with
            `--explain`; `suppressed` is null unless an inline directive suppresses the diagnostic, plan 25, section 8).
    """
    location = item.location
    document: dict[str, Any] = {
        "rule": item.rule_id,
        "check": item.check_id,
        "code": view.code(item),
        "severity": item.severity.value,
        "detection": item.detection.value,
        "review": item.review,
        "message": view.message(item),
        "path": location.path,
        "line": location.line,
        "column": location.column,
        "end_line": location.end_line,
        "end_column": location.end_column,
        "fingerprint": item.fingerprint,
        "data": json_data(item.data),
        "suppressed": item.suppressed.to_dict() if item.suppressed is not None else None,
        "fix": None if item.fix.value == "none" else {"applicability": item.fix.value, "kind": item.fix_kind},
    }
    if view.languages_shown():
        document = _with_key_after(document, "path", "language", view.language_of(item))
    short = view.explanations.get(item.rule_id)
    if short is not None:
        document["explanation"] = {"rationale": short.rationale, "advice": short.advice, "doc": short.doc}
    return document


def _with_key_after(document: dict[str, Any], after: str, key: str, value: Any) -> dict[str, Any]:
    """
        Copy of an object with one more key placed right after another one (fixed key order of the contract).

        Parameters
        ----------
        document : dict[str, Any]
            The object.
        after : str
            Key after which the new key goes.
        key : str
            New key.
        value : Any
            Its value.

        Returns
        ----------
        dict[str, Any]
            The new object.
    """
    result: dict[str, Any] = {}
    for name, item in document.items():
        result[name] = item
        if name == after:
            result[key] = value
    return result


def shown_diagnostics(view: ReportView) -> tuple[Diagnostic, ...]:
    """
        Diagnostics a machine-readable report lists: the unsuppressed ones, plus the suppressed ones under
        `--show-suppressed`, sorted together (plan 25, section 8).

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        tuple[Diagnostic, ...]
            The diagnostics, sorted by `Diagnostic.sort_key`.
    """
    diagnostics: tuple[Diagnostic, ...] = view.report.result.diagnostics
    if not view.show_suppressed or not view.suppressed:
        return diagnostics
    return tuple(sorted((*diagnostics, *view.suppressed), key=lambda item: item.sort_key()))


def render_json(view: ReportView, *, include_timing: bool, summary_only: bool) -> str:
    """
        Render the JSON report, contract v3 (plan 08, section 4; plan 22, section 7.1; plan 25, section 8).

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether `run.timing` is written (omitted under `--ci` for byte-identical reports).
        summary_only : bool
            Whether the `diagnostics` array is left empty.

        Returns
        ----------
        str
            The JSON document, with a final newline.
    """
    return collect(lambda write: write_json(view, write, include_timing=include_timing, summary_only=summary_only))


def write_json(view: ReportView, write: Callable[[str], None], *, include_timing: bool, summary_only: bool) -> None:
    """
        Write the JSON report piece by piece, one diagnostic at a time (plan 38, MEM-04): the same bytes as
        `render_json`, without the whole document in memory.

        Parameters
        ----------
        view : ReportView
            The report.
        write : Callable[[str], None]
            Called with each piece of the text.
        include_timing : bool
            Whether `run.timing` is written.
        summary_only : bool
            Whether the `diagnostics` array is left empty.

        Returns
        ----------
        None
            Nothing.
    """
    document: dict[str, Any] = json_document(view, include_timing=include_timing, summary_only=summary_only, streamed=True)
    items: Iterable[dict[str, Any]] = () if summary_only else (diagnostic_object(view, item) for item in shown_diagnostics(view))
    stream_document(document, items, write)
    write("\n")


def json_data(data: Any) -> dict[str, Any]:
    """
        JSON-safe copy of a diagnostic payload: scalars kept, anything else turned into text.

        Parameters
        ----------
        data : Any
            The `data` mapping of a diagnostic.

        Returns
        ----------
        dict[str, Any]
            The payload.
    """
    return {str(key): value if isinstance(value, (int, float, str, bool, type(None))) else str(value) for key, value in data.items()}


def json_document(view: ReportView, *, include_timing: bool, summary_only: bool, streamed: bool = False) -> dict[str, Any]:
    """
        JSON report as a Python object (also embedded in the HTML report).

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether `run.timing` is written.
        summary_only : bool
            Whether the `diagnostics` array is left empty.
        streamed : bool
            Whether `diagnostics` holds `STREAM_MARKER`, the array being written by `write_json` (plan 38, MEM-04).

        Returns
        ----------
        dict[str, Any]
            The document (fixed key order). `tool.addons` (with an addon), `run.addons` ("disabled" when the
            project enables addons and they are disabled), `run.languages` and `diagnostics[].language` (with an
            addon, disabled addons or a skipped language) are additive optional keys: a vanilla report has none of
            them (plan 18, sections 6.1 and 10.6; ADD-13). `run.rulesets` lists the checked languages only.
            `run.suppressions` and `summary.suppressed` are always written; the suppressed diagnostics join
            `diagnostics` only with `--show-suppressed`, and never enter the other counts (plan 25, section 8).
    """
    report = view.report
    files = report.project.files
    analysed: tuple[str, ...] = report.result.files_analyzed
    run: dict[str, Any] = {
        "root": str(report.root),
        "config": report.config.source,
        "status": STATUS_BY_EXIT_CODE.get(report.exit_code, "error"),
        "exit_code": int(report.exit_code),
        "exit_reason": report.outcome.reason,
        "fail_on": report.fail_on.value,
        "max_errors": report.max_errors,
        "min_severity": report.min_severity.value,
        "limits": limits_payload(report.outcome.limits),
        "rulesets": view.rulesets(),
    }
    if view.addons_disabled:
        run["addons"] = "disabled"
    if view.languages_shown():
        run["languages"] = view.languages_payload()
    run["suppressions"] = view.suppression_run()
    run["cache"] = {"enabled": report.cache.enabled, "directory": str(report.cache.directory) if report.cache.directory is not None else None}
    if include_timing:
        run["timing"] = {"total_ms": round(sum(report.timing.values()), 3), "phases_ms": dict(report.timing)}
    by_rule: Counter[str] = Counter(item.rule_id for item in view.findings)
    tool: dict[str, Any] = {"name": PROGRAM_NAME, "version": PROGRAM_VERSION}
    if view.has_addons:
        tool["addons"] = [{"name": entry.name, "version": entry.version, "api": entry.api} for entry in view.addon_entries()]
    document: dict[str, Any] = {
        "schema_version": JSON_SCHEMA_VERSION,
        "tool": tool,
        "run": run,
        "summary": {
            "files": {
                "scanned": len(analysed),
                "skipped": sum(1 for path in analysed if files[path].skipped is not None),
                "failed": 0,
                "cache_hits": report.cache.hits,
            },
            "diagnostics": {"total": len(view.findings), **view.severity_totals(view.findings)},
            "review": len(view.review_items),
            "hidden": report.hidden,
            "counted": report.outcome.counted,
            "fixed": len(report.fixes),
            "fixed_unsafe": sum(1 for record in report.fixes if record.applicability == "unsafe"),
            "by_rule": dict(sorted(by_rule.items())),
            "suppressed": view.suppression_counts(),
        },
        "diagnostics": STREAM_MARKER if streamed else [] if summary_only else [diagnostic_object(view, item) for item in shown_diagnostics(view)],
        "fixes": [] if summary_only else [
            {"path": record.path, "rule": record.rule_id, "check": record.check_id, "code": record.code, "kind": record.kind, "line": record.line,
             "applicability": record.applicability}
            for record in report.fixes
        ],
        "errors": [],
    }
    if report.since_last is not None:
        document["summary"]["since_last"] = {
            "reference_run": dict(report.since_last.reference) if report.since_last.reference is not None else None,
            "new": report.since_last.new, "fixed": report.since_last.fixed,
        }
    if report.baseline is not None:
        document["summary"]["baseline"] = {"path": report.baseline.path, "hidden": len(report.baseline.hidden), "fixed": report.baseline.fixed}
    if report.changed_lines is not None:
        changes = report.changed_lines
        document["summary"]["changed_lines"] = {"ref": changes.ref, "files": changes.files, "lines": changes.lines, "hidden": changes.hidden}
    return document
