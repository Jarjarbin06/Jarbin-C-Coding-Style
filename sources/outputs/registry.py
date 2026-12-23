import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePath

from sources.constants import LEVEL_NORMAL
from sources.enums import GroupBy, ReportFormat
from sources.errors.usage import UsageError
from sources.outputs.checkstyle.renderer import render_checkstyle
from sources.outputs.codeclimate.renderer import render_codeclimate
from sources.outputs.github.renderer import render_github
from sources.outputs.html.renderer import render_html, write_html
from sources.outputs.review.renderer import render_review
from sources.outputs.json.renderer import render_json, write_json
from sources.outputs.jsonl.renderer import render_jsonl, write_jsonl
from sources.outputs.junit.renderer import render_junit
from sources.outputs.markdown.renderer import render_markdown
from sources.outputs.report import ReportView
from sources.outputs.sarif.renderer import render_sarif, write_sarif
from sources.outputs.terminal.renderer import TextOptions, render_text
from sources.outputs.terminal.style import Style


# Report format inferred from the extension of a `--report` path (plan 02, section 4.1).
FORMAT_BY_EXTENSION: dict[str, ReportFormat] = {
    ".txt": ReportFormat.TEXT,
    ".json": ReportFormat.JSON,
    ".xml": ReportFormat.JUNIT,
    ".sarif": ReportFormat.SARIF,
    ".html": ReportFormat.HTML,
    ".htm": ReportFormat.HTML,
    ".jsonl": ReportFormat.JSONL,
    ".md": ReportFormat.MARKDOWN,
}

# Separator between the format and the path in `--report [FORMAT:]PATH`.
FORMAT_SEPARATOR: str = ":"

# A `--report` prefix that looks like a format name (letters, digits, `-`): one that names no format is refused.
REPORT_PREFIX_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z][A-Za-z0-9-]*")


@dataclass(frozen=True, slots=True)
class RenderOptions:
    """
        Options shared by every machine renderer (plan 08, section 10).
        (dataclass)

        Attributes
        ----------
        include_timing : bool
            Whether wall-clock data is written (False under `--ci`).
        summary_only : bool
            Totals only, no individual findings.
        max_annotations : int | None
            Largest number of GitHub annotations, or None for all.
        group_by : GroupBy | None
            Blocks of a text report (`--group-by`), or None for the project config (`[jccs] group_by`).
        top : int | None
            Largest groups kept in a text report (`--top`), or None for all.
    """

    include_timing: bool
    summary_only: bool
    max_annotations: int | None = None
    group_by: GroupBy | None = None
    top: int | None = None


@dataclass(frozen=True, slots=True)
class ReportTarget:
    """
        One `--report` artifact.
        (dataclass)

        Attributes
        ----------
        format : ReportFormat
            Format of the artifact.
        path : str
            Destination as typed ("-" for stdout).
    """

    format: ReportFormat
    path: str


# Renderer of each format (pure functions: view and options in, text out).
RENDERERS: dict[ReportFormat, Callable[[ReportView, RenderOptions], str]] = {
    ReportFormat.TEXT: lambda view, options: render_text(view, TextOptions(
        LEVEL_NORMAL, False, options.summary_only, Style(False), options.group_by or GroupBy(view.report.config.group_by), options.top,
    )),
    ReportFormat.JSON: lambda view, options: render_json(view, include_timing=options.include_timing, summary_only=options.summary_only),
    ReportFormat.JUNIT: lambda view, options: render_junit(view, summary_only=options.summary_only),
    ReportFormat.SARIF: lambda view, options: render_sarif(view, summary_only=options.summary_only),
    ReportFormat.GITHUB: lambda view, options: render_github(view, summary_only=options.summary_only, max_annotations=options.max_annotations),
    ReportFormat.HTML: lambda view, options: render_html(view, include_timing=options.include_timing, summary_only=options.summary_only),
    ReportFormat.CODECLIMATE: lambda view, options: render_codeclimate(view, summary_only=options.summary_only),
    ReportFormat.CHECKSTYLE: lambda view, options: render_checkstyle(view, summary_only=options.summary_only),
    ReportFormat.JSONL: lambda view, options: render_jsonl(view, include_timing=options.include_timing, summary_only=options.summary_only),
    ReportFormat.MARKDOWN: lambda view, options: render_markdown(view, summary_only=options.summary_only),
    ReportFormat.REVIEW: lambda view, options: render_review(view, summary_only=options.summary_only),
}


# Formats written piece by piece, one diagnostic at a time (plan 38, MEM-04); the others are rendered as one string.
STREAMERS: dict[ReportFormat, Callable[[ReportView, Callable[[str], None], RenderOptions], None]] = {
    ReportFormat.JSON: lambda view, write, options: write_json(view, write, include_timing=options.include_timing, summary_only=options.summary_only),
    ReportFormat.SARIF: lambda view, write, options: write_sarif(view, write, summary_only=options.summary_only),
    ReportFormat.JSONL: lambda view, write, options: write_jsonl(view, write, include_timing=options.include_timing, summary_only=options.summary_only),
    ReportFormat.HTML: lambda view, write, options: write_html(view, write, include_timing=options.include_timing, summary_only=options.summary_only),
}


def stream_report(view: ReportView, report_format: ReportFormat, options: RenderOptions, write: Callable[[str], None]) -> None:
    """
        Write a report in a machine format: piece by piece for the formats of `STREAMERS` (plan 38, MEM-04), as one
        string for the others. The text is the one of `render_report`.

        Parameters
        ----------
        view : ReportView
            The report.
        report_format : ReportFormat
            The format.
        options : RenderOptions
            Shared options.
        write : Callable[[str], None]
            Called with each piece of the text.

        Returns
        ----------
        None
            Nothing.
    """
    streamer = STREAMERS.get(report_format)
    if streamer is not None:
        streamer(view, write, options)
        return
    write(render_report(view, report_format, options))


def render_report(view: ReportView, report_format: ReportFormat, options: RenderOptions) -> str:
    """
        Render a report in a machine format (the coloured, grouped terminal view stays in the check handler).

        Parameters
        ----------
        view : ReportView
            The report.
        report_format : ReportFormat
            The format.
        options : RenderOptions
            Shared options.

        Returns
        ----------
        str
            The rendered report.
    """
    return RENDERERS[report_format](view, options)


def parse_report_target(raw: str) -> ReportTarget:
    """
        Parse a `--report [FORMAT:]PATH` value. A prefix of letters, digits and `-` must name a format (plan 37,
        HARDEN-13: `bogus:out.txt` is refused, `./bogus:out.txt` is a path); without a prefix the format comes from
        the extension.

        Parameters
        ----------
        raw : str
            The value as typed.

        Returns
        ----------
        ReportTarget
            Format and path.

        Raises
        ----------
        UsageError
            Empty path, or a format that cannot be inferred.
    """
    prefix, separator, rest = raw.partition(FORMAT_SEPARATOR)
    if separator and prefix.lower() in tuple(item.value for item in ReportFormat):
        if not rest:
            raise UsageError(f"Missing path in --report '{raw}'.", f"Write it as --report {prefix}:PATH.")
        return ReportTarget(ReportFormat(prefix.lower()), rest)
    if separator and REPORT_PREFIX_PATTERN.fullmatch(prefix):
        formats: str = ", ".join(item.value for item in ReportFormat)
        raise UsageError(f"Unknown report format '{prefix}' in --report '{raw}' (formats: {formats}).",
                         f"For a file whose name holds a colon, give its format first: --report <format>:{raw}.")
    report_format: ReportFormat | None = FORMAT_BY_EXTENSION.get(PurePath(raw).suffix.lower())
    if report_format is None:
        known: str = ", ".join(FORMAT_BY_EXTENSION)
        formats: str = ", ".join(item.value for item in ReportFormat)
        raise UsageError(
            f"Cannot infer the format of --report '{raw}' (known extensions: {known}).",
            f"Prefix the path with a format ({formats}), e.g. --report json:{raw}.",
        )
    return ReportTarget(report_format, raw)
