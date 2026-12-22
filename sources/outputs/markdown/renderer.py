from sources.constants import MARKDOWN_MAX_ROWS, PROGRAM_VERSION
from sources.diagnostics.model import Diagnostic
from sources.enums import ExitCode, SeverityLevel
from sources.outputs.report import ReportView


# Verdict of each exit code (the words of the text report).
VERDICTS: dict[ExitCode, str] = {ExitCode.OK: "PASSED", ExitCode.FINDINGS: "FAILED", ExitCode.TIMEOUT: "TIMEOUT"}


def cell(text: str) -> str:
    """
        Text safe in a Markdown table cell: pipes escaped, line breaks turned into spaces, HTML brackets escaped.

        Parameters
        ----------
        text : str
            Raw text.

        Returns
        ----------
        str
            The cell text.
    """
    return " ".join(text.split()).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def _location(item: Diagnostic) -> str:
    """
        Location of a finding as an inline code span.

        Parameters
        ----------
        item : Diagnostic
            The finding.

        Returns
        ----------
        str
            `` `path:line:column` `` (pipes escaped).
    """
    return "`" + f"{item.location.path}:{item.location.line}:{item.location.column}".replace("`", "'").replace("|", "\\|") + "`"


def render_markdown(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the Markdown report (plan 08, OUT-06; plan 36, POLISH-16), for a pull request comment, a job summary
        (`$GITHUB_STEP_SUMMARY`) or a wiki: a title, the result, a table of findings by severity, then one table row
        per shown finding (the review items only when `--min-severity info` shows them), at most MARKDOWN_MAX_ROWS rows.

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether the table of findings is left out.

        Returns
        ----------
        str
            The Markdown text, with a final newline.
    """
    report = view.report
    findings: tuple[Diagnostic, ...] = view.findings
    totals: dict[str, int] = view.severity_totals(findings)
    lines: list[str] = [
        "## JCCS report",
        "",
        f"**Result: {VERDICTS.get(report.exit_code, 'ERROR')}** ({cell(report.outcome.reason)}), JCCS {PROGRAM_VERSION}.",
        "",
        "| Severity | Findings |",
        "|----------|---------:|",
        *(f"| {level.value} | {totals.get(level.value, 0)} |" for level in reversed(tuple(SeverityLevel))),
        f"| **total** | **{len(findings)}** |",
        "",
        f"Counted: {report.outcome.counted}. Review items: {len(view.review_items)}. Files: {len(report.result.files_analyzed)}.",
    ]
    if report.baseline is not None:
        lines.append(f"Baseline `{cell(report.baseline.path)}`: {len(report.baseline.hidden)} known finding(s) hidden.")
    if report.changed_lines is not None:
        lines.append(f"Changed lines since `{cell(report.changed_lines.ref)}`: {report.changed_lines.hidden} finding(s) outside them hidden.")
    items: list[Diagnostic] = [] if summary_only else sorted((*findings, *view.review_items), key=lambda item: item.sort_key())
    if items:
        lines += ["", f"### Findings ({len(items)})", "", "| Location | Code | Severity | Message |", "|----------|------|----------|---------|"]
        lines += [f"| {_location(item)} | {cell(view.code(item))} | {'review' if item.review else item.severity.value} | {cell(view.message(item))} |"
                  for item in items[:MARKDOWN_MAX_ROWS]]
        if len(items) > MARKDOWN_MAX_ROWS:
            lines += ["", f"{len(items) - MARKDOWN_MAX_ROWS} more finding(s) not listed: see the full report (`--report json:<path>`)."]
    return "\n".join(lines) + "\n"
