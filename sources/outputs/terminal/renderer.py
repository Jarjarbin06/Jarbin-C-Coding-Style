from dataclasses import dataclass
from itertools import groupby

from sources.analysis.source import SourceFile
from sources.constants import EXPLAIN_INDENT, LEVEL_EXTREME_SILENT, LEVEL_NORMAL, LEVEL_SILENT, SEVERITY_ORDER, STAGED_REF
from sources.diagnostics.model import Diagnostic
from sources.engine.api import BaselineSummary, ChangedLinesSummary
from sources.engine.outcome import LimitsVerdict, limits_sentence
from sources.enums import ExitCode, GroupBy, SeverityLevel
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
        group_by : GroupBy
            Blocks of the report (`--group-by`, plan 08, section 4.4).
        top : int | None
            Largest groups kept (`--top`, section 4.5), or None for all.
    """

    level: int
    grouped: bool
    summary_only: bool
    style: Style
    group_by: GroupBy = GroupBy.FILE
    top: int | None = None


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


# Word naming the hidden groups of each layout (`... 3 more rules hidden`).
GROUP_WORDS: dict[GroupBy, str] = {GroupBy.FILE: "files", GroupBy.RULE: "rules", GroupBy.SEVERITY: "severities"}


def _key(item: Diagnostic, group_by: GroupBy) -> str:
    """
        Group of a diagnostic.

        Parameters
        ----------
        item : Diagnostic
            The diagnostic.
        group_by : GroupBy
            Layout.

        Returns
        ----------
        str
            Path, rule ID or severity.
    """
    if group_by is GroupBy.RULE:
        return item.rule_id
    if group_by is GroupBy.SEVERITY:
        return item.severity.value
    return item.location.path


def _natural_order(view: ReportView, keys: set[str], group_by: GroupBy) -> list[str]:
    """
        Order of the groups without `--top`: files by path, rules as the per-rule summary (most findings first, then
        code), severities fatal to info.

        Parameters
        ----------
        view : ReportView
            The report.
        keys : set[str]
            Groups present.
        group_by : GroupBy
            Layout.

        Returns
        ----------
        list[str]
            The groups, in order.
    """
    if group_by is GroupBy.SEVERITY:
        return [level.value for level in SEVERITY_ORDER if level.value in keys]
    if group_by is GroupBy.RULE:
        counts: dict[str, int] = {}
        for item in view.findings + view.review_items:
            counts[item.rule_id] = counts.get(item.rule_id, 0) + 1
        codes: dict[str, str] = {item.rule_id: view.code(item) for item in view.findings + view.review_items}
        return sorted(keys, key=lambda key: (-counts.get(key, 0), codes.get(key, key)))
    return sorted(keys)


def _ranked(view: ReportView, keys: set[str], group_by: GroupBy) -> list[str]:
    """
        Groups ranked for `--top` (plan 08, section 4.5): counted findings, then review items, then name.

        Parameters
        ----------
        view : ReportView
            The report.
        keys : set[str]
            Groups present.
        group_by : GroupBy
            Layout.

        Returns
        ----------
        list[str]
            The groups, largest first.
    """
    counted: dict[str, int] = {}
    review: dict[str, int] = {}
    for item in view.findings:
        if view.counted(item):
            counted[_key(item, group_by)] = counted.get(_key(item, group_by), 0) + 1
    for item in view.review_items:
        review[_key(item, group_by)] = review.get(_key(item, group_by), 0) + 1
    return sorted(keys, key=lambda key: (-counted.get(key, 0), -review.get(key, 0), key))


def _selected_groups(view: ReportView, options: TextOptions) -> tuple[list[str], int]:
    """
        Groups shown, in order, and the number hidden by `--top`.

        Parameters
        ----------
        view : ReportView
            The report.
        options : TextOptions
            Layout options.

        Returns
        ----------
        tuple[list[str], int]
            The groups and the hidden count.
    """
    keys: set[str] = {_key(item, options.group_by) for item in view.findings + view.review_items}
    if options.top is None:
        return _natural_order(view, keys, options.group_by), 0
    ranked: list[str] = _ranked(view, keys, options.group_by)
    return ranked[:options.top], max(len(ranked) - options.top, 0)


def _block_line(view: ReportView, item: Diagnostic, group_by: GroupBy, style: Style) -> str:
    """
        Line of a diagnostic inside a rule or severity block.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        group_by : GroupBy
            Layout (RULE or SEVERITY).
        style : Style
            Colour adapter.

        Returns
        ----------
        str
            The line.
    """
    location = item.location
    where: str = f"{location.path}:{location.line}:{location.column}"
    if group_by is GroupBy.SEVERITY:
        return f"  {where} [{style.bold(view.code(item))}] {view.message(item)}"
    return f"  {where} {view.message(item)}"


def _blocks(view: ReportView, items: tuple[Diagnostic, ...], keys: list[str], group_by: GroupBy, style: Style) -> list[str]:
    """
        Rule or severity blocks (plan 08, section 4.4): a header with the count, then one line per diagnostic.

        Parameters
        ----------
        view : ReportView
            The report.
        items : tuple[Diagnostic, ...]
            Diagnostics of the part (findings, or review items).
        keys : list[str]
            Groups shown, in order.
        group_by : GroupBy
            Layout.
        style : Style
            Colour adapter.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = []
    for key in keys:
        members: list[Diagnostic] = [item for item in items if _key(item, group_by) == key]
        if not members:
            continue
        if group_by is GroupBy.SEVERITY:
            header: str = style.severity(key, SeverityLevel(key)) + f" ({len(members)})"
        else:
            header = f"{style.bold(members[0].code)} {key} ({len(members)})"
        lines.append(header)
        for item in members:
            lines.append(_block_line(view, item, group_by, style))
            lines.extend(_explanation_lines(view, item, style))
        lines.append("")
    return lines


def _findings_part(view: ReportView, options: TextOptions) -> list[str]:
    """
        Diagnostics part of the normal level: blocks of the chosen layout, review items in their own part, then the
        line naming the groups hidden by `--top`.

        Parameters
        ----------
        view : ReportView
            The report.
        options : TextOptions
            Layout options.

        Returns
        ----------
        list[str]
            The lines.
    """
    style: Style = options.style
    keys, hidden = _selected_groups(view, options)
    shown: set[str] = set(keys)
    rank: dict[str, int] = {key: index for index, key in enumerate(keys)}
    findings: tuple[Diagnostic, ...] = tuple(item for item in view.findings if _key(item, options.group_by) in shown)
    review: tuple[Diagnostic, ...] = tuple(item for item in view.review_items if _key(item, options.group_by) in shown)
    lines: list[str] = []
    if options.group_by is GroupBy.FILE:
        ordered = lambda items: tuple(sorted(items, key=lambda item: (rank[item.location.path], item.sort_key())))  # noqa: E731
        findings, review = ordered(findings), ordered(review)
        if options.grouped:
            lines.extend(_grouped(view, findings, style, excerpts=True))
            if review:
                lines.append(style.notice(f"To review ({len(review)}):"))
                lines.extend(_grouped(view, review, style, excerpts=False))
        else:
            for is_review, items in ((False, findings), (True, review)):
                for item in items:
                    lines.append(_flat_line(view, item, is_review))
                    lines.extend(_explanation_lines(view, item, style))
            if findings or review:
                lines.append("")
    else:
        lines.extend(_blocks(view, findings, keys, options.group_by, style))
        if review:
            lines.append(style.notice(f"To review ({len(review)}):"))
            lines.extend(_blocks(view, review, keys, options.group_by, style))
    if hidden:
        lines.extend([f"... {hidden} more {GROUP_WORDS[options.group_by]} hidden (--top {options.top})", ""])
    return lines


def suppression_line(view: ReportView) -> str | None:
    """
        Summary line of the suppressions of a run (plan 25, section 8): `Suppressed: 3 inline (unused directives: 1)`,
        with the invalid and ignored directives when there are some; None when there is nothing to say.

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        str | None
            The line, or None.
    """
    counts: dict[str, int | dict[str, int]] = view.suppression_counts()
    notes: list[str] = [f"{label}: {counts[key]}" for key, label in (("unused", "unused directives"), ("invalid", "invalid"), ("ignored", "ignored"))
                        if counts[key]]
    if not counts["total"] and not notes:
        return None
    return f"Suppressed: {counts['total']} inline" + (f" ({', '.join(notes)})" if notes else "")


def baseline_line(baseline: BaselineSummary) -> str:
    """
        Summary line of a baseline (plan 32, TEAM-01): `Baseline: 120 known finding(s) hidden, 4 fixed (run
        --baseline-write to prune them)`, the advice only when some entries are fixed.

        Parameters
        ----------
        baseline : BaselineSummary
            The baseline of the run.

        Returns
        ----------
        str
            The line.
    """
    advice: str = " (run --baseline-write to prune them)" if baseline.fixed else ""
    return f"Baseline: {len(baseline.hidden)} known finding(s) hidden, {baseline.fixed} fixed{advice}"


def changed_lines_line(changes: ChangedLinesSummary) -> str:
    """
        Summary line of `--changed-lines` (plan 32, TEAM-02): `Changed lines: 3 file(s), 42 line(s) since origin/main`
        (`staged` for the index), with the findings left out of the changed lines when there are some.

        Parameters
        ----------
        changes : ChangedLinesSummary
            What the run kept.

        Returns
        ----------
        str
            The line.
    """
    since: str = "staged" if changes.ref == STAGED_REF else f"since {changes.ref}"
    outside: str = f"  ({changes.hidden} finding(s) outside them)" if changes.hidden else ""
    return f"Changed lines: {changes.files} file(s), {changes.lines} line(s) {since}{outside}"


def _suppressed_part(view: ReportView, style: Style) -> list[str]:
    """
        `Suppressed findings` section of `--show-suppressed` (plan 25, section 8): one line per suppressed
        diagnostic, with the form, scope and reason of its directive.

        Parameters
        ----------
        view : ReportView
            The report.
        style : Style
            Colour adapter.

        Returns
        ----------
        list[str]
            The lines (none when nothing is suppressed).
    """
    if not view.show_suppressed or not view.suppressed:
        return []
    lines: list[str] = [style.notice(f"Suppressed findings ({len(view.suppressed)}):")]
    for item in view.suppressed:
        record = item.suppressed
        detail: str = f"{record.form} {record.scope.replace('_', ' ')}, line {record.line}" if record is not None else ""
        reason: str = f": {record.reason}" if record is not None and record.reason else ""
        lines.append(f"{_flat_line(view, item, item.review)}  [{detail}{reason}]")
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
    headers: list[str] = [header for header in (view.addons_header(), view.skipped_header(), view.rulesets_header()) if header is not None]
    if headers and options.level <= LEVEL_SILENT:
        lines.extend([*headers, ""])
    if options.level == LEVEL_NORMAL and not options.summary_only:
        lines.extend(_findings_part(view, options))
        lines.extend(_suppressed_part(view, style))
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
        counted_note: str = f" ({report.hidden_counted} counted)" if report.hidden_counted else ""
        hidden: str = f"  |  Hidden: {report.hidden} below {report.min_severity.value}{counted_note}" if report.hidden else ""
        other: int = report.other_files_analysed
        context: str = f" ({other} other file{'s' if other != 1 else ''} in the context)" if other else ""
        lines.append(f"Files analysed: {len(report.result.files_analyzed) - other}{context}  |  Findings: {len(view.findings)} ({summary})  |  To review: {len(view.review_items)}{hidden}")
        suppression: str | None = suppression_line(view)
        if suppression is not None:
            lines.append(suppression)
        fixed: str | None = view.fixed_line()
        if fixed is not None:
            lines.append(fixed)
        since = report.since_last
        if since is not None:
            note: str = "  (no previous run)" if since.reference is None else ""
            if since.reference is not None and since.reference.get("addons_changed"):
                note = "  (the previous run had other addons)"
            suppressed_since: str = f"  Suppressed: {since.suppressed}" if since.suppressed else ""
            lines.append(f"New: {since.new}  Fixed: {since.fixed}{suppressed_since}{note}")
        if report.baseline is not None:
            lines.append(baseline_line(report.baseline))
        if report.changed_lines is not None:
            lines.append(changed_lines_line(report.changed_lines))
    exit_code: ExitCode = report.exit_code
    if exit_code is ExitCode.OK:
        verdict: str = style.success("PASSED")
    elif exit_code is ExitCode.FINDINGS:
        verdict = style.failure("FAILED")
    elif exit_code is ExitCode.TIMEOUT:
        verdict = style.error("TIMEOUT")
    else:
        verdict = style.error("ERROR")
    lines.append(f"Result: {verdict} ({report.outcome.reason})")
    limits: LimitsVerdict | None = report.outcome.limits
    if limits is not None:
        word: str = style.success("ACCEPTED") if limits.passed else style.failure("REJECTED")
        lines.append(f"Limits ({limits.name}): {word} - {limits.summary()} (findings/tolerated). {limits_sentence(limits)}")
    return "\n".join(lines) + "\n"
