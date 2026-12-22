import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sources.constants import PROGRAM_VERSION, STATUS_FILE_NAME, STORE_TIME_FORMAT
from sources.engine.api import CheckReport, analysis_settings, checked_of
from sources.engine.incremental import PlanSigner
from sources.enums import ExitCode, RunScope, RunState, SeverityLevel
from sources.insights.score import Score
from sources.insights.store import RunRecord
from sources.utils.git import git_run


# Value written for a field that does not apply (counts and score of an error).
MISSING_FIELD: str = "-"

# Run state written for each exit code of a run; any other code is an error.
STATE_BY_EXIT_CODE: dict[ExitCode, RunState] = {ExitCode.OK: RunState.PASS, ExitCode.FINDINGS: RunState.FAIL}


@dataclass(frozen=True, slots=True)
class RunStatus:
    """
        Summary of the last run of a project, one line of `.JCCS/status` (plan 14, section 5.1).
        (dataclass)

        Attributes
        ----------
        state : RunState
            pass, fail or error.
        counted : int | None
            Counted findings (None for an error).
        review : int | None
            Review items (None for an error).
        score : int | None
            Score from 0 to 100 (None for an error).
        epoch : int
            Unix time of the end of the run, in seconds.
        scope : RunScope
            Full or partial run.
    """

    state: RunState
    counted: int | None
    review: int | None
    score: int | None
    epoch: int
    scope: RunScope


def state_of(exit_code: ExitCode) -> RunState:
    """
        Run state of an exit code: OK is pass, FINDINGS is fail, anything else is an error.

        Parameters
        ----------
        exit_code : ExitCode
            Exit code of the run, before --exit-zero.

        Returns
        ----------
        RunState
            The state.
    """
    return STATE_BY_EXIT_CODE.get(exit_code, RunState.ERROR)


def _field(value: int | None) -> str:
    """
        Text of an optional number field.

        Parameters
        ----------
        value : int | None
            The value.

        Returns
        ----------
        str
            The number, or MISSING_FIELD.
    """
    return MISSING_FIELD if value is None else str(value)


def format_status(status: RunStatus) -> str:
    """
        The status line: `<state> <counted> <review> <score> <epoch> <scope>` and a line feed. An error writes
        MISSING_FIELD for the counts and the score.

        Parameters
        ----------
        status : RunStatus
            The status.

        Returns
        ----------
        str
            The line.
    """
    error: bool = status.state is RunState.ERROR
    fields: list[str] = [
        status.state.value,
        _field(None if error else status.counted),
        _field(None if error else status.review),
        _field(None if error else status.score),
        str(status.epoch),
        status.scope.value,
    ]
    return " ".join(fields) + "\n"


def write_status(directory: Path, status: RunStatus) -> bool:
    """
        Replace `<directory>/status` atomically. The JCCS directory is never created here: a project without one
        gets no status. A failure is ignored by the caller (the status only feeds the shell prompt).

        Parameters
        ----------
        directory : Path
            JCCS directory of the project (`<root>/.JCCS`).
        status : RunStatus
            The status to write.

        Returns
        ----------
        bool
            True when the file was written.
    """
    if not directory.is_dir():
        return False
    temporary: str | None = None
    try:
        descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=f".{STATUS_FILE_NAME}.", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            stream.write(format_status(status))
        os.replace(temporary, directory / STATUS_FILE_NAME)
        return True
    except OSError:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return False


# Longest time given to git to read the branch and the commit of a recorded run (plan 13, section 4.7).
GIT_METADATA_TIMEOUT: float = 1.0

# Value of the git fields when the branch or the commit is unknown.
UNKNOWN_GIT_FIELD: str = "-"

# Number of hexadecimal characters of a selection signature.
SELECTION_SIGNATURE_LENGTH: int = 16


def utc_timestamp(epoch: float) -> str:
    """
        UTC ISO 8601 text of a time, second precision, with Z (`2026-12-04T13:02:11Z`).

        Parameters
        ----------
        epoch : float
            Unix time.

        Returns
        ----------
        str
            The text.
    """
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime(STORE_TIME_FORMAT)


def git_metadata(root: Path) -> tuple[str, str]:
    """
        Branch and full commit hash of a project, from one `git rev-parse HEAD --abbrev-ref HEAD` (commit first: the
        `--abbrev-ref` mode applies to the arguments after it; detached head: branch "HEAD"). Never fails: without git, outside a work tree, on timeout or error, both are "-".

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        tuple[str, str]
            (branch, commit).
    """
    try:
        completed: subprocess.CompletedProcess[bytes] = git_run(root, "rev-parse", "HEAD", "--abbrev-ref", "HEAD", timeout=GIT_METADATA_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN_GIT_FIELD, UNKNOWN_GIT_FIELD
    lines: list[str] = completed.stdout.decode("utf-8", "replace").split()
    if completed.returncode != 0 or len(lines) != 2:
        return UNKNOWN_GIT_FIELD, UNKNOWN_GIT_FIELD
    return lines[1], lines[0]


def selection_signature(report: CheckReport, only: Iterable[str], include: Iterable[str], exclude: Iterable[str]) -> str:
    """
        Signature of what a run analysed: the rule selection, the include and exclude globs, the path overrides of the
        config and the digest of the active plan (plan 13, section 4.3). Two runs with the same signature ran the same
        rules with the same settings on the same file selection.

        Parameters
        ----------
        report : CheckReport
            The report (plan and config).
        only : Iterable[str]
            `--only` selectors.
        include : Iterable[str]
            Include globs (config and flag).
        exclude : Iterable[str]
            Exclude globs (config and flag).

        Returns
        ----------
        str
            The first SELECTION_SIGNATURE_LENGTH hexadecimal characters of a SHA-256.
    """
    content: dict[str, object] = {
        "only": sorted(only),
        "include": sorted(include),
        "exclude": sorted(exclude),
        "overrides": [[item.glob, list(item.enable), list(item.disable)] for item in report.config.overrides],
        "plan": PlanSigner(report.plan, analysis_settings(report.config, checked_of(report))).plan_digest(),
    }
    text: str = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:SELECTION_SIGNATURE_LENGTH]


def run_rulesets(report: CheckReport) -> dict[str, str]:
    """
        Qualified set of each checked language of a run, as the history and the snapshot record it (plan 22,
        section 9).

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        dict[str, str]
            `{language: qualified set}`, sorted by language (empty for a plan built by hand).
    """
    selection = report.plan.rulesets
    if selection is None:
        return {}
    checked: tuple[str, ...] | None = checked_of(report)
    return {language: qualified for language, qualified in sorted(selection.sets.items()) if checked is None or language in checked}


def run_addons(report: CheckReport) -> dict[str, str]:
    """
        Version of each enabled addon of a run, as the history and the snapshot record it (plan 18, section 10.5).

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        dict[str, str]
            `{name: version}` in load order (empty for a vanilla run).
    """
    return dict(report.addons.versions)


def build_run(report: CheckReport, score: Score, *, scope: RunScope, hidden: int, started: float, duration_ms: int, selection: str) -> RunRecord:
    """
        The history row of a check run (plan 13, section 3.1). The severity columns count every unsuppressed
        diagnostic, counted or not, before --min-severity; `suppressed` counts the others (plan 25); `rules` splits the
        severity columns by rule (plan 36, POLISH-10); no message nor source text is kept.

        Parameters
        ----------
        report : CheckReport
            The report, before the display filters.
        score : Score
            Its score.
        scope : RunScope
            Full or partial run.
        hidden : int
            Diagnostics hidden by --min-severity.
        started : float
            Unix time of the start of the run.
        duration_ms : int
            Duration of the run.
        selection : str
            Selection signature.

        Returns
        ----------
        RunRecord
            The row.
    """
    by_severity: dict[SeverityLevel, int] = {level: 0 for level in SeverityLevel}
    by_rule: dict[str, int] = {}
    for diagnostic in report.result.diagnostics:
        by_severity[diagnostic.severity] += 1
        by_rule[diagnostic.rule_id] = by_rule.get(diagnostic.rule_id, 0) + 1
    branch, commit = git_metadata(report.root)
    return RunRecord(
        started_at=utc_timestamp(started),
        version=PROGRAM_VERSION,
        scope=scope.value,
        files=len(report.result.files_analyzed),
        lines=score.lines,
        counted=report.outcome.counted,
        review=sum(1 for diagnostic in report.result.diagnostics if diagnostic.review),
        fatal=by_severity[SeverityLevel.FATAL],
        major=by_severity[SeverityLevel.MAJOR],
        minor=by_severity[SeverityLevel.MINOR],
        info=by_severity[SeverityLevel.INFO],
        hidden=hidden,
        score=score.value,
        grade=score.grade,
        exit_code=int(report.exit_code),
        fail_on=report.fail_on.value,
        strict=int(report.strict_heuristics),
        duration_ms=duration_ms,
        git_branch=branch,
        git_commit=commit,
        selection=selection,
        rulesets=json.dumps(run_rulesets(report), sort_keys=True, separators=(",", ":")),
        addons=json.dumps(run_addons(report), sort_keys=True, separators=(",", ":")),
        suppressed=len(report.result.suppressed),
        rules=json.dumps(by_rule, sort_keys=True, separators=(",", ":")),
    )
