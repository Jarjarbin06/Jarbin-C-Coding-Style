import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sources.constants import JOURNAL_STATE_RESTORABLE
from sources.engine.api import CheckReport
from sources.enums import ExitCode
from sources.services import Services
from sources.ui.backend.core import CoreBackend
from sources.ui.jobs import JobContext, JobResult


# Phase of the progress of a session build (ui/04 section 7.2: `Collecting safe fixes: 12 of 42 files`).
PHASE_COLLECT: str = "Collecting safe fixes"

# Phase of the progress of a session build that lists the unsafe fixes too (Include unsafe fixes, plan 31 FIXQ-03).
PHASE_COLLECT_UNSAFE: str = "Collecting safe and unsafe fixes"

# States of a file of a journal (ui/04 section 7.7).
STATE_ORIGINAL: str = "original"
STATE_EDITED: str = "edited since"
STATE_MISSING: str = "missing"

# Reason `replace_file` gives for a file changed since it was read (plan 07 section 8).
MODIFIED_REASON: str = "modified since it was read"


@dataclass(frozen=True, slots=True)
class SafeFixCount:
    """
        Safe fixes of a report, counted from its diagnostics (Overview `f`, ui/10 E56).
        (dataclass)

        Attributes
        ----------
        fixes : int
            Diagnostics with a safe fix (review items with a fix included).
        files : tuple[str, ...]
            Files holding them.
        findings : int
            Every diagnostic that is not a review item.
    """

    fixes: int
    files: tuple[str, ...]
    findings: int


@dataclass(frozen=True, slots=True)
class FixContext:
    """
        What the confirmation of a write names (ui/10 E58, E63, E64).
        (dataclass)

        Attributes
        ----------
        changed : tuple[str, ...]
            Analysed files changed on disk since the report (E58: check again first).
        dirty : tuple[str, ...]
            Files with uncommitted git changes among the files to fix (E64).
        journals : tuple[str, ...]
            Journal ids, oldest first (E63).
    """

    changed: tuple[str, ...] = ()
    dirty: tuple[str, ...] = ()
    journals: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SessionBuild:
    """
        Result of a session build job.
        (dataclass)

        Attributes
        ----------
        session : Any
            The FixSession.
        context : FixContext
            Dirty files and journals of the files of the session.
        overlaps : dict[str, int]
            Pending fixes of each file that a fix of higher priority overlaps (ui/10 E59).
    """

    session: Any
    context: FixContext
    overlaps: dict[str, int]


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """
        What a fix write did (ui/04 section 7.4).
        (dataclass)

        Attributes
        ----------
        journal_id : str | None
            Journal written before the files.
        written : tuple[str, ...]
            Files rewritten.
        fixes : int
            Fixes applied to the written files.
        modified : tuple[str, ...]
            Files changed on disk since they were read, not written (hash guard).
        failed : tuple[tuple[str, str], ...]
            Other files that could not be rewritten, with the reason.
        rejected : tuple[tuple[str, int, str, str], ...]
            Fixes refused by the verification: path, line, code, reason.
        error : str | None
            Why nothing was written (journal failure), None otherwise.
        hint : str | None
            Hint of the error.
    """

    journal_id: str | None = None
    written: tuple[str, ...] = ()
    fixes: int = 0
    modified: tuple[str, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    rejected: tuple[tuple[str, int, str, str], ...] = ()
    error: str | None = None
    hint: str | None = None


@dataclass(frozen=True, slots=True)
class JournalInfo:
    """
        One fix journal of `.JCCS/fix-journal/` (ui/04 section 7.7).
        (dataclass)

        Attributes
        ----------
        journal_id : str
            Its id.
        created : str | None
            Creation time of the manifest (ISO 8601, UTC), None when damaged.
        files : int
            Files it holds.
        damaged : str | None
            Why the manifest cannot be read, None when it is valid.
    """

    journal_id: str
    created: str | None
    files: int
    damaged: str | None = None


@dataclass(frozen=True, slots=True)
class JournalFileState:
    """
        One file of a journal and what a rollback would do with it (ui/04 section 7.7).
        (dataclass)

        Attributes
        ----------
        path : str
            File, relative POSIX path.
        rules : tuple[str, ...]
            Rules whose fixes changed it.
        state : str
            JOURNAL_STATE_RESTORABLE, STATE_ORIGINAL, STATE_EDITED or STATE_MISSING.
    """

    path: str
    rules: tuple[str, ...]
    state: str


@dataclass(frozen=True, slots=True)
class JournalDetail:
    """
        Files of a journal, or why they cannot be read.
        (dataclass)

        Attributes
        ----------
        journal_id : str
            The journal.
        files : tuple[JournalFileState, ...]
            Its files.
        error : str | None
            Why the manifest cannot be read.
    """

    journal_id: str
    files: tuple[JournalFileState, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class RollbackOutcome:
    """
        What a rollback job did.
        (dataclass)

        Attributes
        ----------
        journal_id : str
            The journal.
        restored : tuple[str, ...]
            Files restored.
        unchanged : tuple[str, ...]
            Files that already had their original content.
        kept : tuple[tuple[str, str], ...]
            Files kept, with the reason.
        error : str | None
            Why nothing was restored.
    """

    journal_id: str
    restored: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()
    kept: tuple[tuple[str, str], ...] = ()
    error: str | None = None


class FixesBackend:
    """
        Calls of the fixes screens to JCCS code (ui/04 section 7, ui/02 section 10): fix sessions, writes through
        `run_fixes` (the `check --fix` and `check --fix -i` code path), journals and rollback.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
    """

    def __init__(self, services: Services, core: CoreBackend) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core

    # ------------------------------------------------------------------ in-memory reads (UI thread)

    def safe_fix_count(self, report: CheckReport | None, unsafe: bool = False) -> SafeFixCount:
        """
            Safe fixes of a report, from its diagnostics (an in-memory read); with `unsafe`, the unsafe fixes too.

            Parameters
            ----------
            report : CheckReport | None
                Report as analysed.
            unsafe : bool
                Whether the unsafe fixes count too (Include unsafe fixes, plan 31 FIXQ-03).

            Returns
            ----------
            SafeFixCount
                The counts.
        """
        from sources.enums import FixApplicability
        from sources.fixers.registry import get_fixer

        if report is None:
            return SafeFixCount(0, (), 0)
        diagnostics = [item for item in report.result.diagnostics if not item.review]
        levels: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}) if unsafe else frozenset({FixApplicability.SAFE})
        fixable = [item for item in report.result.diagnostics if item.fix in levels and get_fixer(item.fix_kind, report.plan.fixers) is not None]
        return SafeFixCount(len(fixable), tuple(sorted({item.location.path for item in fixable})), len(diagnostics))

    def rule_codes(self, report: CheckReport | None) -> dict[str, str]:
        """
            Display code of each rule of a report (journals record rule ids), an in-memory read.

            Parameters
            ----------
            report : CheckReport | None
                Report as analysed.

            Returns
            ----------
            dict[str, str]
                Code by rule id.
        """
        if report is None:
            return {}
        return {rule.id: rule.code for rule in report.catalog.rules.values()}

    def decisions_of(self, session: Any) -> Any:
        """
            Frozen decisions of a session (an in-memory read).

            Parameters
            ----------
            session : Any
                The FixSession.

            Returns
            ----------
            Any
                The FixDecisions.
        """
        return session.decisions()

    def accept_everything(self) -> Any:
        """
            Decisions that accept every fix (Fix all safe).

            Returns
            ----------
            Any
                The FixDecisions.
        """
        from sources.fixers.session import accept_all

        return accept_all()

    def accept_keys(self, keys: Iterable[Any], path: str | None = None) -> Any:
        """
            Decisions that accept some fixes and skip the others; when `path` is given, the fixes later passes add to
            that file are accepted too (every hunk of the File preview accepted, `a` semantics).

            Parameters
            ----------
            keys : Iterable[Any]
                FixKeys accepted.
            path : str | None
                File whose later passes are accepted.

            Returns
            ----------
            Any
                The FixDecisions.
        """
        from types import MappingProxyType

        from sources.enums import FixDecision
        from sources.fixers.session import FixDecisions

        files: dict[str, FixDecision] = {path: FixDecision.ACCEPTED} if path is not None else {}
        return FixDecisions(MappingProxyType({key: FixDecision.ACCEPTED for key in keys}), MappingProxyType(files), FixDecision.SKIPPED)

    # ------------------------------------------------------------------ job bodies

    def context_body(self, report: CheckReport, paths: Iterable[str]) -> Callable[[JobContext], JobResult]:
        """
            Body of the job that prepares a confirmation: files changed on disk since the report (E58), dirty files
            (E64) and journals (E63).

            Parameters
            ----------
            report : CheckReport
                Report as analysed.
            paths : Iterable[str]
                Files about to be fixed.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FixContext.
        """
        wanted: list[str] = sorted(set(paths))

        def body(context: JobContext) -> JobResult:
            context.progress("Reading the files")
            return JobResult(ExitCode.OK, self._context(report, wanted))
        return body

    def _context(self, report: CheckReport, paths: list[str]) -> FixContext:
        """
            Dirty files, changed files and journals (worker thread).

            Parameters
            ----------
            report : CheckReport
                Report as analysed.
            paths : list[str]
                Files about to be fixed.

            Returns
            ----------
            FixContext
                The context.
        """
        from sources.constants import PROJECT_DIRECTORY_NAME
        from sources.fixers.journal import list_journals
        from sources.subcommands.check.fixing import dirty_files

        changed: list[str] = []
        for path in report.result.files_analyzed:
            source = report.project.files.get(path)
            if source is None or source.skipped is not None:
                continue
            try:
                if (report.root / path).read_bytes() != source.raw:
                    changed.append(path)
            except OSError:
                changed.append(path)
        return FixContext(tuple(sorted(changed)), tuple(dirty_files(report.root, paths)), tuple(list_journals(report.root / PROJECT_DIRECTORY_NAME)))

    def build_body(self, report: CheckReport, *, targets: Iterable[str] | None = None, decisions: Any = None,
                   unsafe: bool = False) -> Callable[[JobContext], JobResult]:
        """
            Body of a session build (ui/04 section 7.2): the pass-1 candidates of the analysed files, with the given
            decisions kept, and the context of its files. Nothing is written.

            Parameters
            ----------
            report : CheckReport
                Report as analysed.
            targets : Iterable[str] | None
                Files to restrict the session to (File screen).
            decisions : Any
                FixDecisions to keep (rebuild), None for none.
            unsafe : bool
                Whether the session lists the unsafe fixes too, each one skipped until accepted (plan 31, FIXQ-03).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a SessionBuild.
        """
        wanted: list[str] | None = sorted(set(targets)) if targets is not None else None
        total: int = len([path for path in self.safe_fix_count(report, unsafe).files if wanted is None or path in wanted])
        phase: str = PHASE_COLLECT_UNSAFE if unsafe else PHASE_COLLECT

        def body(context: JobContext) -> JobResult:
            from sources.fixers.session import FixSession

            seen: list[str] = []

            def progress(path: str) -> None:
                context.check_cancelled()
                seen.append(path)
                context.progress(phase, min(len(seen), max(total, len(seen))), max(total, len(seen)))
            context.progress(phase, 0, total)
            session: Any = FixSession.build(report, targets=wanted, decisions=decisions, progress=progress, unsafe=unsafe)
            return JobResult(ExitCode.OK, SessionBuild(session, self._context(report, session.paths()), self._overlaps(session)))
        return body

    def _overlaps(self, session: Any) -> dict[str, int]:
        """
            Pending pass-1 fixes of each file left out when every one is accepted (conflicts, plan 07 section 5).

            Parameters
            ----------
            session : Any
                The FixSession.

            Returns
            ----------
            dict[str, int]
                Count by file (files without overlap are absent).
        """
        from sources.enums import FixItemState
        from sources.fixers.conflicts import resolve_conflicts

        result: dict[str, int] = {}
        for path in session.paths():
            fixes = [item.fix for item in session.items(path) if item.state is FixItemState.PENDING and item.pass_number == 1]
            dropped: int = len(resolve_conflicts(fixes).dropped)
            if dropped:
                result[path] = dropped
        return result

    def recompute_body(self, session: Any, paths: list[str], decisions: Any) -> Callable[[JobContext], JobResult]:
        """
            Body of a recompute after a decision (ui/04 section 7.1): the items of some files from their original
            content, with the decisions given. Nothing is written.

            Parameters
            ----------
            session : Any
                The FixSession (its plan and contents are read only).
            paths : list[str]
                Files to recompute.
            decisions : Any
                FixDecisions to compute with.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result maps each path to its FileFixes.
        """
        def body(context: JobContext) -> JobResult:
            context.progress("Verifying the accepted fixes")
            return JobResult(ExitCode.OK, session.compute(paths, decisions))
        return body

    def apply_body(self, report: CheckReport, decisions: Any, *, backup: bool) -> Callable[[JobContext], JobResult]:
        """
            Body of a fix write (ui/04 section 7.4, plan 17 section 9.1): `run_fixes`, the code of `check --fix`;
            with a partial selection, the accepted set answers the questions of `check --fix -i` (UI-09). The journal
            is written before the first file; files are written atomically with the hash guard. The job output
            holds what the command line prints on stderr.

            Parameters
            ----------
            report : CheckReport
                Report as analysed (the files the decisions were taken on).
            decisions : Any
                FixDecisions; every fix accepted gives `check --fix`. With `decisions.unsafe` (Include unsafe fixes),
                the run is `--unsafe-fixes` and always asks, so an unsafe fix is written only when it was accepted.
            backup : bool
                Whether a journal is kept (off: `--no-backup`).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is an ApplyResult.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.constants import PROJECT_DIRECTORY_NAME
            from sources.errors.base import JccsError, error_message
            from sources.subcommands.check.fixing import FixRun, run_fixes

            context.progress("Writing fixes")
            ask: Any = None if decisions.accept_everything else decisions.answer
            try:
                run: FixRun = run_fixes(report, diff_only=False, backup=backup, project_directory=report.root / PROJECT_DIRECTORY_NAME, ask=ask,
                                        unsafe=bool(getattr(decisions, "unsafe", False)))
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, ApplyResult(error=error_message(error), hint=error.hint))
            stderr = context.services.stderr
            if run.journal_id is not None:
                stderr.write(f"jccs: fix journal: {run.journal_id} (undo with: jccs check --rollback {run.journal_id})\n")
            for path, reason in run.failed:
                stderr.write(f"jccs: error: cannot rewrite {path}: {reason}\n")
            rejected: list[tuple[str, int, str, str]] = []
            for file in run.outcome.files:
                for item in file.rejected:
                    entry: tuple[str, int, str, str] = (file.path, item.fix.diagnostic.location.line, item.fix.diagnostic.code, item.reason)
                    if file.path not in {path for path, _ in run.failed} and entry not in rejected:
                        rejected.append(entry)
            result: ApplyResult = ApplyResult(
                journal_id=run.journal_id,
                written=run.written,
                fixes=sum(1 for record in run.report.fixes if record.path in set(run.written)),
                modified=tuple(path for path, reason in run.failed if reason == MODIFIED_REASON),
                failed=tuple((path, reason) for path, reason in run.failed if reason != MODIFIED_REASON),
                rejected=tuple(rejected),
            )
            code: ExitCode = ExitCode.ENVIRONMENT if run.failed else run.report.exit_code
            return JobResult(code, result)
        return body

    def save_body(self, path: Path, text: str) -> Callable[[JobContext], JobResult]:
        """
            Body that saves a diff to a file (ui/04 section 7.3, `Ctrl+S` of the diff view).

            Parameters
            ----------
            path : Path
                Target file.
            text : str
                The diff.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is the path written.
        """
        def body(context: JobContext) -> JobResult:
            from sources.outputs.report import write_atomically

            write_atomically(path, text)
            context.services.stderr.write(f"jccs: diff written to {path}\n")
            return JobResult(ExitCode.OK, path)
        return body

    # ------------------------------------------------------------------ journals

    def journals_body(self, root: Path) -> Callable[[JobContext], JobResult]:
        """
            Body that lists the journals of a project, newest first, with their manifest (ui/04 section 7.7).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a list of JournalInfo.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(ExitCode.OK, self.journals(root))
        return body

    def journals(self, root: Path) -> list[JournalInfo]:
        """
            Journals of a project, newest first (worker thread).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            list[JournalInfo]
                The journals.
        """
        from sources.constants import PROJECT_DIRECTORY_NAME
        from sources.fixers.journal import list_journals

        result: list[JournalInfo] = []
        for journal_id in reversed(list_journals(root / PROJECT_DIRECTORY_NAME)):
            manifest, problem = self._manifest(root, journal_id)
            if manifest is None:
                result.append(JournalInfo(journal_id, None, 0, problem))
                continue
            result.append(JournalInfo(journal_id, str(manifest.get("created", "")) or None, len(manifest["files"])))
        return result

    def _manifest(self, root: Path, journal_id: str) -> tuple[dict[str, Any] | None, str | None]:
        """
            Manifest of a journal.

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.

            Returns
            ----------
            tuple[dict[str, Any] | None, str | None]
                The manifest, or None and why it cannot be read.
        """
        from sources.constants import JOURNAL_MANIFEST_NAME, PROJECT_DIRECTORY_NAME
        from sources.fixers.journal import journals_directory

        try:
            manifest: Any = json.loads((journals_directory(root / PROJECT_DIRECTORY_NAME) / journal_id / JOURNAL_MANIFEST_NAME).read_text(encoding="utf-8"))
            if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
                raise ValueError("no file list")
        except OSError as error:
            return None, f"the manifest cannot be read: {error.strerror or error}"
        except ValueError as error:
            return None, f"the manifest is damaged: {error}"
        return manifest, None

    def journal_body(self, root: Path, journal_id: str, codes: dict[str, str] | None = None) -> Callable[[JobContext], JobResult]:
        """
            Body that computes the state of each file of a journal (ui/04 section 7.7): SHA-256 of the current file
            against the recorded hashes.

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.
            codes : dict[str, str] | None
                Display code by rule id (rules are shown by code when known).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a JournalDetail.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(ExitCode.OK, self.journal_detail(root, journal_id, codes))
        return body

    def journal_detail(self, root: Path, journal_id: str, codes: dict[str, str] | None = None) -> JournalDetail:
        """
            Files of a journal and their state (worker thread).

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.
            codes : dict[str, str] | None
                Display code by rule id.

            Returns
            ----------
            JournalDetail
                The files, or the error.
        """
        from sources.fixers.writer import inside, sha256_hex

        manifest, problem = self._manifest(root, journal_id)
        if manifest is None:
            return JournalDetail(journal_id, (), problem)
        files: list[JournalFileState] = []
        for entry in manifest["files"]:
            if not isinstance(entry, dict):
                continue
            path: str = str(entry.get("path", ""))
            rules: tuple[str, ...] = tuple((codes or {}).get(rule, rule) for rule in entry.get("rules", []) if isinstance(rule, str))
            relative: PurePosixPath = PurePosixPath(path)
            target: Path = root / path
            if not path or relative.is_absolute() or ".." in relative.parts or not inside(root, target):
                files.append(JournalFileState(path, rules, STATE_MISSING))
                continue
            try:
                digest: str = sha256_hex(target.read_bytes())
            except OSError:
                files.append(JournalFileState(path, rules, STATE_MISSING))
                continue
            if digest == entry.get("sha256_after"):
                state: str = JOURNAL_STATE_RESTORABLE
            elif digest == entry.get("sha256_before"):
                state = STATE_ORIGINAL
            else:
                state = STATE_EDITED
            files.append(JournalFileState(path, rules, state))
        return JournalDetail(journal_id, tuple(files))

    def journal_diff_body(self, root: Path, journal_id: str, path: str) -> Callable[[JobContext], JobResult]:
        """
            Body of the diff of one file of a journal: its original against its current content.

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.
            path : str
                The file.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is the diff text.
        """
        def body(context: JobContext) -> JobResult:
            from sources.constants import JOURNAL_ORIGINALS_DIRECTORY, PROJECT_DIRECTORY_NAME
            from sources.fixers.diff import unified_diff
            from sources.fixers.journal import journals_directory

            original: bytes = (journals_directory(root / PROJECT_DIRECTORY_NAME) / journal_id / JOURNAL_ORIGINALS_DIRECTORY / path).read_bytes()
            try:
                current: bytes = (root / path).read_bytes()
            except OSError:
                current = b""
            return JobResult(ExitCode.OK, unified_diff(path, original, current))
        return body

    def rollback_body(self, root: Path, journal_id: str) -> Callable[[JobContext], JobResult]:
        """
            Body of a rollback (ui/04 section 7.7): `sources/fixers/journal.py:rollback`, the code of
            `check --rollback`, with the same output and exit code (4 when a file is kept).

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a RollbackOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.constants import PROJECT_DIRECTORY_NAME
            from sources.errors.base import JccsError, error_message
            from sources.fixers.journal import RollbackResult, rollback

            context.progress("Rolling back")
            try:
                result: RollbackResult = rollback(root, root / PROJECT_DIRECTORY_NAME, journal_id)
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, RollbackOutcome(journal_id, error=error_message(error)))
            lines: list[str] = [f"restored {path}" for path in result.restored]
            lines.extend(f"kept {path} ({reason})" for path, reason in result.skipped)
            summary: str = f"jccs: rollback of {result.journal_id}: {len(result.restored)} restored, {len(result.unchanged)} already original, {len(result.skipped)} kept"
            context.services.stdout.write("".join(f"{line}\n" for line in lines) + summary + "\n")
            outcome: RollbackOutcome = RollbackOutcome(result.journal_id, result.restored, result.unchanged, result.skipped)
            return JobResult(ExitCode.ENVIRONMENT if result.skipped else ExitCode.OK, outcome)
        return body
