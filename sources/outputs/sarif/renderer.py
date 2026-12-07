import json
from typing import Any
from urllib.parse import quote

from sources.constants import (
    ENCODING_CODE,
    FILE_SKIPPED_CODE,
    INTERNAL_ERROR_CODE,
    PROGRAM_NAME,
    PROGRAM_URL,
    PROGRAM_VERSION,
    SYNTAX_ERROR_CODE,
)
from sources.diagnostics.model import Diagnostic
from sources.enums import ExitCode, SeverityLevel
from sources.outputs.json.renderer import json_data
from sources.outputs.report import ReportView
from sources.rules.definition import RuleDefinition


# SARIF version produced (plan 08, OUT-05).
SARIF_VERSION: str = "2.1.0"

# Schema of the SARIF 2.1.0 format.
SARIF_SCHEMA: str = "https://json.schemastore.org/sarif-2.1.0.json"

# Base URI identifier of the project root.
SOURCE_ROOT: str = "%SRCROOT%"

# Key of the JCCS fingerprint in `partialFingerprints`.
FINGERPRINT_KEY: str = "jccs/v1"

# SARIF level of each severity (plan 06, section 3).
LEVEL_BY_SEVERITY: dict[SeverityLevel, str] = {
    SeverityLevel.INFO: "note",
    SeverityLevel.MINOR: "warning",
    SeverityLevel.MAJOR: "error",
    SeverityLevel.FATAL: "error",
}

# Description of the internal `jccs/*` codes (plan 06, section 4), for `tool.driver.rules`.
INTERNAL_RULES: dict[str, str] = {
    INTERNAL_ERROR_CODE: "A rule or analysis step crashed",
    SYNTAX_ERROR_CODE: "File only partially parsed",
    ENCODING_CODE: "File is not valid UTF-8",
    FILE_SKIPPED_CODE: "File not analysed",
}


def _rule_descriptor(rule: RuleDefinition) -> dict[str, Any]:
    """
        SARIF reporting descriptor of a rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        dict[str, Any]
            The descriptor.
    """
    descriptor: dict[str, Any] = {
        "id": rule.id,
        "name": rule.code,
        "shortDescription": {"text": rule.title},
        "fullDescription": {"text": rule.summary or rule.title},
    }
    if rule.rationale:
        descriptor["help"] = {"text": rule.rationale}
    if rule.docs_url:
        descriptor["helpUri"] = rule.docs_url
    descriptor["defaultConfiguration"] = {"level": LEVEL_BY_SEVERITY[rule.severity]}
    descriptor["properties"] = {"tags": list(rule.tags), "category": rule.category, "detection": rule.detection.value}
    return descriptor


def _internal_descriptor(code: str) -> dict[str, Any]:
    """
        SARIF reporting descriptor of an internal `jccs/*` code.

        Parameters
        ----------
        code : str
            The code.

        Returns
        ----------
        dict[str, Any]
            The descriptor.
    """
    text: str = INTERNAL_RULES.get(code, code)
    return {"id": code, "name": code, "shortDescription": {"text": text}, "fullDescription": {"text": text}}


def _result(view: ReportView, item: Diagnostic, index: int) -> dict[str, Any]:
    """
        SARIF result of one diagnostic. Review items get `kind: review` (SARIF then requires `level: none`).

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        index : int
            Index of its rule in `tool.driver.rules`.

        Returns
        ----------
        dict[str, Any]
            The result.
    """
    location = item.location
    region: dict[str, int] = {"startLine": location.line, "startColumn": location.column}
    if location.end_line is not None:
        region["endLine"] = location.end_line
    if location.end_column is not None:
        region["endColumn"] = location.end_column
    result: dict[str, Any] = {
        "ruleId": item.rule_id,
        "ruleIndex": index,
        "kind": "review" if item.review else "fail",
        "level": "none" if item.review else LEVEL_BY_SEVERITY[item.severity],
        "message": {"text": f"{view.code(item)}: {view.message(item)}"},
        "locations": [{
            "physicalLocation": {
                "artifactLocation": {"uri": quote(location.path), "uriBaseId": SOURCE_ROOT},
                "region": region,
            },
        }],
        "partialFingerprints": {FINGERPRINT_KEY: item.fingerprint},
        "properties": {
            "severity": item.severity.value,
            "code": view.code(item),
            "detection": item.detection.value,
            "counted": view.counted(item),
            "data": json_data(item.data),
        },
    }
    return result


def render_sarif(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the SARIF 2.1.0 report (plan 08, section 5). Deterministic: no timestamp, rules sorted by ID.

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether `results` is left empty (totals stay in `run.properties`).

        Returns
        ----------
        str
            The SARIF document, with a final newline.
    """
    report = view.report
    diagnostics: tuple[Diagnostic, ...] = report.result.diagnostics
    rule_ids: set[str] = {bound.rule.id for bound in report.plan.rules} | {item.rule_id for item in diagnostics}
    ordered: list[str] = sorted(rule_ids)
    index: dict[str, int] = {rule_id: position for position, rule_id in enumerate(ordered)}
    descriptors: list[dict[str, Any]] = []
    for rule_id in ordered:
        rule: RuleDefinition | None = report.catalog.rules.get(rule_id)
        descriptors.append(_rule_descriptor(rule) if rule is not None else _internal_descriptor(rule_id))
    root_uri: str = report.root.as_uri().rstrip("/") + "/"
    run: dict[str, Any] = {
        "tool": {"driver": {"name": PROGRAM_NAME, "version": PROGRAM_VERSION, "informationUri": PROGRAM_URL, "rules": descriptors}},
        "originalUriBaseIds": {SOURCE_ROOT: {"uri": root_uri}},
        "invocations": [{
            "executionSuccessful": report.exit_code is not ExitCode.INTERNAL,
            "exitCode": int(report.exit_code),
            "exitCodeDescription": report.outcome.reason,
        }],
        "columnKind": "unicodeCodePoints",
        "results": [] if summary_only else [_result(view, item, index[item.rule_id]) for item in diagnostics],
        "properties": {
            "findings": len(view.findings),
            "review": len(view.review_items),
            "counted": report.outcome.counted,
            "fixed": len(report.fixes),
            "severities": view.severity_totals(view.findings),
        },
    }
    document: dict[str, Any] = {"$schema": SARIF_SCHEMA, "version": SARIF_VERSION, "runs": [run]}
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
