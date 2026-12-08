from pathlib import Path

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root
from sources.enums import ExitCode, SeverityLevel, StatsSection
from sources.errors.environment import HistoryStoreError
from sources.insights.snapshot import Snapshot, read_snapshot
from sources.insights.stats import ProjectStats, build_stats
from sources.insights.store import global_directory, project_id
from sources.outputs.terminal.layout import ascii_only, terminal_width
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.subcommands.stats.render import render_stats, render_stats_json


# Hint of a project without a recorded full check.
NO_SNAPSHOT_HINT: str = "Run 'jccs check' on the whole project first (runs with --no-history, --ci or paths are not kept)."


def run_stats(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs stats`: statistics of the last full `check` run of the project (plan 13, section 8). It never analyses
        files: it reads the snapshot `check` keeps in the global directory, read-only; it never fails on findings.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        HistoryStoreError
            No global directory, no recorded full check for the project, or an unreadable snapshot.
    """
    flags: CommandArguments = arguments.command
    start: Path = services.cwd / Path(flags["root"].value)
    root: Path = find_project_root(start).resolve() if start.is_dir() else start.resolve()
    directory: Path | None = global_directory(services.env)
    if directory is None:
        raise HistoryStoreError("stats reads the recorded checks, and neither HOME nor JCCS_GLOBAL_DIR is set.", "Set JCCS_GLOBAL_DIR to an absolute path.")
    snapshot: Snapshot | None = read_snapshot(directory, project_id(root))
    if snapshot is None:
        raise HistoryStoreError(f"No recorded check for '{root}'.", NO_SNAPSHOT_HINT)
    sections: tuple[StatsSection, ...] = tuple(StatsSection(value) for value in flags["by"].value) or tuple(StatsSection)
    stats: ProjectStats = build_stats(
        snapshot,
        sections=sections,
        top=flags["top"].value,
        min_severity=SeverityLevel(flags["min_severity"].value),
        fail_on=SeverityLevel(flags["fail_on"].value) if flags["fail_on"].is_called else None,
        failing_only=not flags["all_rows"].is_called and not flags["json"].is_called,
    )
    if flags["json"].is_called:
        services.stdout.write(render_stats_json(stats, snapshot.project_id))
        return ExitCode.OK
    style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    services.stdout.write(render_stats(stats, style, graph=flags["graph"].is_called, width=terminal_width(services), ascii_only=ascii_only(services.stdout)))
    return ExitCode.OK
