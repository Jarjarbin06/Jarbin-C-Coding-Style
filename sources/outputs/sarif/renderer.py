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
    PROJECT_PACKAGE,
    SYNTAX_ERROR_CODE,
)
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import limits_payload
from sources.enums import ExitCode, SeverityLevel
from sources.explain.model import ShortExplanation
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


def _help_markdown(code: str, short: ShortExplanation) -> str:
    """
        `help.markdown` of a reporting descriptor under `--explain` (plan 15, section 9.2): the rationale, the manual
        fix advice, the `jccs explain` command and the documentation link.

        Parameters
        ----------
        code : str
            Rule code or internal code.
        short : ShortExplanation
            Its short explanation.

        Returns
        ----------
        str
            The Markdown text.
    """
    parts: list[str] = [short.rationale]
    if short.advice:
        parts.append(f"**How to fix:** {short.advice}")
    see: str = f"See `jccs explain {code}`"
    parts.append(f"{see} or [the reference]({short.doc})." if short.doc else f"{see}.")
    return "\n\n".join(parts)


def _rule_descriptor(rule: RuleDefinition, short: ShortExplanation | None = None) -> dict[str, Any]:
    """
        SARIF reporting descriptor of a rule, `id` being its qualified ID and `properties.ruleset` its qualified set
        (`project` for a custom rule, plan 22, section 7.1); under `--explain`, `help` gains a Markdown text and
        `helpUri` falls back to the reference page of the rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        short : ShortExplanation | None
            Its short explanation (`--explain`), or None.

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
    if short is not None:
        descriptor["help"] = {"text": short.rationale, "markdown": _help_markdown(rule.code, short)}
    if rule.docs_url:
        descriptor["helpUri"] = rule.docs_url
    elif short is not None and short.doc:
        descriptor["helpUri"] = short.doc
    descriptor["defaultConfiguration"] = {"level": LEVEL_BY_SEVERITY[rule.severity]}
    descriptor["properties"] = {
        "tags": list(rule.tags), "category": rule.category, "detection": rule.detection.value,
        "ruleset": rule.qualified_set or PROJECT_PACKAGE,
    }
    return descriptor


def _internal_descriptor(code: str, short: ShortExplanation | None = None) -> dict[str, Any]:
    """
        SARIF reporting descriptor of an internal `jccs/*` code; under `--explain`, with its help and link.

        Parameters
        ----------
        code : str
            The code.
        short : ShortExplanation | None
            Its short explanation (`--explain`), or None.

        Returns
        ----------
        dict[str, Any]
            The descriptor.
    """
    text: str = INTERNAL_RULES.get(code, code)
    descriptor: dict[str, Any] = {"id": code, "name": code, "shortDescription": {"text": text}, "fullDescription": {"text": text}}
    if short is not None:
        descriptor["help"] = {"text": short.rationale, "markdown": _help_markdown(code, short)}
        if short.doc:
            descriptor["helpUri"] = short.doc
    return descriptor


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
        short: ShortExplanation | None = view.explanations.get(rule_id)
        descriptors.append(_rule_descriptor(rule, short) if rule is not None else _internal_descriptor(rule_id, short))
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
            "limits": limits_payload(report.outcome.limits),
            "rulesets": view.rulesets(),
        },
    }
    document: dict[str, Any] = {"$schema": SARIF_SCHEMA, "version": SARIF_VERSION, "runs": [run]}
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
