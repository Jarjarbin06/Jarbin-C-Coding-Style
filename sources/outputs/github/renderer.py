from sources.constants import SEVERITY_RANK
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import LimitsVerdict, limits_sentence
from sources.enums import SeverityLevel
from sources.outputs.report import ReportView
from sources.outputs.terminal.renderer import suppression_line


# GitHub annotation command of each severity (plan 06, section 3).
COMMAND_BY_SEVERITY: dict[SeverityLevel, str] = {
    SeverityLevel.INFO: "notice",
    SeverityLevel.MINOR: "warning",
    SeverityLevel.MAJOR: "error",
    SeverityLevel.FATAL: "error",
}

# Command used for review items (heuristic and manual checks never fail the run).
REVIEW_COMMAND: str = "notice"

# Annotations GitHub keeps per job; beyond it a notice says the rest is only in the log (plan 08, section 5).
GITHUB_ANNOTATIONS_PER_JOB: int = 50

# Characters escaped in the message of a workflow command.
DATA_ESCAPES: tuple[tuple[str, str], ...] = (("%", "%25"), ("\r", "%0D"), ("\n", "%0A"))

# Characters escaped in the properties of a workflow command (in addition to DATA_ESCAPES).
PROPERTY_ESCAPES: tuple[tuple[str, str], ...] = DATA_ESCAPES + ((":", "%3A"), (",", "%2C"))


def escape_data(text: str) -> str:
    """
        Escape the message part of a workflow command.

        Parameters
        ----------
        text : str
            Raw text.

        Returns
        ----------
        str
            Escaped text.
    """
    for raw, escaped in DATA_ESCAPES:
        text = text.replace(raw, escaped)
    return text


def escape_property(text: str) -> str:
    """
        Escape a property value of a workflow command.

        Parameters
        ----------
        text : str
            Raw text.

        Returns
        ----------
        str
            Escaped text.
    """
    for raw, escaped in PROPERTY_ESCAPES:
        text = text.replace(raw, escaped)
    return text


def _annotation(view: ReportView, item: Diagnostic) -> str:
    """
        Workflow command of one diagnostic.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            e.g. "::error file=src/a.c,line=3,col=5,title=C-C3::the goto keyword is forbidden".
    """
    location = item.location
    properties: list[tuple[str, str]] = [("file", location.path), ("line", str(location.line)), ("col", str(location.column))]
    if location.end_line is not None:
        properties.append(("endLine", str(location.end_line)))
    if location.end_column is not None and location.end_line in (None, location.line):
        properties.append(("endColumn", str(location.end_column)))
    title: str = view.code(item) + (" (to review)" if item.review else "")
    properties.append(("title", title))
    command: str = REVIEW_COMMAND if item.review else COMMAND_BY_SEVERITY[item.severity]
    rendered: str = ",".join(f"{key}={escape_property(value)}" for key, value in properties)
    return f"::{command} {rendered}::{escape_data(view.message(item))}"


def render_github(view: ReportView, *, summary_only: bool, max_annotations: int | None = None) -> str:
    """
        Render GitHub Actions workflow annotations (plan 08, section 6): one command per diagnostic, most severe
        first, then a plain summary line. Every annotation is emitted; past the per-job limit a notice says that
        GitHub only displays part of them. Suppressed diagnostics are never annotated (annotations are for findings to
        act on); a `Suppressed:` line follows the summary when the run has suppressions (plan 25, section 8).

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether only the summary line is written.
        max_annotations : int | None
            Largest number of annotations emitted (`--max-annotations`), or None for all.

        Returns
        ----------
        str
            The commands, one per line, with a final newline.
    """
    lines: list[str] = []
    if not summary_only:
        items: list[Diagnostic] = sorted(
            view.report.result.diagnostics,
            key=lambda item: (item.review, -SEVERITY_RANK[item.severity], item.sort_key()),
        )
        emitted: list[Diagnostic] = items if max_annotations is None else items[:max_annotations]
        lines.extend(_annotation(view, item) for item in emitted)
        if len(emitted) < len(items):
            hidden: str = f"{len(items) - len(emitted)} more finding(s) not annotated (--max-annotations {max_annotations}); see the full report (--report)"
            lines.append(f"::notice title={escape_property('jccs')}::{escape_data(hidden)}")
        elif len(emitted) > GITHUB_ANNOTATIONS_PER_JOB:
            notice: str = (
                f"{len(emitted)} annotations emitted; GitHub displays at most {GITHUB_ANNOTATIONS_PER_JOB} per job, "
                "the others are only in this log (use --report for a full artifact)"
            )
            lines.append(f"::notice title={escape_property('jccs')}::{escape_data(notice)}")
    totals: dict[str, int] = view.severity_totals(view.findings)
    counts: str = ", ".join(f"{count} {name}" for name, count in totals.items())
    fixed: str = f", {len(view.report.fixes)} fixed" if view.report.fixing else ""
    lines.append(f"jccs: {len(view.findings)} finding(s) ({counts}), {len(view.review_items)} to review{fixed}; {view.report.outcome.reason}")
    suppression: str | None = suppression_line(view)
    if suppression is not None:
        lines.append(f"jccs: {suppression}")
    limits: LimitsVerdict | None = view.report.outcome.limits
    if limits is not None:
        command: str = "notice" if limits.passed else "error"
        lines.append(f"::{command} title={escape_property(f'{limits.name} limits')}::{escape_data(limits_sentence(limits) + ' Findings/tolerated: ' + limits.summary() + '.')}")
    return "\n".join(lines) + "\n"
