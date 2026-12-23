from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType
from typing import Any
from urllib.parse import quote

from sources.constants import (
    ANALYSIS_ERROR_CODE,
    ENCODING_CODE,
    FILE_SKIPPED_CODE,
    IGNORED_SUPPRESSION_CODE,
    INTERNAL_ERROR_CODE,
    INVALID_SUPPRESSION_CODE,
    PROGRAM_NAME,
    PROGRAM_URL,
    PROGRAM_VERSION,
    PROJECT_PACKAGE,
    SYNTAX_ERROR_CODE,
    TIMEOUT_CODE,
    UNUSED_SUPPRESSION_CODE,
)
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import limits_payload
from sources.enums import ExitCode, SeverityLevel
from sources.explain.model import ShortExplanation
from sources.outputs.json.renderer import json_data
from sources.outputs.report import ReportView
from sources.outputs.stream import STREAM_MARKER, collect, stream_document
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

# `kind` of the SARIF suppression object of an inline directive (SARIF 2.1.0, section 3.35.2; plan 25, SUP-15).
SUPPRESSION_KIND: str = "inSource"

# `status` of the SARIF suppression object of an honoured directive (SARIF 2.1.0, section 3.35.3).
SUPPRESSION_STATUS: str = "accepted"

# Suppression kind of a known finding hidden by a baseline file (plan 32, TEAM-01): the reason is outside the source.
BASELINE_SUPPRESSION_KIND: str = "external"

# `baselineState` of the results of a run with a baseline: hidden known findings, and the other findings.
BASELINE_STATE_KNOWN: str = "unchanged"
BASELINE_STATE_NEW: str = "new"

# Description of the internal `jccs/*` codes (plan 06, section 4), for `tool.driver.rules`.
INTERNAL_RULES: dict[str, str] = {
    INTERNAL_ERROR_CODE: "A rule or analysis step crashed",
    ANALYSIS_ERROR_CODE: "A language frontend raised on the file",
    SYNTAX_ERROR_CODE: "File only partially parsed",
    ENCODING_CODE: "File is not valid UTF-8",
    FILE_SKIPPED_CODE: "File not analysed",
    TIMEOUT_CODE: "File not analysed: the run reached its time budget",
    INVALID_SUPPRESSION_CODE: "Suppression directive that does not parse or cannot apply",
    UNUSED_SUPPRESSION_CODE: "Suppression directive selector that suppresses nothing",
    IGNORED_SUPPRESSION_CODE: "Suppression directive the project does not honour",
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


def _physical_location(path: str, region: dict[str, int]) -> dict[str, Any]:
    """
        SARIF physical location of a region of a project file.

        Parameters
        ----------
        path : str
            File, relative POSIX path.
        region : dict[str, int]
            The region (`startLine`, `startColumn`, ...).

        Returns
        ----------
        dict[str, Any]
            The physical location.
    """
    return {"artifactLocation": {"uri": quote(path), "uriBaseId": SOURCE_ROOT}, "region": region}


def _suppressions(item: Diagnostic) -> list[dict[str, Any]]:
    """
        `suppressions` array of a result (plan 25, section 8; SARIF 2.1.0, section 3.27.23): one `inSource`,
        `accepted` object located on the directive when an inline directive suppresses the diagnostic, else empty.
        Every result carries the array, since SARIF requires all results of a run to have it or none.

        Parameters
        ----------
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        list[dict[str, Any]]
            The array.
    """
    record = item.suppressed
    if record is None:
        return []
    suppression: dict[str, Any] = {"kind": SUPPRESSION_KIND, "status": SUPPRESSION_STATUS}
    if record.reason:
        suppression["justification"] = record.reason
    suppression["location"] = {"physicalLocation": _physical_location(item.location.path, {"startLine": record.line, "startColumn": record.column})}
    return [suppression]


def _baseline_suppression(view: ReportView) -> dict[str, Any]:
    """
        SARIF suppression of a known finding hidden by the baseline file of the run (plan 32, TEAM-01).

        Parameters
        ----------
        view : ReportView
            The report (with a baseline).

        Returns
        ----------
        dict[str, Any]
            The suppression object.
    """
    baseline = view.report.baseline
    return {"kind": BASELINE_SUPPRESSION_KIND, "status": SUPPRESSION_STATUS, "justification": f"baseline {baseline.path if baseline is not None else ''}".strip()}


def _fix(view: ReportView, suggestion: Any) -> dict[str, Any]:
    """
        SARIF `fix` of a fix suggestion (plan 36, POLISH-11): one replacement of the whole lines it changes.

        Parameters
        ----------
        view : ReportView
            The report (the text of the replaced lines).
        suggestion : ReviewSuggestion
            The suggestion, by project path.

        Returns
        ----------
        dict[str, Any]
            The fix.
    """
    last: str = view.line_text(suggestion.path, suggestion.end_line) or ""
    region: dict[str, int] = {"startLine": suggestion.start_line, "startColumn": 1, "endLine": suggestion.end_line, "endColumn": len(last) + 1}
    return {
        "description": {"text": f"{suggestion.description} ({suggestion.fix} fix)"},
        "artifactChanges": [{
            "artifactLocation": {"uri": quote(suggestion.path), "uriBaseId": SOURCE_ROOT},
            "replacements": [{"deletedRegion": region, "insertedContent": {"text": suggestion.replacement}}],
        }],
    }


def _result(view: ReportView, item: Diagnostic, index: int, component: int | None = None, known: bool = False, fixes: Mapping[str, Any] = MappingProxyType({})) -> dict[str, Any]:
    """
        SARIF result of one diagnostic. Review items get `kind: review` (SARIF then requires `level: none`). A rule of
        an addon is referenced by `rule` (its index in the rules of its extension and the index of that extension)
        instead of `ruleIndex` (plan 18, section 10.6).

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        index : int
            Index of its rule in `tool.driver.rules`, or in the rules of its extension.
        component : int | None
            Index of the extension (`tool.extensions`) that holds the rule, or None for the driver.
        known : bool
            Whether the baseline of the run hid the finding (`baselineState: unchanged` and an external suppression).
        fixes : Mapping[str, ReviewSuggestion]
            Fix suggestions by fingerprint (`fixes` of the result, plan 36, POLISH-11).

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
    reference: dict[str, Any] = {"ruleIndex": index} if component is None else {
        "rule": {"id": item.rule_id, "index": index, "toolComponent": {"index": component}},
    }
    result: dict[str, Any] = {
        "ruleId": item.rule_id,
        **reference,
        "kind": "review" if item.review else "fail",
        "level": "none" if item.review else LEVEL_BY_SEVERITY[item.severity],
        "message": {"text": f"{view.code(item)}: {view.message(item)}"},
        "locations": [{"physicalLocation": _physical_location(location.path, region)}],
        "partialFingerprints": {FINGERPRINT_KEY: item.fingerprint},
        "suppressions": _suppressions(item) if not known else [_baseline_suppression(view)],
        "properties": {
            "severity": item.severity.value,
            "code": view.code(item),
            "detection": item.detection.value,
            "counted": view.counted(item),
            "data": json_data(item.data),
        },
    }
    if view.report.baseline is not None:
        result["baselineState"] = BASELINE_STATE_KNOWN if known else BASELINE_STATE_NEW
    if not known and item.fingerprint in fixes:
        result["fixes"] = [_fix(view, fixes[item.fingerprint])]
    return result


def render_sarif(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the SARIF 2.1.0 report as one string (`write_sarif`).

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether `results` is left empty.

        Returns
        ----------
        str
            The SARIF document, with a final newline.
    """
    return collect(lambda write: write_sarif(view, write, summary_only=summary_only))


def write_sarif(view: ReportView, write: Callable[[str], None], *, summary_only: bool) -> None:
    """
        Render the SARIF 2.1.0 report (plan 08, section 5). Deterministic: no timestamp, rules sorted by ID. With
        addons, `tool.extensions` holds one component per addon (name, version, homepage, the rules of that addon);
        the driver keeps the built-in, custom and internal rules (plan 18, section 10.6). Suppressed diagnostics are
        always in `results`, with a non-empty `suppressions` array, whatever `--show-suppressed` says: SARIF
        consumers filter them themselves (plan 25, section 8). With a baseline, the known findings it hid are in
        `results` too, with an external suppression, and every result has a `baselineState` (plan 32, TEAM-01). A
        shown finding whose fix the engine proves alone gets `fixes`: one replacement of the lines it changes (plan 36,
        POLISH-11).

        The results are written one at a time (plan 38, MEM-04).

        Parameters
        ----------
        view : ReportView
            The report.
        write : Callable[[str], None]
            Called with each piece of the text.
        summary_only : bool
            Whether `results` is left empty (totals stay in `run.properties`).

        Returns
        ----------
        None
            Nothing.
    """
    report = view.report
    known: tuple[Diagnostic, ...] = report.baseline.hidden if report.baseline is not None else ()
    known_ids: set[int] = {id(item) for item in known}
    diagnostics: tuple[Diagnostic, ...] = tuple(sorted((*report.result.diagnostics, *view.suppressed, *known), key=lambda item: item.sort_key()))
    rule_ids: set[str] = {bound.rule.id for bound in report.plan.rules} | {item.rule_id for item in diagnostics}
    components: dict[str, int] = {entry.name: position for position, entry in enumerate(view.addon_entries())}
    extensions: list[dict[str, Any]] = []
    for entry in view.addon_entries():
        extension: dict[str, Any] = {"name": entry.name, "version": entry.version}
        if entry.homepage:
            extension["informationUri"] = entry.homepage
        extension["rules"] = []
        extensions.append(extension)
    descriptors: list[dict[str, Any]] = []
    index: dict[str, tuple[int, int | None]] = {}
    for rule_id in sorted(rule_ids):
        rule: RuleDefinition | None = report.catalog.rules.get(rule_id)
        short: ShortExplanation | None = view.explanations.get(rule_id)
        addon: str | None = view.addon_of(rule) if rule is not None else None
        target: list[dict[str, Any]] = descriptors if addon not in components else extensions[components[addon]]["rules"]
        index[rule_id] = (len(target), components.get(addon) if addon is not None else None)
        target.append(_rule_descriptor(rule, short) if rule is not None else _internal_descriptor(rule_id, short))
    fixes: dict[str, Any] = {suggestion.fingerprint: suggestion for suggestion in report.suggestions or ()}
    root_uri: str = report.root.as_uri().rstrip("/") + "/"
    tool: dict[str, Any] = {"driver": {"name": PROGRAM_NAME, "version": PROGRAM_VERSION, "informationUri": PROGRAM_URL, "rules": descriptors}}
    if extensions:
        tool["extensions"] = extensions
    run: dict[str, Any] = {
        "tool": tool,
        "originalUriBaseIds": {SOURCE_ROOT: {"uri": root_uri}},
        "invocations": [{
            "executionSuccessful": report.exit_code not in (ExitCode.INTERNAL, ExitCode.TIMEOUT),
            "exitCode": int(report.exit_code),
            "exitCodeDescription": report.outcome.reason,
        }],
        "columnKind": "unicodeCodePoints",
        "results": STREAM_MARKER,
        "properties": {
            "findings": len(view.findings),
            "review": len(view.review_items),
            "counted": report.outcome.counted,
            "fixed": len(report.fixes),
            "severities": view.severity_totals(view.findings),
            "limits": limits_payload(report.outcome.limits),
            "rulesets": view.rulesets(),
            **({"addons": "disabled"} if view.addons_disabled else {}),
        },
    }
    document: dict[str, Any] = {"$schema": SARIF_SCHEMA, "version": SARIF_VERSION, "runs": [run]}
    results: Iterable[dict[str, Any]] = () if summary_only else (_result(view, item, *index[item.rule_id], known=id(item) in known_ids, fixes=fixes)
                                                                 for item in diagnostics)
    stream_document(document, results, write)
    write("\n")
