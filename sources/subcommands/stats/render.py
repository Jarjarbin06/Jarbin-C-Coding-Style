import json
from datetime import datetime, timezone
from typing import Any

from sources.constants import ASCII_STATS_BAR_CHARS, LOCAL_TIME_FORMAT, SEVERITY_RANK, STATS_BAR_CHARS, STATS_BAR_WIDTH, STATS_SCHEMA_VERSION, STORE_TIME_FORMAT
from sources.enums import SeverityLevel, StatsSection
from sources.insights.stats import ROOT_DIRECTORY, ProjectStats, SectionStats, StatsRow
from sources.outputs.terminal.layout import text_table
from sources.outputs.terminal.style import Style


# Title of each section.
SECTION_TITLES: dict[StatsSection, str] = {
    StatsSection.RULE: "Top rules",
    StatsSection.FILE: "Top files",
    StatsSection.CATEGORY: "Categories",
    StatsSection.DIRECTORY: "Directories",
    StatsSection.SEVERITY: "Severities",
}

# Sections whose rows have a density column.
DENSITY_SECTIONS: frozenset[StatsSection] = frozenset({StatsSection.FILE, StatsSection.DIRECTORY})

# Indent of the rows of a section.
INDENT: str = "  "

# Width of the labels of the Totals section.
TOTALS_LABEL_WIDTH: int = 17

# Width of the values of the Totals section, before their explanation.
TOTALS_VALUE_WIDTH: int = 10

# How the rows of the files at the project root are named in the Directories section.
ROOT_LABEL: str = "(root)"

# Singular and plural noun of the rows of each section, for the "without failing findings" line.
SECTION_NOUNS: dict[StatsSection, tuple[str, str]] = {
    StatsSection.RULE: ("rule", "rules"),
    StatsSection.FILE: ("file", "files"),
    StatsSection.CATEGORY: ("category", "categories"),
    StatsSection.DIRECTORY: ("folder", "folders"),
    StatsSection.SEVERITY: ("severity", "severities"),
}


def _density_text(value: float | None) -> str:
    """
        Density as printed: two decimals, "n/a" for a file or folder without lines of code (binary, empty).

        Parameters
        ----------
        value : float | None
            The density.

        Returns
        ----------
        str
            The text.
    """
    return "n/a" if value is None else f"{value:.2f}"


def _row_name(row: StatsRow, section: StatsSection) -> list[str]:
    """
        Name cells of a row: the rule code and its title for rules, "(root)" for the files at the project root,
        the name alone otherwise.

        Parameters
        ----------
        row : StatsRow
            The row.
        section : StatsSection
            Its section.

        Returns
        ----------
        list[str]
            The cells.
    """
    if section is StatsSection.RULE:
        return [row.name, row.title or row.rule_id or ""]
    if section is StatsSection.DIRECTORY and row.name == ROOT_DIRECTORY:
        return [ROOT_LABEL]
    return [row.name]


def _run_label(stats: ProjectStats) -> str:
    """
        Which run the statistics come from: its local start time and the JCCS version that recorded it.

        Parameters
        ----------
        stats : ProjectStats
            The statistics.

        Returns
        ----------
        str
            E.g. "last check 2026-12-04 14:02, jccs 2.2.0".
    """
    started: str = str(stats.run.get("started_at", ""))
    try:
        local: str = datetime.strptime(started, STORE_TIME_FORMAT).replace(tzinfo=timezone.utc).astimezone().strftime(LOCAL_TIME_FORMAT)
    except ValueError:
        local = started or "unknown time"
    return f"last check {local}, jccs {stats.run.get('version', '?')}"


def _labelled(style: Style, label: str, value: Any, note: str = "") -> str:
    """
        One line of the Totals block: label, value, then a dim explanation.

        Parameters
        ----------
        style : Style
            Styling.
        label : str
            Label.
        value : Any
            Value.
        note : str
            Explanation (already styled), or "".

        Returns
        ----------
        str
            The line.
    """
    text: str = f"{INDENT}{label:<{TOTALS_LABEL_WIDTH}}{str(value):<{TOTALS_VALUE_WIDTH}}  "
    return (text + note).rstrip() if note else text.rstrip()


def _header(stats: ProjectStats, style: Style) -> list[str]:
    """
        Title line, Totals (each with what it means), Density and Fixable; shown in every layout.

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            The lines.
    """
    severities: str = "  ".join(style.severity(f"{level.value} {stats.severities[level]}", level) for level in stats.severities)
    threshold: str = stats.fail_on.value
    lines: list[str] = [
        f"{style.bold('jccs stats')}  {stats.root}  ({_run_label(stats)})",
        "",
        style.bold("Totals"),
        _labelled(style, "files", stats.files),
        _labelled(style, "lines of code", stats.lines, style.dim("non-blank lines")),
        _labelled(style, "diagnostics", stats.diagnostics, severities),
        _labelled(style, "failing", stats.counted, style.dim(f"at or above {threshold}: these make jccs check fail")),
        _labelled(style, "to review", stats.review, style.dim("heuristic or manual checks: never fail, read them by hand")),
    ]
    if "score" in stats.run and "grade" in stats.run:
        lines.append(_labelled(style, "score", f"{stats.run['score']}/100 ({stats.run['grade']})", style.dim("of the recorded check, 100 is best")))
    density: str = _density_text(stats.density)
    fixable: str = f"{stats.fixable} of {stats.diagnostics} diagnostics have a safe fix"
    if stats.fixable:
        fixable += "; jccs check --fix applies them"
    lines.extend([
        "",
        f"{style.bold('Density')}{' ' * (TOTALS_LABEL_WIDTH + len(INDENT) - len('Density'))}{density:<{TOTALS_VALUE_WIDTH}}  "
        + style.dim("failing findings per 1000 lines of code (lower is better)"),
        f"{style.bold('Fixable')}{' ' * (TOTALS_LABEL_WIDTH + len(INDENT) - len('Fixable'))}{fixable}",
    ])
    return lines


def _severity_note(row: StatsRow, stats: ProjectStats) -> str:
    """
        Note of a Severities row below the failure threshold.

        Parameters
        ----------
        row : StatsRow
            The row.
        stats : ProjectStats
            The statistics.

        Returns
        ----------
        str
            "below <fail_on>: never fails", or "".
    """
    if SEVERITY_RANK[SeverityLevel(row.name)] < SEVERITY_RANK[stats.fail_on]:
        return f"below {stats.fail_on.value}: never fails"
    return ""


def _table(section: SectionStats, stats: ProjectStats, style: Style) -> list[str]:
    """
        Text table of a section: failing and all findings, and their density for files and folders.

        Parameters
        ----------
        section : SectionStats
            The section.
        stats : ProjectStats
            The statistics (failure threshold of the Severities notes).
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            The lines, title included.
    """
    names: int = 2 if section.section is StatsSection.RULE else 1
    headers: list[str] = [SECTION_TITLES[section.section]] + [""] * (names - 1) + ["failing", "all"]
    rows: list[list[str]] = [_row_name(row, section.section) + [str(row.counted), str(row.total)] for row in section.rows]
    if section.section in DENSITY_SECTIONS:
        headers.append("per kLOC")
        for cells, row in zip(rows, section.rows):
            cells.append(_density_text(row.density))
    right: frozenset[int] = frozenset(range(names, len(headers)))
    lines: list[str] = text_table(headers, [[INDENT + cells[0], *cells[1:]] for cells in rows], right)
    lines[0] = style.bold(lines[0])
    if section.section is StatsSection.SEVERITY:
        lines = [lines[0]] + [
            f"{line}  {style.dim(_severity_note(row, stats))}".rstrip() for line, row in zip(lines[1:], section.rows)
        ]
    return lines


def _bars(section: SectionStats, stats: ProjectStats, style: Style, width: int, ascii_only: bool) -> list[str]:
    """
        Horizontal bars of a section (`--graph`): one per row, the failing part then the rest of the total, scaled
        on the largest total of the section.

        Parameters
        ----------
        section : SectionStats
            The section.
        stats : ProjectStats
            The statistics (failure threshold of the Severities notes).
        style : Style
            Styling (the failing part of a severity row takes its severity colour).
        width : int
            Terminal width.
        ascii_only : bool
            Whether to draw with ASCII characters.

        Returns
        ----------
        list[str]
            The lines, title included.
    """
    full, rest = ASCII_STATS_BAR_CHARS if ascii_only else STATS_BAR_CHARS
    labels: list[str] = ["  ".join(_row_name(row, section.section)).rstrip() for row in section.rows]
    label_width: int = max((len(label) for label in labels), default=0)
    numbers: list[str] = [f"{row.counted} of {row.total}" for row in section.rows]
    number_width: int = max((len(text) for text in numbers), default=0)
    bar_width: int = max(min(STATS_BAR_WIDTH, width - len(INDENT) - label_width - number_width - 4), 10)
    largest: int = max((row.total for row in section.rows), default=0)
    lines: list[str] = [style.bold(SECTION_TITLES[section.section])]
    for label, number, row in zip(labels, numbers, section.rows):
        total_cells: int = round(row.total * bar_width / largest) if largest else 0
        counted_cells: int = round(row.counted * bar_width / largest) if largest else 0
        if row.total and not total_cells:
            total_cells = 1
        if row.counted and not counted_cells:
            counted_cells = 1
        counted_part: str = full * counted_cells
        if section.section is StatsSection.SEVERITY:
            counted_part = style.severity(counted_part, SeverityLevel(row.name))
        bar: str = counted_part + rest * (total_cells - counted_cells)
        padding: str = " " * (bar_width - total_cells)
        extra: str = ""
        if section.section in DENSITY_SECTIONS:
            extra = f"  {_density_text(row.density)} per kLOC"
        elif section.section is StatsSection.SEVERITY and _severity_note(row, stats):
            extra = "  " + style.dim(_severity_note(row, stats))
        lines.append(f"{INDENT}{label:<{label_width}}  {bar}{padding}  {number:>{number_width}}{extra}".rstrip())
    return lines


def _left_out(section: SectionStats) -> list[str]:
    """
        Lines that say which rows a section left out: by `--top`, and rows without failing findings.

        Parameters
        ----------
        section : SectionStats
            The section.

        Returns
        ----------
        list[str]
            The lines (empty when nothing was left out).
    """
    lines: list[str] = []
    if section.dropped:
        lines.append(f"{INDENT}... {section.dropped} more (--top)")
    if section.clean:
        noun: str = SECTION_NOUNS[section.section][0 if section.clean == 1 else 1]
        lines.append(f"{INDENT}... {section.clean} {noun} without failing findings (--all-rows)")
    return lines


def _next_steps(stats: ProjectStats, style: Style) -> list[str]:
    """
        Commands worth running after reading the statistics.

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            The `Next` block.
    """
    steps: list[tuple[str, str]] = []
    if stats.top_rule:
        steps.append((f"jccs explain {stats.top_rule}", "why the rule with most failing findings exists and how to fix it"))
    if stats.top_file:
        steps.append((f"jccs check {stats.top_file}", "the findings of the file with most failing findings"))
    if stats.fixable:
        steps.append(("jccs check --fix", f"apply the {stats.fixable} safe fix{'es' if stats.fixable != 1 else ''}"))
    steps.append(("jccs history --graph", "how these numbers changed over time"))
    width: int = max(len(command) for command, _ in steps)
    return [style.bold("Next"), *(f"{INDENT}{command:<{width}}  {style.dim(why)}" for command, why in steps)]


def render_stats(stats: ProjectStats, style: Style, *, graph: bool, width: int, ascii_only: bool) -> str:
    """
        Text output of `jccs stats` (plan 13, section 8.2): totals with what they mean, each section as a table (or
        bars with `--graph`), then the next commands to run.

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        style : Style
            Styling.
        graph : bool
            Whether sections are drawn as bars.
        width : int
            Terminal width (bars).
        ascii_only : bool
            Whether bars use ASCII characters.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    lines: list[str] = _header(stats, style)
    if graph and stats.sections:
        full, rest = ASCII_STATS_BAR_CHARS if ascii_only else STATS_BAR_CHARS
        lines.extend(["", style.dim(f"Bars: {full} failing  {rest} not failing, scaled on the largest row of each section")])
    for section in stats.sections:
        lines.append("")
        if not section.rows:
            lines.extend([style.bold(SECTION_TITLES[section.section]), f"{INDENT}none", *_left_out(section)])
            continue
        lines.extend(_bars(section, stats, style, width, ascii_only) if graph else _table(section, stats, style))
        lines.extend(_left_out(section))
    lines.extend(["", *_next_steps(stats, style)])
    return "\n".join(lines) + "\n"


def stats_payload(stats: ProjectStats, project_id: str) -> dict[str, Any]:
    """
        JSON object of `jccs stats --json` (plan 13, section 8.3).

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        project_id : str
            Project ID (as in the history).

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    def row(item: StatsRow, section: StatsSection) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": item.name}
        if section is StatsSection.RULE:
            payload["rule_id"] = item.rule_id
            payload["title"] = item.title
        payload.update({"counted": item.counted, "total": item.total})
        if section in DENSITY_SECTIONS:
            payload["density"] = item.density
        return payload

    return {
        "schema_version": STATS_SCHEMA_VERSION,
        "project": {"id": project_id, "root": stats.root},
        "source": "last",
        "run": stats.run,
        "fail_on": stats.fail_on.value,
        "totals": {
            "files": stats.files, "lines": stats.lines, "diagnostics": stats.diagnostics, "counted": stats.counted,
            "review": stats.review, **{level.value: count for level, count in stats.severities.items()},
        },
        "density": stats.density,
        "fixable": {"count": stats.fixable, "share": round(stats.fixable_share, 4)},
        "sections": {section.section.value: [row(item, section.section) for item in section.rows] for section in stats.sections},
        "truncated": {section.section.value: section.dropped for section in stats.sections},
    }


def render_stats_json(stats: ProjectStats, project_id: str) -> str:
    """
        `jccs stats --json`.

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        project_id : str
            Project ID.

        Returns
        ----------
        str
            The JSON text, ending with a newline.
    """
    return json.dumps(stats_payload(stats, project_id), indent=2) + "\n"
