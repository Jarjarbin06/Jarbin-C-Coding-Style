import json
from pathlib import Path

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root
from sources.constants import MAXIMUM_SCORE, NO_SNAPSHOT_HINT
from sources.enums import ExitCode
from sources.errors.environment import HistoryStoreError
from sources.errors.usage import UsageError
from sources.insights.badge import render_badge, shields_payload
from sources.insights.score import Score, local_day, other_rulesets, score_payload, trend_reference
from sources.insights.snapshot import Snapshot, describe_run, read_snapshot, snapshot_score
from sources.insights.store import StoredRun, global_directory, project_id
from sources.outputs.terminal.style import Style
from sources.services import Services


# Width of the labels of the text output.
SCORE_LABEL_WIDTH: int = 9

# Trend note when the earlier runs used other rulesets (plan 22, section 9).
OTHER_RULESETS_NOTE: str = "not compared: the earlier runs used other rulesets"

def render_score(score: Score, snapshot: Snapshot, strict: bool, reference: StoredRun | None, style: Style, other_sets: bool = False) -> str:
    """
        Text output of `jccs score`: the score and grade, how it is computed, what counted, and the trend.

        Parameters
        ----------
        score : Score
            The score.
        snapshot : Snapshot
            The scored snapshot.
        strict : bool
            Whether `--strict` was given.
        reference : StoredRun | None
            Trend reference.
        style : Style
            Styling.
        other_sets : bool
            Whether there is no reference because the earlier runs used other rulesets (a note replaces the trend).

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    counts: str = f"fatal {score.counts.fatal}  major {score.counts.major}  minor {score.counts.minor}"
    if strict:
        counts += f"  review {score.counts.review}"
    rows: list[tuple[str, str, str]] = [
        ("Score", f"{score.value}/{MAXIMUM_SCORE} ({score.grade})", "100 is best; A from 90, B 80, C 70, D 60, E 50, F below"),
        ("Density", f"{float(score.density):.1f} per kLOC", "weighted failing findings: fatal 10, major 3, minor 1" + (", review 0.5" if strict else "")),
        ("Counted", counts, "strict: every severity and review items count" if strict else f"failing findings (fail on {snapshot.run.get('fail_on', '?')})"),
        ("Lines", str(score.lines), "non-blank lines of code"),
    ]
    if reference is not None:
        delta: int = score.value - reference.record.score
        rows.append(("Trend", f"{'+' if delta >= 0 else ''}{delta} since {local_day(reference.record.started_at)}", f"score then: {reference.record.score}"))
    elif other_sets:
        rows.append(("Trend", "-", OTHER_RULESETS_NOTE))
    width: int = max(len(value) for _, value, _ in rows)
    lines: list[str] = [f"{style.bold('jccs score')}  {snapshot.root}  ({describe_run(snapshot.run)})", ""]
    for index, (label, value, note) in enumerate(rows):
        padded: str = f"{value:<{width}}"
        shown: str = style.bold(padded) if index == 0 else padded
        lines.append(f"{style.bold(label)}{' ' * (SCORE_LABEL_WIDTH - len(label))}{shown}  {style.dim(note)}".rstrip())
    return "\n".join(lines) + "\n"


def run_score(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs score`: score of the last full `check` run of the project (plan 13, section 7). It never analyses
        files: it reads the snapshot `check` keeps in the global directory; it writes only the `--badge` file.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, or FINDINGS when the score is below `--fail-under`.

        Raises
        ----------
        UsageError
            `--fail-under` above 100.
        HistoryStoreError
            No global directory, no recorded full check for the project, or an unreadable snapshot.
        ProjectEnvironmentError
            The badge cannot be written (after the score is printed).
    """
    flags: CommandArguments = arguments.command
    fail_under: int | None = int(flags["fail_under"].value) if flags["fail_under"].is_called else None
    if fail_under is not None and fail_under > MAXIMUM_SCORE:
        raise UsageError(f"--fail-under must be between 0 and {MAXIMUM_SCORE} (got {fail_under}).")
    start: Path = services.cwd / Path(flags["root"].value)
    root: Path = find_project_root(start).resolve() if start.is_dir() else start.resolve()
    directory: Path | None = global_directory(services.env)
    if directory is None:
        raise HistoryStoreError("score reads the recorded checks, and neither HOME nor JCCS_GLOBAL_DIR is set.", "Set JCCS_GLOBAL_DIR to an absolute path.")
    project: str = project_id(root)
    snapshot: Snapshot | None = read_snapshot(directory, project)
    if snapshot is None:
        raise HistoryStoreError(f"No recorded check for '{root}'.", NO_SNAPSHOT_HINT)
    strict: bool = flags["strict"].is_called
    score: Score = snapshot_score(snapshot, strict)
    reference: StoredRun | None = None if strict else trend_reference(directory, project, snapshot)
    if flags["shields"].is_called:
        services.stdout.write(json.dumps(shields_payload(score.value, score.grade)) + "\n")
    elif flags["json"].is_called:
        services.stdout.write(json.dumps(score_payload(score, snapshot, strict, reference, fail_under), indent=2) + "\n")
    else:
        style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
        other_sets: bool = reference is None and not strict and other_rulesets(directory, project, snapshot)
        services.stdout.write(render_score(score, snapshot, strict, reference, style, other_sets))
    if flags["badge"].is_called:
        from sources.outputs.report import write_atomically

        services.stdout.flush()
        write_atomically(services.cwd / Path(flags["badge"].value), render_badge(score.value, score.grade))
    return ExitCode.FINDINGS if fail_under is not None and score.value < fail_under else ExitCode.OK
