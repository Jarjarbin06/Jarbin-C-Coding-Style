import difflib
import io
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import ANY_RULE, CONFIG_FILE_NAME, INTERNAL_CODE_PREFIX, PROJECT_DIRECTORY_NAME, ROOT_COMMAND, SEVERITY_NAMES_ASCENDING
from sources.engine.api import CheckReport
from sources.engine.progress import CheckProgress
from sources.enums import ExitCode
from sources.services import Services
from sources.ui.jobs import JobContext, JobResult
from sources.ui.run_settings import ConfigValues


# Number of recorded runs of the Overview trend (plan 17 section 5.2).
TREND_RUNS: int = 30

# Number of tags of the ref picker (ui/04 section 3.1).
REF_TAGS: int = 20


@dataclass(frozen=True, slots=True)
class ScoreInfo:
    """
        Score of a report, as plain values (plan 13 section 7).
        (dataclass)

        Attributes
        ----------
        value : int
            0 to 100.
        grade : str
            A to F.
        density : float
            Weighted findings per thousand lines.
        lines : int
            Lines of code.
    """

    value: int
    grade: str
    density: float
    lines: int


def _job_progress(context: JobContext) -> Callable[[CheckProgress], None]:
    """
        Progress callback of a check job: the job progress takes the step, the files done and the files of the step
        (`Reading`, `Parsing`, `Checking`), only when the step or its percentage changes, so the header redraws at
        most about a hundred times per step. It also stops a cancelled job: the engine reports after every file, so
        a cancel ends the check at the next file instead of when the check ends (`JobCancelled`).

        Parameters
        ----------
        context : JobContext
            The job.

        Returns
        ----------
        Callable[[CheckProgress], None]
            The callback.
    """
    shown: list[tuple[str, int]] = []

    def report(progress: CheckProgress) -> None:
        context.check_cancelled()
        state: tuple[str, int] = (progress.step, progress.percent)
        if shown and shown[0] == state:
            return
        shown[:] = [state]
        context.progress(progress.step, progress.done, progress.total)
    return report


@dataclass(frozen=True, slots=True)
class CheckRun:
    """
        Structured result of a check job: the reports of the same `run_check` call the command line makes, plus what
        the UI shows next to them (since-last reference, score).
        (dataclass)

        Attributes
        ----------
        analysed : CheckReport | None
            Report as analysed (every severity), None when the run failed before the analysis ended.
        report : CheckReport | None
            Report as shown (after `--min-severity` and `--since-last`).
        reference : Any
            Snapshot of the last recorded full run, read before the analysis (ui/04 UIK-13), or None.
        reference_problem : str | None
            Why the reference could not be read (ui/10 E52), None when read or absent.
        selection : str
            Selection signature of the run (since-last comparison).
        partial : bool
            Whether the run checked a subset.
        score : ScoreInfo | None
            Score of the analysed report.
    """

    analysed: CheckReport | None
    report: CheckReport | None
    reference: Any = None
    reference_problem: str | None = None
    selection: str = ""
    partial: bool = False
    score: ScoreInfo | None = None


@dataclass(frozen=True, slots=True)
class FindingRow:
    """
        One diagnostic of the Findings table, as plain values (ui/04 section 5.1). Rows keep a reference to their
        diagnostic, never a copy (plan 17 section 11).
        (dataclass)

        Attributes
        ----------
        index : int
            Position in the analysed report (stable key of the row).
        path : str
            File.
        line : int
            Line.
        column : int
            Column.
        end_column : int | None
            End column on the same line.
        severity : str
            `fatal`, `major`, `minor`, `info`.
        review : bool
            Review item (heuristic or manual).
        manual : bool
            Manual review item.
        code : str
            Display code (`C-L3:comma` when the rule has several checks).
        rule_code : str
            Rule code (`C-L3`).
        rule_id : str
            Rule id.
        category : str
            Category.
        title : str
            Rule title.
        message : str
            Message without the code prefix.
        counted : bool
            Counts toward failure.
        safe_fix : bool
            A safe fix exists.
        fingerprint : str
            Fingerprint (since-last).
        diagnostic : Any
            The diagnostic.
        language : str
            Language of its rule, else of its file (`c`, `make`, an addon language; "" when unknown).
        known : bool
            Whether the baseline of the run hid the diagnostic (a known finding, plan 36 POLISH-03).
    """

    index: int
    path: str
    line: int
    column: int
    end_column: int | None
    severity: str
    review: bool
    manual: bool
    code: str
    rule_code: str
    rule_id: str
    category: str
    title: str
    message: str
    counted: bool
    safe_fix: bool
    fingerprint: str
    diagnostic: Any = field(compare=False, repr=False)
    language: str = ""
    known: bool = False

    @property
    def location(self) -> str:
        """
            `path:line:col`.

            Returns
            ----------
            str
                The location.
        """
        return f"{self.path}:{self.line}:{self.column}"

    @property
    def severity_label(self) -> str:
        """
            Text of the `Sev` column: `REVIEW` for a review item, else the severity in capitals.

            Returns
            ----------
            str
                The label.
        """
        return "REVIEW" if self.review else self.severity.upper()

    @property
    def internal(self) -> bool:
        """
            Whether the row is an internal `jccs/*` diagnostic.

            Returns
            ----------
            bool
                True for an internal code.
        """
        return self.rule_id.startswith(INTERNAL_CODE_PREFIX)

    @property
    def suppression(self) -> Any:
        """
            The inline directive that suppresses the row's diagnostic (plan 25, section 7.2).

            Returns
            ----------
            Suppression | None
                Its kind, form, scope, line, column and reason, or None for a row that is not suppressed.
        """
        return getattr(self.diagnostic, "suppressed", None)


@dataclass(frozen=True, slots=True)
class SinceLastInfo:
    """
        What the since-last comparison found (ui/04 section 5.4).
        (dataclass)

        Attributes
        ----------
        available : bool
            Whether a reference run exists.
        problem : str | None
            Why the reference cannot be read (E52).
        run_id : Any
            Id of the reference run.
        started_at : str
            Start time of the reference run.
        version : str
            JCCS version of the reference run.
        selection_changed : bool
            Whether the reference used another rule selection.
        partial : bool
            Whether the current run checks a subset (FIXED counts only its files).
        new_indexes : frozenset[int]
            Rows (analysed indexes) not in the reference.
        new : int
            Shown diagnostics new since the reference.
        fixed : int
            Reference diagnostics gone, those an inline directive now suppresses left out.
        suppressed : int
            Reference diagnostics an inline directive now suppresses (plan 25, section 7.6).
    """

    available: bool
    problem: str | None = None
    run_id: Any = None
    started_at: str = ""
    version: str = ""
    selection_changed: bool = False
    partial: bool = False
    new_indexes: frozenset[int] = frozenset()
    new: int = 0
    fixed: int = 0
    suppressed: int = 0


@dataclass(frozen=True, slots=True)
class ReportModel:
    """
        The report as the screens show it, after the display settings (ui/04 section 2.2): every row of the
        analysed report, the rows kept by the minimum severity, the since-last comparison.
        (dataclass)

        Attributes
        ----------
        rows : tuple[FindingRow, ...]
            Every diagnostic of the analysed report.
        shown : tuple[FindingRow, ...]
            Rows kept by the minimum severity (`hide_below`).
        hidden : int
            Rows hidden by the minimum severity.
        min_severity : str
            Effective minimum severity (lowered to fail-on).
        requested_min : str
            Minimum severity asked.
        fail_on : str
            Failure threshold of the run.
        strict : bool
            Whether heuristic findings count.
        max_errors : int
            Error budget of the run.
        passed : bool
            Verdict.
        internal_error : bool
            Whether a check crashed (exit 1).
        counted : int
            Counted findings.
        reason : str
            Outcome reason.
        limits : Any
            LimitsVerdict, or None.
        since : SinceLastInfo
            Since-last comparison (on the shown rows).
        files_analysed : tuple[str, ...]
            Analysed files.
        files_skipped : Mapping[str, str]
            Skipped files and why.
        file_kinds : Mapping[str, str]
            Kind of each analysed file.
        active_rules : int
            Active rules of the run.
        config_source : str
            Configuration file used.
        cache : str
            `describe_cache` line.
        root : Path
            Project root.
        titles : Mapping[str, str]
            Rule titles by rule id.
        languages : tuple[str, ...]
            Languages of the rows when the run loaded addons (the Language filter, ui/04 section 5.2), else empty.
        suppressed : tuple[FindingRow, ...]
            Rows of the diagnostics an inline directive suppresses, kept by the minimum severity (the Suppressed
            toggle, plan 25, section 11); their indexes follow those of `rows`.
        known : tuple[FindingRow, ...]
            Rows of the known findings the baseline hid, kept by the minimum severity (the Known toggle, plan 36
            POLISH-03); their indexes follow those of `suppressed`.
        baseline : str
            Baseline file of the run, "" without one.
    """

    rows: tuple[FindingRow, ...]
    shown: tuple[FindingRow, ...]
    hidden: int
    min_severity: str
    requested_min: str
    fail_on: str
    strict: bool
    max_errors: int
    passed: bool
    internal_error: bool
    counted: int
    reason: str
    limits: Any
    since: SinceLastInfo
    files_analysed: tuple[str, ...]
    files_skipped: Mapping[str, str]
    file_kinds: Mapping[str, str]
    active_rules: int
    config_source: str
    cache: str
    root: Path
    titles: Mapping[str, str]
    languages: tuple[str, ...] = ()
    suppressed: tuple[FindingRow, ...] = ()
    known: tuple[FindingRow, ...] = ()
    baseline: str = ""


@dataclass(frozen=True, slots=True)
class RuleEntry:
    """
        One rule of the catalog, for the rule selector and the overrides of the run panel (ui/04 sections 3.3 and 3.4).
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Qualified ID (`jccs:epitech/functions/number_of_lines`).
        category : str
            Category.
        name : str
            Name.
        code : str
            Code.
        title : str
            Title.
        enabled : bool
            Active in the configuration.
        tags : tuple[str, ...]
            `off`, `preview`, `custom`.
        arguments : Mapping[str, str]
            Default text of each argument, by name.
        language : str
            Language the rule checks.
        ruleset : str | None
            Qualified set of the rule (`jccs:epitech`), None for a custom rule.
        restricted : tuple[str, ...]
            `[rule] rulesets` of a custom rule (empty: every set).
    """

    rule_id: str
    category: str
    name: str
    code: str
    title: str
    enabled: bool
    tags: tuple[str, ...]
    arguments: Mapping[str, str]
    language: str = "c"
    ruleset: str | None = None
    restricted: tuple[str, ...] = ()

    @property
    def group(self) -> str:
        """
            Selector of every rule of the group of this rule (plan 22, section 4.3).

            Returns
            ----------
            str
                `jccs:epitech/functions/*`, or `project:functions/*` for a custom rule.
        """
        return self.rule_id[:-len(self.name)] + ANY_RULE

    def in_scope(self, sets: Mapping[str, str]) -> bool:
        """
            Whether the rule belongs to a run that uses these sets (`rule_in_scope` on the entry).

            Parameters
            ----------
            sets : Mapping[str, str]
                Qualified set per language.

            Returns
            ----------
            bool
                True for a rule of a selected set, or a custom rule in scope.
        """
        if self.ruleset is None:
            if not self.restricted:
                return True
            names: set[str] = set(sets.values()) | {value.partition(":")[2] for value in sets.values()}
            return any(item in names for item in self.restricted)
        return sets.get(self.language) == self.ruleset


@dataclass(frozen=True, slots=True)
class Explanation:
    """
        What the detail line and the why pane say about a rule (plan 15 texts).
        (dataclass)

        Attributes
        ----------
        title : str
            Rule title.
        lead : str
            First sentence of the rationale (or the summary).
        rationale : str
            Whole rationale.
        advice : str
            How to fix by hand.
    """

    title: str
    lead: str
    rationale: str
    advice: str


@dataclass(frozen=True, slots=True)
class ExportTarget:
    """
        One target of the export dialog.
        (dataclass)

        Attributes
        ----------
        format : str
            `text`, `json`, `junit`, `sarif`, `github` or `html`.
        path : str
            Destination, relative to the project root.
    """

    format: str
    path: str


@dataclass(frozen=True, slots=True)
class ExportRequest:
    """
        Everything an export job needs (ui/04 section 5.10).
        (dataclass)

        Attributes
        ----------
        targets : tuple[ExportTarget, ...]
            Files to write.
        indexes : tuple[int, ...] | None
            Analysed rows kept (`Rows shown`, `Marked rows`), None for the report as `jccs check` gives it.
        min_severity : str
            `--min-severity` of the report mode.
        since_last : bool
            `--since-last` of the report mode.
        summary_only : bool
            Totals only.
        explain : bool
            Explanations.
        group_by : str | None
            Text layout, None for `[jccs] group_by`.
        top : int | None
            Largest groups of a text export.
        max_annotations : int | None
            GitHub annotation cap.
    """

    targets: tuple[ExportTarget, ...]
    indexes: tuple[int, ...] | None = None
    min_severity: str = "info"
    since_last: bool = False
    summary_only: bool = False
    explain: bool = False
    group_by: str | None = None
    top: int | None = None
    max_annotations: int | None = None


@dataclass(frozen=True, slots=True)
class ExportResult:
    """
        Result of an export job.
        (dataclass)

        Attributes
        ----------
        written : tuple[tuple[str, str, int], ...]
            (path, format, findings) of each written file.
        failed : tuple[tuple[str, str], ...]
            (path, reason) of each failed file.
        text : str | None
            Rendered text of a clipboard export.
    """

    written: tuple[tuple[str, str, int], ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    text: str | None = None


def _flag_values(arguments: ParsedArguments) -> tuple[list[str], list[str], list[str], bool]:
    """
        Selection of a parsed check line, as `read_options` builds it, without reading stdin nor git.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed line.

        Returns
        ----------
        tuple[list[str], list[str], list[str], bool]
            `--only` selectors, include globs, exclude globs, whether the run is partial.
    """
    flags: Any = arguments.command
    only: list[str] = [str(selector) for selector in flags["only"].value]
    include: list[str] = [str(pattern) for pattern in flags["include"].value]
    exclude: list[str] = [Path(pattern).as_posix() for pattern in flags["exclude"].value]
    partial: bool = bool(arguments.operands) or flags["stdin_filelist"].is_called or flags["changed_only"].is_called or bool(only) or bool(include)
    return only, include, exclude, partial


class CheckBackend:
    """
        Calls of the check, findings, file and export screens to JCCS code (ui/04 sections 2 to 6, ui/02 section 10).
        Functions without a job only read the report in memory.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        stdin_source : Callable[[], str | None] | None
            Gives the stdin of a `--stdin-filelist` run (the run panel list), read in the UI thread when the job is
            built.
    """

    def __init__(self, services: Services) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.stdin_source: Callable[[], str | None] | None = None
        self._explanations: dict[tuple[int, str], Explanation] = {}
        self._configured_sets: dict[int, dict[str, str]] = {}

    # ------------------------------------------------------------------ check job

    def check_body(self, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
        """
            Body of a check job: `run_check` on the parsed argv with the job streams, keeping the reports it
            builds (UIC-06: same code, same files, same exit code as `jccs <argv>`). The since-last reference is read
            before the analysis, as `check` does (ui/04 UIK-13); a `--stdin-filelist` run reads the run panel list.

            Parameters
            ----------
            argv : Sequence[str]
                `check ...` arguments.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a CheckRun.
        """
        stdin: str | None = None
        if "--stdin-filelist" in argv and self.stdin_source is not None:
            stdin = self.stdin_source()

        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.errors.base import JccsError
            from sources.subcommands.check.handler import run_check

            reports: list[tuple[CheckReport, CheckReport]] = []
            services: Services = context.services
            if stdin is not None:
                services = replace(services, stdin=io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8", "surrogateescape")), encoding="utf-8"))
            try:
                arguments: ParsedArguments = ArgumentParser(ROOT_COMMAND).parse(list(argv))
                context.progress("reference")
                reference, problem = self._read_reference(arguments, services)
                context.check_cancelled()
                context.progress("analyze")
                code: ExitCode = run_check(arguments, services, observe=lambda analysed, shown: reports.append((analysed, shown)),
                                           notice=context.notice, progress=_job_progress(context))
            except JccsError as error:
                report_error(services, error)
                return JobResult(error.exit_code, CheckRun(None, None))
            analysed, shown = reports[-1] if reports else (None, None)
            if analysed is None:
                return JobResult(code, CheckRun(None, None))
            context.progress("score")
            only, include, exclude, partial = _flag_values(arguments)
            return JobResult(code, CheckRun(analysed, shown, reference, problem, self._selection(analysed, only, include, exclude), partial, self._score(analysed)))
        return body

    def _read_reference(self, arguments: ParsedArguments, services: Services) -> tuple[Any, str | None]:
        """
            Snapshot of the last recorded full run of the project (`read_reference` without its stderr note).

            Parameters
            ----------
            arguments : ParsedArguments
                Parsed line.
            services : Services
                Job seams.

            Returns
            ----------
            tuple[Any, str | None]
                The snapshot (or None) and the reason it could not be read.
        """
        from sources.configs.project import find_project_root
        from sources.errors.base import JccsError, error_message
        from sources.insights.snapshot import read_snapshot
        from sources.insights.store import global_directory, project_id

        start: Path = services.cwd / Path(arguments.command["root"].value)
        if not start.is_dir():
            return None, None
        try:
            directory: Path | None = global_directory(services.env)
            if directory is None:
                return None, "No global directory: HOME is not set."
            return read_snapshot(directory, project_id(find_project_root(start).resolve())), None
        except JccsError as error:
            return None, error_message(error)

    @staticmethod
    def _selection(report: CheckReport, only: list[str], include: list[str], exclude: list[str]) -> str:
        """
            Selection signature of a run (since-last).

            Parameters
            ----------
            report : CheckReport
                Analysed report.
            only : list[str]
                `--only` selectors.
            include : list[str]
                Include globs of the run.
            exclude : list[str]
                Exclude globs of the run.

            Returns
            ----------
            str
                The signature.
        """
        from sources.insights.recorder import selection_signature

        return selection_signature(report, only, report.config.include + tuple(include), report.config.exclude + tuple(exclude))

    @staticmethod
    def _score(report: CheckReport) -> ScoreInfo | None:
        """
            Score of an analysed report.

            Parameters
            ----------
            report : CheckReport
                The report.

            Returns
            ----------
            ScoreInfo | None
                The score, None when it cannot be computed.
        """
        from sources.subcommands.check.handler import report_score

        try:
            score: Any = report_score(report)
        except Exception:
            return None
        return ScoreInfo(score.value, score.grade, float(score.density), score.lines)

    # ------------------------------------------------------------------ model of a report (in memory)

    def model(self, run: CheckRun, min_severity: str) -> ReportModel | None:
        """
            Rows of a report after the minimum severity, with the since-last comparison of `check`
            (`hide_below`, then `compare_since_last` on the shown rows, plan 08 section 4.1).

            Parameters
            ----------
            run : CheckRun
                Result of the check.
            min_severity : str
                Minimum severity asked.

            Returns
            ----------
            ReportModel | None
                The model, None without a report.
        """
        from sources.engine.api import effective_min_severity
        from sources.engine.outcome import counts_toward_failure
        from sources.enums import FixApplicability, SeverityLevel
        from sources.outputs.report import multi_check_rules

        report: CheckReport | None = run.analysed
        if report is None:
            return None
        multi: frozenset[str] = multi_check_rules(report.catalog.rules.values())
        titles: dict[str, str] = {rule.id: rule.title for rule in report.catalog.rules.values()}
        rows: list[FindingRow] = []
        known_items: tuple[Any, ...] = tuple(report.baseline.hidden) if report.baseline is not None else ()
        known_from: int = len(report.result.diagnostics) + len(report.result.suppressed)
        for index, item in enumerate((*report.result.diagnostics, *report.result.suppressed, *known_items)):
            prefix: str = f"{item.code}: "
            message: str = item.message[len(prefix):] if item.message.startswith(prefix) else item.message
            rule = report.catalog.rules.get(item.rule_id)
            rows.append(FindingRow(
                index=index, path=item.location.path, line=item.location.line, column=item.location.column,
                end_column=item.location.end_column if item.location.end_line in (None, item.location.line) else None,
                severity=item.severity.value, review=item.review, manual=item.is_manual,
                code=f"{item.code}:{item.check_id}" if item.rule_id in multi and item.check_id else item.code,
                rule_code=item.code, rule_id=item.rule_id, category=rule.category if rule is not None else item.rule_id.split("/")[0],
                title=titles.get(item.rule_id, item.rule_id), message=message,
                counted=index < known_from and counts_toward_failure(item, report.fail_on, report.strict_heuristics),
                safe_fix=item.fix is FixApplicability.SAFE, fingerprint=item.fingerprint, diagnostic=item,
                language=rule.language if rule is not None else (source.language if (source := report.project.files.get(item.location.path)) is not None else ""),
                known=index >= known_from,
            ))
        known_rows: list[FindingRow] = rows[known_from:]
        rows = rows[:known_from]
        hidden_rows: list[FindingRow] = rows[len(report.result.diagnostics):]
        rows = rows[:len(report.result.diagnostics)]
        minimum: SeverityLevel = effective_min_severity(SeverityLevel(min_severity), report.fail_on)
        rank: dict[str, int] = {level: position for position, level in enumerate(SEVERITY_NAMES_ASCENDING)}
        shown: tuple[FindingRow, ...] = tuple(row for row in rows if rank[row.severity] >= rank[minimum.value] or row.internal)
        since: SinceLastInfo = self._since(run, rows, shown, minimum.value, hidden_rows)
        outcome: Any = report.outcome
        from sources.subcommands.check.handler import describe_cache

        return ReportModel(
            rows=tuple(rows), shown=shown, hidden=len(rows) - len(shown), min_severity=minimum.value, requested_min=min_severity,
            fail_on=report.fail_on.value, strict=report.strict_heuristics, max_errors=report.max_errors,
            passed=outcome.exit_code is ExitCode.OK, internal_error=outcome.exit_code is ExitCode.INTERNAL,
            counted=outcome.counted, reason=outcome.reason, limits=outcome.limits, since=since,
            files_analysed=tuple(report.result.files_analyzed),
            files_skipped=MappingProxyType({path: source.skipped for path, source in report.project.files.items() if source.skipped}),
            file_kinds=MappingProxyType({path: str(report.project.files[path].kind) for path in report.result.files_analyzed if path in report.project.files}),
            active_rules=len(report.plan.rules), config_source=report.config.source or "defaults", cache=describe_cache(report),
            root=report.root, titles=MappingProxyType(titles),
            languages=tuple(sorted({row.language for row in rows if row.language})) if report.addons is not None and len(report.addons) else (),
            suppressed=tuple(row for row in hidden_rows if rank[row.severity] >= rank[minimum.value]),
            known=tuple(row for row in known_rows if rank[row.severity] >= rank[minimum.value]),
            baseline=report.baseline.path if report.baseline is not None else "",
        )

    @staticmethod
    def _since(run: CheckRun, rows: list[FindingRow], shown: tuple[FindingRow, ...], minimum: str,
               suppressed: Sequence[FindingRow] = ()) -> SinceLastInfo:
        """
            Since-last comparison with the rules of `compare_since_last`: new = shown rows whose fingerprint is not
            among the unsuppressed reference diagnostics; fixed = unsuppressed reference diagnostics at or above the
            shown severity that no longer appear (only the analysed files of a partial run), except those an inline
            directive now suppresses, counted in `suppressed` (plan 25, section 7.6).

            Parameters
            ----------
            run : CheckRun
                Result of the check (reference, partial, selection).
            rows : list[FindingRow]
                Every row.
            shown : tuple[FindingRow, ...]
                Rows kept by the minimum severity.
            minimum : str
                Effective minimum severity.
            suppressed : Sequence[FindingRow]
                Rows of the suppressed diagnostics.

            Returns
            ----------
            SinceLastInfo
                The comparison.
        """
        reference: Any = run.reference
        if reference is None:
            return SinceLastInfo(False, run.reference_problem, partial=run.partial, new_indexes=frozenset(row.index for row in shown), new=len(shown))
        known: set[str] = {item.fingerprint for item in reference.diagnostics if item.fingerprint and not getattr(item, "suppressed", "")}
        now: set[str] = {row.fingerprint for row in rows}
        hidden_now: set[str] = {row.fingerprint for row in suppressed}
        analysed_paths: set[str] = set(run.analysed.result.files_analyzed) if run.analysed is not None else set()
        new_indexes: frozenset[int] = frozenset(row.index for row in rows if row.fingerprint not in known)
        rank: dict[str, int] = {level: position for position, level in enumerate(SEVERITY_NAMES_ASCENDING)}
        gone: list[str] = [
            item.fingerprint for item in reference.diagnostics
            if item.fingerprint and not getattr(item, "suppressed", "") and rank[item.severity.value] >= rank[minimum]
            and item.fingerprint not in now and (not run.partial or item.path in analysed_paths)
        ]
        hidden: int = sum(1 for fingerprint in gone if fingerprint in hidden_now)
        fixed: int = len(gone) - hidden
        details: Mapping[str, Any] = reference.run
        return SinceLastInfo(
            True, None, details.get("id"), str(details.get("started_at") or ""), str(details.get("version") or ""),
            details.get("selection") != run.selection, run.partial, new_indexes,
            sum(1 for row in shown if row.index in new_indexes), fixed, hidden,
        )

    def configured_rulesets(self, report: CheckReport | None) -> dict[str, str]:
        """
            `[rulesets]` of the configuration file of a report, as written (the report's own config already holds the
            `--ruleset` values of its run); read once per report.

            Parameters
            ----------
            report : CheckReport | None
                Report of the last run.

            Returns
            ----------
            dict[str, str]
                Set per language, empty without a file.
        """
        from sources.configs.project import load_project_config_file
        from sources.errors.base import JccsError

        if report is None or not report.config.source:
            return {}
        key: int = id(report)
        if key not in self._configured_sets:
            if len(self._configured_sets) > 8:
                self._configured_sets.clear()
            try:
                self._configured_sets[key] = dict(load_project_config_file(Path(report.config.source)).rulesets)
            except (JccsError, OSError):
                self._configured_sets[key] = dict(report.config.rulesets)
        return dict(self._configured_sets[key])

    def ruleset_values(self, report: CheckReport | None, session_rulesets: Sequence[str] = ()) -> tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]]]:
        """
            Ruleset of each language without the run's own choice, its source, and the sets of each language
            (ui/04 section 3.3; plan 22, SET-13: `jccs ui --ruleset`, then `[rulesets]`, then the default set).

            Parameters
            ----------
            report : CheckReport | None
                Report of the last run (its catalog and configuration), None for the built-in sets.
            session_rulesets : Sequence[str]
                `jccs ui --ruleset` values.

            Returns
            ----------
            tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]]]
                Bare set name per language, source per language, set names per language.
        """
        from sources.rules.rulesets import RulesetRegistry, parse_ruleset_values

        registry: Any = report.catalog.rulesets if report is not None else RulesetRegistry.builtin()
        names: dict[str, str] = {}
        sources: dict[str, str] = {}
        choices: dict[str, tuple[str, ...]] = {}
        for language in registry.languages:
            sets: tuple[Any, ...] = registry.of_language(language)
            if len(sets) < 2:
                continue
            choices[language] = tuple(ruleset.name for ruleset in sets)
            default: Any = registry.default(language)
            if default is not None:
                names[language], sources[language] = default.name, "default"
        for language, value in self.configured_rulesets(report).items():
            found, problems = parse_ruleset_values(registry, [f"{language}={value}"])
            if not problems and language in found and language in choices:
                names[language], sources[language] = found[language].partition(":")[2], "config"
        found, _ = parse_ruleset_values(registry, list(session_rulesets))
        for language, qualified in found.items():
            if language in choices:
                names[language], sources[language] = qualified.partition(":")[2], "ui --ruleset"
        return names, sources, choices

    def config_values(self, report: CheckReport | None, global_history: bool = True, session_rulesets: Sequence[str] = ()) -> ConfigValues:
        """
            Values the configuration gives to the run fields (ui/04 section 2.3).

            Parameters
            ----------
            report : CheckReport | None
                Report of the last run (its configuration), None for the defaults.
            global_history : bool
                Whether the global configuration allows history.
            session_rulesets : Sequence[str]
                `jccs ui --ruleset` values (the base of the Ruleset fields).

            Returns
            ----------
            ConfigValues
                The values.
        """
        from sources.configs.project import ProjectConfig

        sets, set_sources, set_choices = self.ruleset_values(report, session_rulesets)
        if report is None:
            return ConfigValues(history=global_history, rulesets=MappingProxyType(sets), ruleset_sources=MappingProxyType(set_sources),
                                ruleset_choices=MappingProxyType(set_choices))
        config: Any = report.config
        default: Any = ProjectConfig()
        set_keys: set[str] = set()
        pairs: dict[str, str] = {"include": "include", "exclude": "exclude", "fail_on": "fail_on", "strict": "strict_heuristics",
                                 "max_errors": "max_errors", "cache": "cache", "cache_dir": "cache_dir", "explain": "explain", "group_by": "group_by"}
        for name, attribute in pairs.items():
            if getattr(config, attribute) != getattr(default, attribute):
                set_keys.add(name)
        limits: str | None = None
        if config.limits.active:
            limited: str = ", ".join(f"{level.value} {maximum}" for level, maximum in sorted(config.limits.maxima.items(), key=lambda pair: -SEVERITY_NAMES_ASCENDING.index(pair[0].value)))
            limits = f"Limits ({config.limits.name or 'limits'}): {limited}"
        return ConfigValues(
            include=tuple(config.include), exclude=tuple(config.exclude), fail_on=config.fail_on.value,
            strict=bool(config.strict_heuristics), max_errors=int(config.max_errors), cache=bool(config.cache),
            cache_dir=Path(config.cache_dir).as_posix(), explain=bool(config.explain), group_by=str(config.group_by),
            history=bool(config.history) and global_history, limits=limits, source=config.source or "defaults",
            set_keys=frozenset(set_keys), rulesets=MappingProxyType(sets), ruleset_sources=MappingProxyType(set_sources),
            ruleset_choices=MappingProxyType(set_choices), baseline=str(config.baseline or ""),
        )

    def outcome_preview(self, report: CheckReport | None, fail_on: str, max_errors: int, strict: bool) -> tuple[bool, int, str] | None:
        """
            Verdict of the current report with other outcome settings, without a run (ui/04 UIK-28).

            Parameters
            ----------
            report : CheckReport | None
                Analysed report.
            fail_on : str
                Failure threshold.
            max_errors : int
                Error budget.
            strict : bool
                Whether heuristic findings count.

            Returns
            ----------
            tuple[bool, int, str] | None
                (passed, counted, reason), None without a report.
        """
        from sources.engine.outcome import describe_outcome
        from sources.enums import SeverityLevel

        if report is None:
            return None
        outcome: Any = describe_outcome(report.result.diagnostics, fail_on=SeverityLevel(fail_on), max_errors=max_errors,
                                        strict_heuristics=strict, limits=report.config.limits)
        return outcome.exit_code is ExitCode.OK, outcome.counted, outcome.reason

    @staticmethod
    def limits_rows(model: ReportModel) -> list[tuple[str, int, int, bool]]:
        """
            Rows of the limits panel: (severity, findings, tolerated, over), most severe first.

            Parameters
            ----------
            model : ReportModel
                The model.

            Returns
            ----------
            list[tuple[str, int, int, bool]]
                The rows.
        """
        verdict: Any = model.limits
        if verdict is None:
            return []
        return [(level.value, count, maximum, count > maximum) for level, count, maximum in verdict.ratios()]

    @staticmethod
    def limits_sentence(model: ReportModel) -> str | None:
        """
            `Epitech TA would reject this project: major 6/4.` (plan 08 section 9.1).

            Parameters
            ----------
            model : ReportModel
                The model.

            Returns
            ----------
            str | None
                The sentence, None without limits.
        """
        from sources.engine.outcome import limits_sentence

        return limits_sentence(model.limits) if model.limits is not None else None

    def explanation(self, report: CheckReport | None, rule_id: str) -> Explanation | None:
        """
            Short explanation of a rule, cached per report and rule (plan 17 section 11).

            Parameters
            ----------
            report : CheckReport | None
                Report (its catalog).
            rule_id : str
                Rule id or internal code.

            Returns
            ----------
            Explanation | None
                The explanation, None when the rule has no text.
        """
        if report is None:
            return None
        key: tuple[int, str] = (id(report.catalog), rule_id)
        if key in self._explanations:
            return self._explanations[key]
        from sources.explain.build import short_explanations

        shorts: Any = short_explanations(report.catalog, [rule_id])
        short: Any = shorts.get(rule_id)
        rule: Any = report.catalog.rules.get(rule_id)
        if short is None and rule is None:
            return None
        result: Explanation = Explanation(rule.title if rule is not None else rule_id, short.lead if short else (rule.summary if rule else ""),
                                          short.rationale if short else "", short.advice if short else "")
        self._explanations[key] = result
        return result

    def catalog(self, report: CheckReport | None) -> list[RuleEntry]:
        """
            Rules of the catalog of a report, sorted by category and name.

            Parameters
            ----------
            report : CheckReport | None
                Report.

            Returns
            ----------
            list[RuleEntry]
                The rules.
        """
        from sources.configs.project import default_text
        from sources.enums import RuleStatus

        if report is None:
            return []
        active: set[str] = {bound.rule.id for bound in report.plan.rules} | {bound.rule.id for bound in report.plan.dormant}
        run_sets: frozenset[str] = report.plan.rulesets.qualified if report.plan.rulesets is not None else frozenset()
        entries: list[RuleEntry] = []
        for rule in sorted(report.catalog.rules.values(), key=lambda item: (item.package, item.ruleset or "", item.category, item.name)):
            tags: list[str] = []
            enabled: bool = rule.id in active
            if not rule.custom and rule.qualified_set not in run_sets and rule.id not in active:
                enabled = rule.status is not RuleStatus.PREVIEW
            if not enabled:
                tags.append("off")
            if rule.status is RuleStatus.PREVIEW:
                tags.append("preview")
            if not rule.builtin:
                tags.append("custom")
            arguments: dict[str, str] = {}
            for name, spec in rule.arguments.items():
                try:
                    arguments[name] = default_text(spec)
                except Exception:
                    arguments[name] = str(spec.default)
            entries.append(RuleEntry(rule.id, rule.category, rule.name, rule.code, rule.title, enabled, tuple(tags), MappingProxyType(arguments),
                                     rule.language, rule.qualified_set, tuple(rule.rulesets)))
        return entries

    @staticmethod
    def selector_error(report: CheckReport | None, selector: str) -> str | None:
        """
            Inline error of a rule selector typed in the run panel (ui/10 E47).

            Parameters
            ----------
            report : CheckReport | None
                Report (its catalog), None to accept everything.
            selector : str
                Rule id, alias, code or category.

            Returns
            ----------
            str | None
                `Unknown rule '<selector>'. Did you mean <close match>?`, None when known.
        """
        from sources.errors.base import JccsError

        if report is None:
            return None
        from sources.errors.base import error_message
        from sources.errors.config import BareRuleIdError

        try:
            report.catalog.resolve(selector, selection=report.plan.rulesets)
        except BareRuleIdError as error:
            return error_message(error)
        except JccsError:
            known: list[str] = [*report.catalog.rules, *(rule.code for rule in report.catalog.rules.values())]
            close: list[str] = difflib.get_close_matches(selector, known, n=1)
            return f"Unknown rule '{selector}'." + (f" Did you mean {close[0]}?" if close else "")
        return None

    @staticmethod
    def resolve_rule(report: CheckReport | None, selector: str) -> str | None:
        """
            Rule id of a code, alias or id.

            Parameters
            ----------
            report : CheckReport | None
                Report (its catalog).
            selector : str
                The selector.

            Returns
            ----------
            str | None
                The rule id, None when it names no single rule.
        """
        from sources.errors.base import JccsError

        if report is None:
            return None
        for rule in report.catalog.rules.values():
            if rule.code == selector or rule.id == selector:
                return rule.id
        try:
            return report.catalog.get(selector, selection=report.plan.rulesets).id
        except JccsError:
            return None

    @staticmethod
    def override_error(report: CheckReport | None, rule_id: str, argument: str, value: str) -> str | None:
        """
            Inline error of an override value, with the `ArgumentSpec` of the argument (same validator as the rule
            files, ui/04 section 3.4).

            Parameters
            ----------
            report : CheckReport | None
                Report (its catalog).
            rule_id : str
                Rule id.
            argument : str
                Argument name.
            value : str
                Raw value.

            Returns
            ----------
            str | None
                The error, None when valid.
        """
        from sources.errors.base import JccsError, error_message

        if report is None:
            return None
        rule: Any = report.catalog.rules.get(rule_id)
        if rule is None:
            return f"Unknown rule '{rule_id}'."
        spec: Any = rule.arguments.get(argument)
        if spec is None:
            known: str = ", ".join(rule.arguments) or "none"
            return f"{rule.code} has no argument {argument} (arguments: {known})."
        try:
            spec.coerce(value)
        except (JccsError, ValueError, TypeError) as error:
            return error_message(error) if isinstance(error, JccsError) else str(error)
        return None

    @staticmethod
    def file_state(root: Path, path: str) -> tuple[int, int] | None:
        """
            `(st_mtime_ns, st_size)` of a project file (File screen change detection, ui/04 UIK-19); a stat, no JCCS
            code.

            Parameters
            ----------
            root : Path
                Project root.
            path : str
                Relative path.

            Returns
            ----------
            tuple[int, int] | None
                The state, None when the file is gone.
        """
        try:
            stat: os.stat_result = (root / path).stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    @staticmethod
    def source_text(report: CheckReport | None, path: str) -> tuple[str | None, str | None]:
        """
            Source of a file as the report analysed it (in memory), or why it is not shown (ui/10 E30, E31).

            Parameters
            ----------
            report : CheckReport | None
                Report.
            path : str
                Relative path.

            Returns
            ----------
            tuple[str | None, str | None]
                (text, problem): text None when not shown; problem `binary content`, `not valid UTF-8`...
        """
        if report is None:
            return None, "no report"
        source: Any = report.project.files.get(path)
        if source is None:
            return None, "not in the report"
        if source.skipped:
            return None, source.skipped
        if source.binary or b"\0" in source.raw:
            return None, "binary content"
        if source.decode_error:
            return source.text, "not valid UTF-8"
        return source.text, None

    # ------------------------------------------------------------------ jobs

    def read_file_body(self, root: Path, path: str) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job that reads a file of the project from disk (File screen after a change).

            Parameters
            ----------
            root : Path
                Project root.
            path : str
                Relative path.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is (text or None, problem or None, state).
        """
        def body(context: JobContext) -> JobResult:
            target: Path = root / path
            try:
                raw: bytes = target.read_bytes()
            except FileNotFoundError:
                return JobResult(ExitCode.OK, (None, "deleted", None))
            except OSError as error:
                return JobResult(ExitCode.OK, (None, f"cannot read: {error.strerror or error}", None))
            state: tuple[int, int] | None = self.file_state(root, path)
            if b"\0" in raw:
                return JobResult(ExitCode.OK, (None, "binary content", state))
            try:
                return JobResult(ExitCode.OK, (raw.decode("utf-8"), None, state))
            except UnicodeDecodeError:
                return JobResult(ExitCode.OK, (raw.decode("utf-8", "replace"), "not valid UTF-8", state))
        return body

    def ref_body(self, root: Path, ref: str) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job that checks a git ref and counts the files changed since it (ui/04 section 3.1).

            Parameters
            ----------
            root : Path
                Project root.
            ref : str
                `:staged` or a ref.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is (error or None, changed file count or None).
        """
        def body(context: JobContext) -> JobResult:
            from sources.errors.base import JccsError, error_message
            from sources.integrations.git.repository import changed_files, verify_ref

            env: Mapping[str, str] = context.services.env or None  # type: ignore[assignment]
            try:
                if ref != ":staged":
                    verify_ref(root, ref, env)
                count: int = len(changed_files(root, ref, env))
            except JccsError as error:
                message: str = error_message(error)
                return JobResult(ExitCode.OK, ("Unknown git ref" if "Unknown git ref" in message else message, None))
            return JobResult(ExitCode.OK, (None, count))
        return body

    def refs_body(self, root: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job listing the refs of the ref picker: `:staged`, `HEAD`, local branches by last commit,
            the newest tags, remote branches (ui/04 section 3.1).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a list of (ref, description).
        """
        def body(context: JobContext) -> JobResult:
            from sources.errors.base import JccsError
            from sources.integrations.git.repository import run_git

            env: Mapping[str, str] = context.services.env or None  # type: ignore[assignment]
            refs: list[tuple[str, str]] = [(":staged", "files in the index"), ("HEAD", "uncommitted changes")]
            queries: tuple[tuple[str, str, int], ...] = (("refs/heads", "branch", 0), ("refs/tags", "tag", REF_TAGS), ("refs/remotes", "remote branch", 0))
            for namespace, kind, limit in queries:
                try:
                    output: bytes = run_git(root, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", namespace, environment=env)
                except JccsError:
                    continue
                names: list[str] = [line for line in output.decode("utf-8", "replace").splitlines() if line and not line.endswith("/HEAD")]
                for name in names[:limit] if limit else names:
                    refs.append((name, kind))
            return JobResult(ExitCode.OK, refs)
        return body

    def files_preview_body(self, root: Path, config_file: Path | None, include: tuple[str, ...], exclude: tuple[str, ...]) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job counting the files a run would analyse with some globs: discovery and glob match, no
            analysis (ui/04 section 3.2).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Configuration file.
            include : tuple[str, ...]
                Run include globs.
            exclude : tuple[str, ...]
                Run exclude globs.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is (analysed, discovered) or an error text.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.project import load_project_config, load_project_config_file, resolve_config_argument
            from sources.engine.scanner import discover_files
            from sources.errors.base import JccsError, error_message
            from sources.utils.globs import match_any_glob

            try:
                config: Any = load_project_config_file(resolve_config_argument(config_file)) if config_file is not None else load_project_config(root / ".JCCS" if (root / ".JCCS").is_dir() else None)
                files: list[str] = discover_files(root, exclude=config.exclude + tuple(exclude), use_gitignore=config.use_gitignore)
            except JccsError as error:
                return JobResult(ExitCode.OK, error_message(error))
            patterns: tuple[str, ...] = config.include + tuple(include)
            total: list[str] = discover_files(root, exclude=config.exclude, use_gitignore=config.use_gitignore)
            kept: int = sum(1 for path in files if not patterns or match_any_glob(path, patterns))
            return JobResult(ExitCode.OK, (kept, len(total)))
        return body

    def trend_body(self, root: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job reading the counted findings of the last recorded full runs (Overview trend).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a list of (run id, started at, counted, score), oldest first.
        """
        def body(context: JobContext) -> JobResult:
            from sources.errors.base import JccsError
            from sources.insights.store import HistoryStore, global_directory, project_id

            try:
                directory: Path | None = global_directory(context.services.env)
                if directory is None:
                    return JobResult(ExitCode.OK, [])
                store: Any = HistoryStore.open_reader(directory)
                if store is None:
                    return JobResult(ExitCode.OK, [])
                try:
                    runs: list[Any] = store.runs(project_id(root.resolve()), limit=TREND_RUNS)
                finally:
                    store.close()
            except JccsError:
                return JobResult(ExitCode.OK, [])
            return JobResult(ExitCode.OK, [(run.id, run.record.started_at, run.record.counted, run.record.score) for run in reversed(runs)])
        return body

    def export_body(self, run: CheckRun, request: ExportRequest, *, clipboard: bool = False) -> Callable[[JobContext], JobResult]:
        """
            Body of an `export` job (ui/04 section 5.10): the report through the display pipeline of `check`
            (`hide_below`, `--since-last`), or restricted to some rows, rendered by `render_report` and written with
            `write_atomically` in the project root. A failed target does not stop the others.

            Parameters
            ----------
            run : CheckRun
                Result of the check.
            request : ExportRequest
                What to write.
            clipboard : bool
                Whether the single target is rendered for the clipboard instead of written.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is an ExportResult.
        """
        def body(context: JobContext) -> JobResult:
            from sources.engine.api import hide_below
            from sources.enums import GroupBy, ReportFormat, SeverityLevel
            from sources.errors.base import JccsError, error_message
            from sources.explain.build import short_explanations
            from sources.insights.since_last import compare_since_last
            from sources.outputs.registry import RenderOptions, render_report
            from sources.outputs.report import ReportView, write_atomically

            analysed: CheckReport | None = run.analysed
            if analysed is None:
                return JobResult(ExitCode.ENVIRONMENT, ExportResult(failed=tuple((target.path, "no report") for target in request.targets)))
            if request.indexes is None:
                report: CheckReport = hide_below(analysed, SeverityLevel(request.min_severity))
                if request.since_last:
                    report = compare_since_last(report, analysed, run.reference, run.partial, run.selection)
            else:
                kept: set[int] = set(request.indexes)
                diagnostics: tuple[Any, ...] = tuple(item for index, item in enumerate(analysed.result.diagnostics) if index in kept)
                report = replace(analysed, result=replace(analysed.result, diagnostics=diagnostics))
            if request.explain and not request.summary_only:
                rule_ids: set[str] = {item.rule_id for item in report.result.diagnostics} | {bound.rule.id for bound in report.plan.rules}
                view: ReportView = ReportView.build(report, short_explanations(report.catalog, rule_ids))
            else:
                view = ReportView.build(report)
            options: RenderOptions = RenderOptions(True, request.summary_only, request.max_annotations,
                                                   GroupBy(request.group_by) if request.group_by and request.group_by != "flat" else None, request.top)
            written: list[tuple[str, str, int]] = []
            failed: list[tuple[str, str]] = []
            text: str | None = None
            for target in request.targets:
                context.check_cancelled()
                content: str = render_report(view, ReportFormat(target.format), options)
                if clipboard:
                    text = content
                    break
                try:
                    destination: Path = analysed.root / target.path
                    if destination.is_dir():
                        raise IsADirectoryError(f"'{target.path}' is a directory")
                    write_atomically(destination, content)
                except JccsError as error:
                    failed.append((target.path, error_message(error)))
                    continue
                except OSError as error:
                    failed.append((target.path, str(error.strerror or error)))
                    continue
                written.append((target.path, target.format, len(report.result.diagnostics)))
            return JobResult(ExitCode.ENVIRONMENT if failed else ExitCode.OK, ExportResult(tuple(written), tuple(failed), text))
        return body

    @staticmethod
    def export_argv(base: Sequence[str], request: ExportRequest) -> tuple[str, ...]:
        """
            Equivalent command line of a `Report` export: the check line of the run settings with the export options
            and one `--report FORMAT:PATH` per target (ui/04 section 5.10).

            Parameters
            ----------
            base : Sequence[str]
                Check line of the run settings.
            request : ExportRequest
                The export.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = []
        skip: int = 0
        operands: list[str] = []
        tokens: list[str] = list(base)
        if "--" in tokens:
            position: int = tokens.index("--")
            operands = tokens[position:]
            tokens = tokens[:position]
        for index, token in enumerate(tokens):
            if skip:
                skip -= 1
                continue
            if token in ("--min-severity", "--group-by", "--top", "--max-annotations"):
                skip = 1
                continue
            if token in ("--since-last", "--summary-only", "--explain"):
                continue
            argv.append(token)
        if request.min_severity != "minor":
            argv += ["--min-severity", request.min_severity]
        if request.since_last:
            argv.append("--since-last")
        if request.summary_only:
            argv.append("--summary-only")
        else:
            if request.explain:
                argv.append("--explain")
            if any(target.format == "text" for target in request.targets):
                if request.group_by and request.group_by != "flat":
                    argv += ["--group-by", request.group_by]
                if request.top is not None and request.group_by and request.group_by != "flat":
                    argv += ["--top", str(request.top)]
        if request.max_annotations is not None and any(target.format == "github" for target in request.targets):
            argv += ["--max-annotations", str(request.max_annotations)]
        for target in request.targets:
            argv += ["--report", f"{target.format}:{target.path}"]
        return tuple(argv + operands)

    # ------------------------------------------------------------------ configuration writes (ui/04 sections 2.8 and 5.8)

    @staticmethod
    def config_file(root: Path, config_file: Path | None, report: CheckReport | None) -> Path:
        """
            Configuration file a write goes to: the `-c` file, the file of the report, or `.JCCS/jccs.ini`.

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                `-c` file or directory.
            report : CheckReport | None
                Report (its configuration source).

            Returns
            ----------
            Path
                The file.
        """
        from sources.configs.project import resolve_config_argument

        if config_file is not None:
            try:
                return resolve_config_argument(config_file)
            except Exception:
                return config_file
        if report is not None and report.config.source:
            return Path(report.config.source)
        return root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME

    @staticmethod
    def _apply_edits(editor: Any, report: CheckReport, edits: Sequence[tuple[str, ...]]) -> None:
        """
            Apply edits to a configuration text: `("set", section, key, value)`, `("list", section, key, item...)`,
            `("rule", rule id, argument, value)` through `rule_settings.set_setting`, `("disable", glob, rule id)`
            through `add_override_selector`.

            Parameters
            ----------
            editor : Any
                IniEditor.
            report : CheckReport
                Report (configuration and catalog).
            edits : Sequence[tuple[str, ...]]
                The edits.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.configs.rule_settings import add_override_selector, set_setting

        for edit in edits:
            kind: str = edit[0]
            if kind == "set":
                editor.set(edit[1], edit[2], edit[3])
            elif kind == "list":
                editor.set(edit[1], edit[2], list(edit[3:]))
            elif kind == "rule":
                set_setting(editor, report.config, report.catalog.rules[edit[1]], edit[2], edit[3])
            elif kind == "disable":
                add_override_selector(editor, edit[1], "disable", edit[2])

    def config_preview(self, path: Path, report: CheckReport | None, edits: Sequence[tuple[str, ...]]) -> tuple[list[str], str | None]:
        """
            Unified diff of some edits of a configuration file, without writing it (DiffPreviewModal); reads one small
            file.

            Parameters
            ----------
            path : Path
                The file.
            report : CheckReport | None
                Report.
            edits : Sequence[tuple[str, ...]]
                The edits.

            Returns
            ----------
            tuple[list[str], str | None]
                The diff lines, and the error that stops the write (None when it can be written).
        """
        from sources.configs.editor import IniEditor
        from sources.errors.base import JccsError, error_message

        if report is None:
            return [], "Run the check first."
        try:
            original: str = path.read_text(encoding="utf-8")
        except OSError as error:
            return [], f"Cannot read {path}: {error.strerror or error}."
        editor: Any = IniEditor(original)
        try:
            self._apply_edits(editor, report, edits)
        except (JccsError, KeyError) as error:
            return [], error_message(error) if isinstance(error, JccsError) else f"Unknown rule {error}."
        lines: list[str] = list(difflib.unified_diff(original.splitlines(), editor.text().splitlines(), str(path), str(path), lineterm=""))
        return lines, None

    def config_write_body(self, path: Path, report: CheckReport, edits: Sequence[tuple[str, ...]]) -> Callable[[JobContext], JobResult]:
        """
            Body of a `config-write` job: `edit_config_file` (validation by reload, original restored on failure,
            UI-08).

            Parameters
            ----------
            path : Path
                The file.
            report : CheckReport
                Report.
            edits : Sequence[tuple[str, ...]]
                The edits.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is None or the error text.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.configs.editor import edit_config_file
            from sources.errors.base import JccsError

            try:
                edit_config_file(path, lambda editor: self._apply_edits(editor, report, edits))
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, str(error.args[0]) if error.args else type(error).__name__)
            return JobResult(ExitCode.OK, None)
        return body


def group_rows(rows: Iterable[FindingRow], mode: str) -> list[tuple[str, str, list[FindingRow]]]:
    """
        Groups of the grouped Findings table (plan 08 section 4.4): `file` in natural path order, `rule` by most
        findings then code, `severity` fatal first; review items form one last group `To review`.

        Parameters
        ----------
        rows : Iterable[FindingRow]
            Rows, already sorted.
        mode : str
            `file`, `rule` or `severity`.

        Returns
        ----------
        list[tuple[str, str, list[FindingRow]]]
            (key, header label, rows) of each group, review group last.
    """
    findings: list[FindingRow] = []
    review: list[FindingRow] = []
    for row in rows:
        (review if row.review else findings).append(row)
    groups: dict[str, list[FindingRow]] = {}
    labels: dict[str, str] = {}
    for row in findings:
        if mode == "file":
            key, label = row.path, row.path
        elif mode == "rule":
            key, label = row.rule_id, f"{row.rule_code} {row.rule_id}"
        else:
            key, label = row.severity, row.severity.upper()
        groups.setdefault(key, []).append(row)
        labels[key] = label
    if mode == "file":
        order: list[str] = sorted(groups, key=natural_key)
    elif mode == "rule":
        order = sorted(groups, key=lambda key: (-len(groups[key]), groups[key][0].rule_code, key))
    else:
        order = [level for level in reversed(SEVERITY_NAMES_ASCENDING) if level in groups]
    result: list[tuple[str, str, list[FindingRow]]] = [(key, labels[key], groups[key]) for key in order]
    if review:
        result.append(("@review", "To review", review))
    return result


def rank_groups(groups: list[tuple[str, str, list[FindingRow]]], top: int | None) -> tuple[list[tuple[str, str, list[FindingRow]]], int]:
    """
        `--top N` (plan 08 section 4.5): keep the N largest groups, ranked by counted findings, then review items,
        then name; the kept groups stay in their display order. The review group is never cut.

        Parameters
        ----------
        groups : list[tuple[str, str, list[FindingRow]]]
            Groups in display order.
        top : int | None
            Groups kept, None for all.

        Returns
        ----------
        tuple[list[tuple[str, str, list[FindingRow]]], int]
            The kept groups and the number of hidden groups.
    """
    if top is None:
        return groups, 0
    regular: list[tuple[str, str, list[FindingRow]]] = [group for group in groups if group[0] != "@review"]
    review: list[tuple[str, str, list[FindingRow]]] = [group for group in groups if group[0] == "@review"]
    if len(regular) <= top:
        return groups, 0
    ranked: list[tuple[str, str, list[FindingRow]]] = sorted(
        regular, key=lambda group: (-sum(1 for row in group[2] if row.counted), -sum(1 for row in group[2] if row.review), group[1]))
    kept: set[str] = {group[0] for group in ranked[:top]}
    return [group for group in regular if group[0] in kept] + review, len(regular) - top


def natural_key(text: str) -> list[Any]:
    """
        Natural sort key: digit runs compare as numbers (`file2` before `file10`).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[Any]
            The key.
    """
    import re

    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def top_counts(rows: Iterable[FindingRow], limit: int = 5) -> tuple[list[tuple[str, str, int]], list[tuple[str, int]]]:
    """
        Rules and files with the most counted findings (Overview top lists).

        Parameters
        ----------
        rows : Iterable[FindingRow]
            Rows.
        limit : int
            Entries kept.

        Returns
        ----------
        tuple[list[tuple[str, str, int]], list[tuple[str, int]]]
            (code, title, count) of the top rules and (path, count) of the top files.
    """
    rules: Counter[str] = Counter()
    files: Counter[str] = Counter()
    titles: dict[str, tuple[str, str]] = {}
    for row in rows:
        if not row.counted:
            continue
        rules[row.rule_id] += 1
        files[row.path] += 1
        titles[row.rule_id] = (row.rule_code, row.title)
    top_rules: list[tuple[str, str, int]] = [(titles[rule][0], titles[rule][1], count) for rule, count in sorted(rules.items(), key=lambda pair: (-pair[1], titles[pair[0]][0]))[:limit]]
    top_files: list[tuple[str, int]] = sorted(files.items(), key=lambda pair: (-pair[1], natural_key(pair[0])))[:limit]
    return top_rules, top_files
