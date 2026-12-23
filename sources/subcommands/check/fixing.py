import dataclasses
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sources.constants import FIX_REJECTED_CODE
from sources.diagnostics.fingerprint import assign_fingerprints
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.api import CheckReport, FixRecord, remember_run
from sources.engine.outcome import describe_outcome
from sources.engine.progress import CheckProgress
from sources.engine.runner import RunResult
from sources.enums import FixApplicability, SeverityLevel
from sources.fixers.diff import project_diff
from sources.fixers.engine import FileFixResult, FixOptions, FixOutcome, analysis_of, diagnostic_lines, fix_project
from sources.fixers.interactive import InteractiveOutcome, fix_project_interactive
from sources.fixers.journal import JournalFile, create_journal
from sources.fixers.writer import inside, replace_file
from sources.utils.git import git_run


# Longest time given to git to report the state of the working tree, in seconds.
GIT_TIMEOUT: float = 10.0


@dataclass(frozen=True, slots=True)
class FixRun:
    """
        What `check --fix` (or `--fix --diff`) did.
        (dataclass)

        Attributes
        ----------
        report : CheckReport
            Report to render: the state after fixing, or the original report with `--diff`.
        outcome : FixOutcome
            Result of the fix engine.
        diff : str | None
            Unified diff (`--diff` only).
        journal_id : str | None
            Journal written before rewriting files.
        written : tuple[str, ...]
            Files rewritten.
        failed : tuple[tuple[str, str], ...]
            Files that could not be rewritten, with the reason.
        interrupted : bool
            Whether Ctrl-C stopped an interactive session (the files finished before are written).
    """

    report: CheckReport
    outcome: FixOutcome
    diff: str | None
    journal_id: str | None
    written: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]
    interrupted: bool = False


def dirty_files(root: Path, paths: list[str]) -> list[str]:
    """
        Files with uncommitted changes in git (plan 07, section 7: warn, but proceed).

        Parameters
        ----------
        root : Path
            Project root.
        paths : list[str]
            Files about to be rewritten.

        Returns
        ----------
        list[str]
            The dirty ones (empty outside a git work tree).
    """
    if not paths:
        return []
    try:
        completed: subprocess.CompletedProcess[bytes] = git_run(root, "status", "--porcelain", "-z", "--", *paths, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if completed.returncode != 0:
        return []
    entries: list[str] = [entry for entry in completed.stdout.decode("utf-8", "surrogateescape").split("\0") if entry]
    return sorted({entry[3:] for entry in entries if len(entry) > 3} & set(paths))


def journal_files(outcome: FixOutcome) -> list[JournalFile]:
    """
        Journal entries of the files a fixing run changed (plan 07, section 9), each with the rules of the fixes that
        changed it: its own fixes, and the multi-file fixes of other files that edit it too (plan 28, C6; they are
        journalled, and rolled back, with the run).

        Parameters
        ----------
        outcome : FixOutcome
            Result of the fix engine.

        Returns
        ----------
        list[JournalFile]
            One entry per changed file.
    """
    rules: dict[str, list[str]] = {}
    for file in outcome.files:
        for fix in file.applied:
            for path in fix.paths:
                rules.setdefault(path, []).append(fix.rule_id)
    return [JournalFile(file.path, file.original, file.fixed, tuple(rules.get(file.path, ()))) for file in outcome.files if file.changed]


def journal_groups(outcome: FixOutcome) -> list[tuple[str, ...]]:
    """
        Files of each multi-file fix a fixing run applied (plan 28, C6): the journal restores each group all or none.

        Parameters
        ----------
        outcome : FixOutcome
            Result of the fix engine.

        Returns
        ----------
        list[tuple[str, ...]]
            The paths of each multi-file fix.
    """
    return [fix.paths for file in outcome.files for fix in file.applied if fix.multi_file]


def _rejected(file: FileFixResult) -> list[Diagnostic]:
    """
        `jccs/fix-rejected` diagnostics of the fixes the verification refused.

        Parameters
        ----------
        file : FileFixResult
            Fixes of one file.

        Returns
        ----------
        list[Diagnostic]
            One info diagnostic per rejected fix.
    """
    diagnostics: list[Diagnostic] = []
    for rejected in file.rejected:
        origin: Diagnostic = rejected.fix.diagnostic
        diagnostics.append(Diagnostic(
            rule_id=FIX_REJECTED_CODE,
            check_id=None,
            code=FIX_REJECTED_CODE,
            severity=SeverityLevel.INFO,
            message=f"fix '{rejected.fix.kind}' for {origin.display_code} not applied: {rejected.reason}",
            location=Location(origin.location.path, origin.location.line, origin.location.column),
        ))
    return diagnostics


def _records(files: list[FileFixResult], codes: dict[str, str]) -> tuple[FixRecord, ...]:
    """
        Records of the applied fixes, each with the files it changed that were rewritten (`FixRecord.paths`).

        Parameters
        ----------
        files : list[FileFixResult]
            Files actually rewritten.
        codes : dict[str, str]
            Display code by rule ID.

        Returns
        ----------
        tuple[FixRecord, ...]
            The records, sorted by path, line and rule.
    """
    written: frozenset[str] = frozenset(file.path for file in files)
    records: list[FixRecord] = [
        FixRecord(file.path, fix.rule_id, fix.check_id, codes.get(fix.rule_id, fix.diagnostic.code), fix.kind, fix.diagnostic.location.line, fix.applicability.value,
                  tuple(path for path in fix.paths if path in written))
        for file in files for fix in file.applied
    ]
    return tuple(sorted(records, key=lambda record: (record.path, record.line, record.rule_id, record.check_id or "", record.kind)))


def _unexplained(outcome: FixOutcome, failed: set[str], levels: frozenset[FixApplicability],
                 eligible: Callable[[Diagnostic], bool]) -> list[Diagnostic]:
    """
        `jccs/fix-rejected` diagnostics of the findings left after fixing that claim a fix of an applied level and
        have no rejected fix to explain why (plan 37, HARDEN-04: the fixer found no edit it could prove, as for a
        comment between `}` and `else`).

        Parameters
        ----------
        outcome : FixOutcome
            Result of the fix engine.
        failed : set[str]
            Files that could not be rewritten (left out).
        levels : frozenset[FixApplicability]
            Applicability levels the run applied.
        eligible : Callable[[Diagnostic], bool]
            Whether the run could fix a diagnostic (`--changed-lines` limits it).

        Returns
        ----------
        list[Diagnostic]
            One info diagnostic per unexplained finding.
    """
    explained: set[tuple[str, int, str]] = {(rejected.fix.diagnostic.location.path, rejected.fix.diagnostic.location.line, rejected.fix.diagnostic.rule_id)
                                            for file in outcome.files for rejected in file.rejected}
    found: list[Diagnostic] = []
    for item in outcome.result.diagnostics:
        location = item.location
        if item.fix not in levels or location.path in failed or not eligible(item):
            continue
        if (location.path, location.line, item.rule_id) in explained:
            continue
        found.append(Diagnostic(
            rule_id=FIX_REJECTED_CODE, check_id=None, code=FIX_REJECTED_CODE, severity=SeverityLevel.INFO,
            message=f"fix for {item.display_code} not applied: no {item.fix.value} edit could be proved here",
            location=Location(location.path, location.line, location.column),
        ))
    return found


def _fixed_report(report: CheckReport, outcome: FixOutcome, failed: set[str], levels: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE}),
                  eligible: Callable[[Diagnostic], bool] = lambda item: True) -> CheckReport:
    """
        Report of the state after fixing: remaining diagnostics (the original ones for files that could not be
        rewritten), rejected fixes as info diagnostics, outcome recomputed, applied fixes listed.

        Parameters
        ----------
        report : CheckReport
            Report before fixing.
        outcome : FixOutcome
            Result of the fix engine.
        failed : set[str]
            Files that could not be rewritten.
        levels : frozenset[FixApplicability]
            Applicability levels the run applied (`_unexplained`).
        eligible : Callable[[Diagnostic], bool]
            Whether the run could fix a diagnostic (`_unexplained`).

        Returns
        ----------
        CheckReport
            The new report.
    """
    kept: list[Diagnostic] = [item for item in outcome.result.diagnostics if item.location.path not in failed]
    kept.extend(item for item in report.result.diagnostics if item.location.path in failed)
    written: list[FileFixResult] = [file for file in outcome.files if file.path not in failed]
    for file in outcome.files:
        kept.extend(_rejected(file))
    kept.extend(_unexplained(outcome, failed, levels, eligible))
    project = outcome.project

    def line_text(path: str, number: int) -> str:
        source = project.files.get(path)
        return source.line(number).text if source is not None and 1 <= number <= len(source.lines) else ""

    diagnostics: tuple[Diagnostic, ...] = assign_fingerprints(sorted(kept, key=Diagnostic.sort_key), line_text)
    result: RunResult = dataclasses.replace(outcome.result, diagnostics=diagnostics)
    codes: dict[str, str] = {rule.id: rule.code for rule in report.catalog.rules.values()}
    return dataclasses.replace(
        report,
        project=project,
        result=result,
        outcome=describe_outcome(diagnostics, fail_on=report.fail_on, max_errors=report.max_errors, strict_heuristics=report.strict_heuristics, limits=report.config.limits),
        fixing=True,
        fixes=_records(written, codes),
    )


def run_fixes(report: CheckReport, *, diff_only: bool, backup: bool, project_directory: Path,
              ask: Callable[..., str] | None = None, unsafe: bool = False, progress: Callable[[CheckProgress], None] | None = None,
              changed_lines: Mapping[str, frozenset[int] | None] | None = None) -> FixRun:
    """
        `check --fix`: fix the analysed files in memory, then either return the diff (`--diff`, nothing is
        written, no journal) or save a journal and rewrite the changed files atomically (plan 07, sections 4, 8
        and 9). A file that cannot be written does not stop the others. The fix engine verifies with fresh units and
        never reads the result cache of the disk (its passes keep one in memory, plan 30); its final analysis is then
        stored in the result cache of the run, so the next `check` reuses it (plan 09, section 6).

        Parameters
        ----------
        report : CheckReport
            Report of the analysis.
        diff_only : bool
            `--diff`: compute the diff only.
        backup : bool
            Whether a journal is written before rewriting files (`--no-backup` turns it off).
        project_directory : Path
            The .JCCS directory of the project.
        ask : Callable[..., str] | None
            `--interactive`: asks before each fix (plan 07, section 12; a multi-file fix also passes its other files,
            `fix_project_interactive`), or None to apply every safe fix.
        unsafe : bool
            `--unsafe-fixes`: apply the unsafe fixes too (verified by the structure check of the language, not the
            same-program check; plan 07, FIX-08).
        progress : Callable[[CheckProgress], None] | None
            Called with the progress of the fix passes (`fix_project`); not used with `ask`.
        changed_lines : Mapping[str, frozenset[int] | None] | None
            `--changed-lines`: the lines fixes may edit (`FixOptions.changed_lines`); the run then makes one pass, as
            the line numbers belong to the text before the fixes (plan 37, HARDEN-03).

        Returns
        ----------
        FixRun
            What was done, and the report to render.

        Raises
        ----------
        ProjectEnvironmentError
            The journal cannot be written (then nothing is rewritten).
    """
    files = report.project.files
    contents: dict[str, bytes] = {path: source.raw for path, source in files.items() if source.skipped is None}
    skipped: dict[str, str] = {path: source.skipped for path, source in files.items() if source.skipped is not None}
    interrupted: bool = False
    levels: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}) if unsafe else frozenset({FixApplicability.SAFE})
    options: FixOptions = FixOptions(applicability=levels, parallel=report.parallel)
    if changed_lines is not None:
        options = dataclasses.replace(options, max_passes=1, max_multi_file_passes=1, changed_lines=changed_lines)
    if ask is not None:
        session: InteractiveOutcome = fix_project_interactive(report.plan, contents, ask, targets=report.result.files_analyzed, skipped=skipped, root=report.project.root,
                                                               options=options, analysis=analysis_of(report))
        outcome: FixOutcome = session.outcome
        interrupted = session.interrupted
    else:
        outcome = fix_project(report.plan, contents, targets=report.result.files_analyzed, skipped=skipped, root=report.project.root, options=options,
                              analysis=analysis_of(report), start=(report.project, report.result), progress=progress)
    changed: list[FileFixResult] = [file for file in outcome.files if file.changed]
    if diff_only:
        diff: str = project_diff((file.path, file.original, file.fixed) for file in changed)
        return FixRun(report, outcome, diff, None, (), ())
    journal_id: str | None = None
    if backup and changed:
        journal_id = create_journal(project_directory, journal_files(outcome), groups=journal_groups(outcome))
    written: list[str] = []
    failed: list[tuple[str, str]] = []
    for file in changed:
        target: Path = report.root / file.path
        problem: str | None = "outside the project root" if not inside(report.root, target) else replace_file(target, file.fixed, expected=file.original)
        if problem is None:
            written.append(file.path)
        else:
            failed.append((file.path, problem))
    if written:
        remember_run(report, outcome.project, outcome.result)
    def eligible(item: Diagnostic) -> bool:
        if changed_lines is None:
            return True
        lines: frozenset[int] | None = changed_lines.get(item.location.path, frozenset())
        return lines is None or any(number in lines for number in diagnostic_lines(item))
    return FixRun(_fixed_report(report, outcome, {path for path, _ in failed}, levels, eligible), outcome, None, journal_id, tuple(written), tuple(failed), interrupted)
