from dataclasses import dataclass
from itertools import groupby

from sources.analysis.source import SourceFile
from sources.constants import EXPLAIN_INDENT, LEVEL_EXTREME_SILENT, LEVEL_NORMAL, LEVEL_SILENT
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import LimitsVerdict, limits_sentence
from sources.enums import ExitCode
from sources.outputs.report import ReportView
from sources.outputs.terminal.style import Style


@dataclass(frozen=True, slots=True)
class TextOptions:
    """
        How the text report is laid out (plan 08, sections 2-3).
        (dataclass)

        Attributes
        ----------
        level : int
            Console level (LEVEL_* constants).
        grouped : bool
            Group findings by file with source excerpts (terminals); flat lines otherwise.
        summary_only : bool
            Report totals only, no individual findings.
        style : Style
            Colour adapter.
    """

    level: int
    grouped: bool
    summary_only: bool
    style: Style


def _flat_line(view: ReportView, item: Diagnostic, review: bool) -> str:
    """
        Stable one-line form: `<path>:<line>:<column>: <severity> [<code>] <message>`.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        review : bool
            Whether the item is to review (suffix " (to review)").

        Returns
        ----------
        str
            The line.
    """
    location = item.location
    suffix: str = " (to review)" if review else ""
    return f"{location.path}:{location.line}:{location.column}: {item.severity.value} [{view.code(item)}] {view.message(item)}{suffix}"


def _explanation_lines(view: ReportView, item: Diagnostic, style: Style) -> list[str]:
    """
        `--explain` lines under a diagnostic (plan 15, section 9.2): the lead of the rationale and the command that
        explains the code as printed.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        style : Style
            Colour adapter.

        Returns
        ----------
        list[str]
            The lines (empty without `--explain` or without a text for the rule).
    """
    short = view.explanations.get(item.rule_id)
    if short is None:
        return []
    return [f"{EXPLAIN_INDENT}{style.dim('why: ' + short.lead)}", f"{EXPLAIN_INDENT}{style.dim('see: jccs explain ' + view.code(item))}"]


def _excerpt(source: SourceFile | None, item: Diagnostic, style: Style) -> list[str]:
    """
        Source line of a diagnostic with a caret under its column.

        Parameters
        ----------
        source : SourceFile | None
            File of the diagnostic.
        item : Diagnostic
            The diagnostic.
        style : Style
            Colour adapter.

        Returns
        ----------
        list[str]
            The excerpt lines (empty when the line is not available).
    """
    if source is None or not 1 <= item.location.line <= len(source.lines):
        return []
    text: str = source.lines[item.location.line - 1].text.replace("\t", " ")
    width: int = max((item.location.end_column or item.location.column + 1) - item.location.column, 1) if item.location.end_line in (None, item.location.line) else 1
    return [f"        {style.dim(text)}", "        " + " " * (item.location.column - 1) + style.severity("^" * width, item.severity)]


def _grouped(view: ReportView, items: tuple[Diagnostic, ...], style: Style, excerpts: bool) -> list[str]:
    """
        Diagnostics grouped by file, with a header per file.

        Parameters
        ----------
        view : ReportView
            The report.
        items : tuple[Diagnostic, ...]
            Diagnostics, sorted by path.
        style : Style
            Colour adapter.
        excerpts : bool
            Whether source excerpts are shown.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = []
    files = view.report.project.files
    for path, group in groupby(items, key=lambda entry: entry.location.path):
        lines.append(style.bold(path))
        for item in group:
            position: str = f"{item.location.line}:{item.location.column}"
            severity: str = style.severity(f"{item.severity.value:<5}", item.severity)
            lines.append(f"  {position:<8} {severity}  {style.bold(view.code(item))}  {view.message(item)}")
            if excerpts:
                lines.extend(_excerpt(files.get(path), item, style))
            lines.extend(_explanation_lines(view, item, style))
        lines.append("")
    return lines


def render_text(view: ReportView, options: TextOptions) -> str:
    """
        Render the text report.

        Parameters
        ----------
        view : ReportView
            The report.
        options : TextOptions
            Layout options.

        Returns
        ----------
        str
            The report ("" at the extreme silent level).
    """
    if options.level >= LEVEL_EXTREME_SILENT:
        return ""
    style: Style = options.style
    report = view.report
    lines: list[str] = []
    if options.level == LEVEL_NORMAL and not options.summary_only:
        if options.grouped:
            lines.extend(_grouped(view, view.findings, style, excerpts=True))
            if view.review_items:
                lines.append(style.notice(f"To review ({len(view.review_items)}):"))
                lines.extend(_grouped(view, view.review_items, style, excerpts=False))
        else:
            for review, items in ((False, view.findings), (True, view.review_items)):
                for item in items:
                    lines.append(_flat_line(view, item, review))
                    lines.extend(_explanation_lines(view, item, style))
            if view.findings or view.review_items:
                lines.append("")
    if options.level <= LEVEL_SILENT:
        rows = view.rule_totals()
        if rows:
            lines.append(style.bold("Findings by rule:"))
            width: int = max(len(row[0]) for row in rows)
            for code, title, worst, count in rows:
                lines.append(f"  {code:<{width}}  {style.severity(f'{count:>4}', worst)}  {title}")
            lines.append("")
        totals: dict[str, int] = view.severity_totals(view.findings)
        summary: str = ", ".join(f"{count} {name}" for name, count in totals.items())
        hidden: str = f"  |  Hidden: {report.hidden} below {report.min_severity.value}" if report.hidden else ""
        lines.append(f"Files analysed: {len(report.result.files_analyzed)}  |  Findings: {len(view.findings)} ({summary})  |  To review: {len(view.review_items)}{hidden}")
        fixed: str | None = view.fixed_line()
        if fixed is not None:
            lines.append(fixed)
    exit_code: ExitCode = report.exit_code
    if exit_code is ExitCode.OK:
        verdict: str = style.success("PASSED")
    elif exit_code is ExitCode.FINDINGS:
        verdict = style.failure("FAILED")
    else:
        verdict = style.error("ERROR")
    lines.append(f"Result: {verdict} ({report.outcome.reason})")
    limits: LimitsVerdict | None = report.outcome.limits
    if limits is not None:
        word: str = style.success("ACCEPTED") if limits.passed else style.failure("REJECTED")
        lines.append(f"Limits ({limits.name}): {word} - {limits.summary()} (findings/tolerated). {limits_sentence(limits)}")
    return "\n".join(lines) + "\n"
