import string
import traceback
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext
from sources.analysis.source import SourceFile
from sources.constants import ANALYSIS_ERROR_CODE, ENCODING_CODE, FILE_SKIPPED_CODE, INTERNAL_ERROR_CODE, SYNTAX_ERROR_CODE
from sources.diagnostics.model import Diagnostic, Location
from sources.diagnostics.fingerprint import assign_fingerprints
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule
from sources.enums import Detection, Layer, ReportMode, SeverityLevel
from sources.rules.primitives.base import CheckRun, Finding


@dataclass(frozen=True, slots=True)
class RunResult:
    """
        Outcome of running a plan on a project.
        (dataclass)

        Attributes
        ----------
        diagnostics : tuple[Diagnostic, ...]
            Every diagnostic, sorted and de-duplicated.
        files_analyzed : tuple[str, ...]
            Files that were analysed.
        checks_run : int
            Number of (check, file set) executions.
        internal_errors : int
            Number of checks that crashed, plus the files whose analysis raised (`jccs/analysis-error`).
    """

    diagnostics: tuple[Diagnostic, ...]
    files_analyzed: tuple[str, ...]
    checks_run: int
    internal_errors: int


class _MessageValues(dict[str, Any]):
    """
        Placeholder values of a message; unknown placeholders are kept as written.
        (dict)

        Attributes
        ----------
        (none)
    """

    def __missing__(self, key: str) -> str:
        """
            Value of an unknown placeholder.

            Parameters
            ----------
            key : str
                Placeholder name.

            Returns
            ----------
            str
                The placeholder as written.
        """
        return "{" + key + "}"


def render_message(template: str, values: Mapping[str, Any]) -> str:
    """
        Fill a message template.

        Parameters
        ----------
        template : str
            The template, e.g. "{code}: '{name}' is too long".
        values : Mapping[str, Any]
            Placeholder values.

        Returns
        ----------
        str
            The message.
    """
    return string.Formatter().vformat(template, (), _MessageValues(values))


def _report_key(finding: Finding, mode: ReportMode) -> Any:
    """
        De-duplication key of a finding for a report mode.

        Parameters
        ----------
        finding : Finding
            The finding.
        mode : ReportMode
            The report mode.

        Returns
        ----------
        Any
            The key, or None when every finding is kept.
    """
    match mode:
        case ReportMode.ONCE_PER_LINE:
            return finding.path, finding.line
        case ReportMode.ONCE_PER_NODE:
            return finding.path, finding.node_key if finding.node_key is not None else (finding.line, finding.column)
        case ReportMode.ONCE_PER_FILE:
            return finding.path
    return None


def _to_diagnostic(bound: BoundCheck, arguments: Mapping[str, Any], finding: Finding) -> Diagnostic:
    """
        Turn a finding into a diagnostic (message, severity, review flag).

        Parameters
        ----------
        bound : BoundCheck
            The check that produced the finding.
        arguments : Mapping[str, Any]
            Effective arguments of the rule (message placeholders).
        finding : Finding
            The finding.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    rule = bound.rule
    values: dict[str, Any] = dict(arguments)
    values.update(finding.data)
    values.update({
        "code": rule.code,
        "check": bound.check.id,
        "path": finding.path,
        "line": finding.line,
        "column": finding.column,
        "name": finding.name if finding.name is not None else "",
        "value": finding.value if finding.value is not None else "",
        "limit": finding.limit if finding.limit is not None else "",
    })
    message: str = finding.message or render_message(bound.check.message or bound.primitive.default_message, values)
    data: dict[str, Any] = dict(finding.data)
    if finding.value is not None:
        data["value"] = finding.value
    if finding.limit is not None:
        data["limit"] = finding.limit
    return Diagnostic(
        rule_id=rule.id,
        check_id=bound.check.id,
        code=rule.code,
        severity=bound.severity,
        message=message,
        location=Location(finding.path, finding.line, finding.column, finding.end_line, finding.end_column),
        detection=bound.detection,
        review=bound.detection is not Detection.AUTOMATIC or finding.review,
        data=MappingProxyType(data),
        fix=bound.check.fix,
        fix_kind=bound.check.fix_kind,
        tags=rule.tags,
    )


def _internal_error(bound: BoundCheck, files: Iterable[SourceFile], error: BaseException, rule: BoundRule | None = None) -> Diagnostic:
    """
        Diagnostic reporting a crashed check (plan 03, section 7.2: failures are isolated per check).

        Parameters
        ----------
        bound : BoundCheck
            The check that crashed.
        files : Iterable[SourceFile]
            Files it was analysing.
        error : BaseException
            The exception.
        rule : BoundRule | None
            The bound rule of the check, which names the addon involved (plan 18, section 9.3).

        Returns
        ----------
        Diagnostic
            The `jccs/internal-error` diagnostic.
    """
    addon: str | None = rule.addon if rule is not None else None
    origin: str = f" (addon {addon})" if addon else ""
    report: str = f"; report it at {rule.addon_issues}" if addon and rule is not None and rule.addon_issues else ""
    data: dict[str, Any] = {"rule": bound.rule.id, "check": bound.check.id}
    paths: list[str] = [source.path for source in files]
    frame: str = traceback.format_exception_only(type(error), error)[-1].strip()
    return Diagnostic(
        rule_id=INTERNAL_ERROR_CODE,
        check_id=None,
        code=INTERNAL_ERROR_CODE,
        severity=SeverityLevel.FATAL,
        message=f"check '{bound.rule.id}:{bound.check.id}'{origin} crashed: {frame}{report}",
        location=Location(paths[0] if paths else ".", 1, 1),
        data=MappingProxyType({**data, "files": tuple(paths), **({"addon": addon} if addon else {})}),
    )


def _analysis_error(project: ProjectContext, source: SourceFile, error: BaseException) -> Diagnostic:
    """
        Diagnostic reporting a frontend that raised on a file (plan 20, section 6.3): the checks of the file are
        skipped, the other files are still checked, and the run exits INTERNAL.

        Parameters
        ----------
        project : ProjectContext
            The project (its language registry names the addon of the language).
        source : SourceFile
            The file.
        error : BaseException
            The exception the frontend raised.

        Returns
        ----------
        Diagnostic
            The `jccs/analysis-error` diagnostic.
    """
    registry: Any = project.languages
    origin: Any = registry.origin(source.language) if registry is not None and hasattr(registry, "origin") else None
    named: str = f" (addon {origin.addon} {origin.version})" if origin is not None else ""
    report: str = f"; report it at {origin.issues}" if origin is not None and origin.issues else ""
    frame: str = traceback.format_exception_only(type(error), error)[-1].strip()
    data: dict[str, Any] = {"language": source.language}
    if origin is not None:
        data.update({"addon": origin.addon, "version": origin.version})
    return Diagnostic(
        rule_id=ANALYSIS_ERROR_CODE,
        check_id=None,
        code=ANALYSIS_ERROR_CODE,
        severity=SeverityLevel.FATAL,
        message=f"the {source.language} frontend{named} raised on this file, so its checks were skipped: {frame}{report}",
        location=Location(source.path, 1, 1),
        data=MappingProxyType(data),
    )


def _analysed(project: ProjectContext, checks: Iterable[tuple[BoundCheck, tuple[SourceFile, ...]]]) -> dict[str, BaseException]:
    """
        Analyse, before any check runs, every file that a check needing tokens or more receives (plan 20, section
        6.2: a file is analysed only when a rule of its language needs it), and collect the files whose frontend raised.

        Parameters
        ----------
        project : ProjectContext
            The project.
        checks : Iterable[tuple[BoundCheck, tuple[SourceFile, ...]]]
            Every check of the run with the files it receives.

        Returns
        ----------
        dict[str, BaseException]
            The exception of every file whose analysis raised, by path.
    """
    wanted: dict[str, SourceFile] = {}
    for bound, files in checks:
        if bound.primitive.required_layer(bound.check) >= Layer.TOKENS:
            wanted.update((source.path, source) for source in files)
    failures: dict[str, BaseException] = {}
    for path in sorted(wanted):
        if path in project.units:
            continue
        project.language_unit(path)
        failure: BaseException | None = project.analysis_failure(path)
        if failure is not None:
            failures[path] = failure
    return failures


def _syntax_regions(project: ProjectContext, source: SourceFile) -> Sequence[Any]:
    """
        Regions of a file its frontend could not parse (plan 20, section 6.3): the error nodes of a C unit, and for
        another language `LanguageFrontend.syntax_errors` of its unit. The unit is built here when needed; a frontend
        that raises gives no region (the file gets `jccs/analysis-error` instead).

        Parameters
        ----------
        project : ProjectContext
            The project.
        source : SourceFile
            The file.

        Returns
        ----------
        Sequence[Any]
            The regions, first one first (empty for `other` files and languages without a frontend).
    """
    unit: Any = project.unit(source.path)
    if unit is not None:
        return unit.errors
    frontend: Any = project.frontend(source.language)
    if frontend is None:
        return ()
    unit = project.language_unit(source.path)
    return frontend.syntax_errors(unit) if unit is not None else ()


def _file_diagnostics(project: ProjectContext, source: SourceFile, layer: Layer) -> list[Diagnostic]:
    """
        Internal diagnostics about a file itself (skipped, invalid UTF-8, partially parsed).

        Parameters
        ----------
        project : ProjectContext
            The project.
        source : SourceFile
            The file.
        layer : Layer
            Highest layer used by the rules of the file's language (syntax errors matter only for syntax checks).

        Returns
        ----------
        list[Diagnostic]
            The diagnostics.
    """
    diagnostics: list[Diagnostic] = []
    if source.skipped is not None:
        diagnostics.append(Diagnostic(FILE_SKIPPED_CODE, None, FILE_SKIPPED_CODE, SeverityLevel.INFO, f"file not analysed: {source.skipped}", Location(source.path, 1, 1)))
    if source.decode_error:
        diagnostics.append(Diagnostic(ENCODING_CODE, None, ENCODING_CODE, SeverityLevel.MINOR, "file is not valid UTF-8", Location(source.path, 1, 1)))
    errors: Sequence[Any] = _syntax_regions(project, source) if layer >= Layer.SYNTAX or source.path in project.units else ()
    if errors and layer >= Layer.SYNTAX:
        first = errors[0]
        count: int = len(errors)
        diagnostics.append(Diagnostic(
            SYNTAX_ERROR_CODE, None, SYNTAX_ERROR_CODE, SeverityLevel.INFO,
            f"{count} region(s) could not be parsed; syntax checks skip them",
            Location(source.path, first.line, first.column, first.end_line, first.end_column),
            data=MappingProxyType({"regions": count}),
        ))
    return diagnostics


def _run_check(bound: BoundCheck, rule: BoundRule, project: ProjectContext, files: tuple[SourceFile, ...]) -> tuple[list[Diagnostic], bool]:
    """
        Run one check on a set of files and convert its findings.

        Parameters
        ----------
        bound : BoundCheck
            The check.
        rule : BoundRule
            Its bound rule (effective arguments).
        project : ProjectContext
            The whole project.
        files : tuple[SourceFile, ...]
            Files to analyse.

        Returns
        ----------
        tuple[list[Diagnostic], bool]
            The diagnostics, and whether the check crashed.
    """
    run: CheckRun = CheckRun(project, files, bound.parameters, bound.check.selection, bound.check, bound.rule)
    allowed: set[str] = {source.path for source in files}
    try:
        findings: list[Finding] = [finding for finding in bound.primitive.run(run) if finding.path in allowed]
    except Exception as error:
        return [_internal_error(bound, files, error, rule)], True
    seen: set[Any] = set()
    diagnostics: list[Diagnostic] = []
    for finding in findings:
        key: Any = _report_key(finding, bound.check.report)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        diagnostics.append(_to_diagnostic(bound, rule.arguments, finding))
    return diagnostics, False


def execute_plan(
        plan: ActivePlan,
        project: ProjectContext,
        targets: Iterable[str] | None = None,
        *,
        include: Callable[[BoundCheck], bool] | None = None,
        file_diagnostics: bool = True,
) -> tuple[list[Diagnostic], tuple[str, ...], int, int]:
    """
        Run the active checks on the files to analyse, without merging the diagnostics (see `run_plan`).

        Parameters
        ----------
        plan : ActivePlan
            What to run.
        project : ProjectContext
            The whole project, loaded in memory.
        targets : Iterable[str] | None
            Files to analyse (relative paths); None analyses every file of the project.
        include : Callable[[BoundCheck], bool] | None
            Only the checks it accepts run (None: every check).
        file_diagnostics : bool
            Whether the internal diagnostics about the files themselves (skipped, invalid UTF-8, syntax errors,
            analysis errors) are produced; they parse every C/H target. A file whose analysis raised is never checked.

        Returns
        ----------
        tuple[list[Diagnostic], tuple[str, ...], int, int]
            The raw diagnostics, the files analysed (sorted), the number of (check, file set) executions and the
            number of checks that crashed plus the files whose analysis raised.
    """
    paths: list[str] = sorted(set(targets)) if targets is not None else list(project.files)
    sources: list[SourceFile] = [project.files[path] for path in paths if path in project.files]
    diagnostics: list[Diagnostic] = []
    checks_run: int = 0
    internal_errors: int = 0
    if file_diagnostics:
        layers: dict[str, Layer] = {}
        for source in sources:
            if source.language not in layers:
                layers[source.language] = plan.language_layer(source.language) if source.language else Layer.REPOSITORY
            diagnostics.extend(_file_diagnostics(project, source, layers[source.language]))
    selected: list[tuple[BoundRule, BoundCheck, tuple[SourceFile, ...]]] = []
    for rules, active in ((plan.rules, True), (plan.dormant, False)):
        for rule in rules:
            for bound in rule.checks:
                if include is not None and not include(bound):
                    continue
                files: tuple[SourceFile, ...] = tuple(
                    source for source in sources
                    if source.kind in bound.file_kinds and rule.accepts(source.path) and plan.check_enabled_for(bound, source.path, active)
                )
                if files:
                    selected.append((rule, bound, files))
    failures: dict[str, BaseException] = _analysed(project, ((bound, files) for _, bound, files in selected))
    for rule, bound, files in selected:
        kept: tuple[SourceFile, ...] = tuple(source for source in files if source.path not in failures)
        if not kept:
            continue
        produced, crashed = _run_check(bound, rule, project, kept)
        checks_run += 1
        internal_errors += int(crashed)
        diagnostics.extend(produced)
    if file_diagnostics:
        for source in sources:
            failure: BaseException | None = failures.get(source.path) or project.analysis_failure(source.path)
            if failure is not None:
                diagnostics.append(_analysis_error(project, source, failure))
                internal_errors += 1
    return diagnostics, tuple(source.path for source in sources), checks_run, internal_errors


def finish_diagnostics(project: ProjectContext, diagnostics: Iterable[Diagnostic]) -> tuple[Diagnostic, ...]:
    """
        Final form of the diagnostics of a run: de-duplicated (same rule, check, location and message), sorted,
        with their fingerprints.

        Parameters
        ----------
        project : ProjectContext
            The project (line texts of the fingerprints).
        diagnostics : Iterable[Diagnostic]
            Raw diagnostics, in any order.

        Returns
        ----------
        tuple[Diagnostic, ...]
            The diagnostics.
    """
    unique: dict[tuple[Any, ...], Diagnostic] = {}
    for diagnostic in diagnostics:
        unique.setdefault((diagnostic.rule_id, diagnostic.check_id, diagnostic.location, diagnostic.message), diagnostic)
    ordered: list[Diagnostic] = sorted(unique.values(), key=Diagnostic.sort_key)
    return assign_fingerprints(ordered, lambda path, line: _line_text(project, path, line))


def run_plan(plan: ActivePlan, project: ProjectContext, targets: Iterable[str] | None = None) -> RunResult:
    """
        Run every active check on the files to analyse. Every check receives the whole project context and
        the files it must analyse (filtered by file kind, rule include/exclude and path overrides).

        Parameters
        ----------
        plan : ActivePlan
            What to run.
        project : ProjectContext
            The whole project, loaded in memory.
        targets : Iterable[str] | None
            Files to analyse (relative paths); None analyses every file of the project.

        Returns
        ----------
        RunResult
            Sorted, de-duplicated diagnostics and counters.
    """
    diagnostics, analysed, checks_run, internal_errors = execute_plan(plan, project, targets)
    return RunResult(finish_diagnostics(project, diagnostics), analysed, checks_run, internal_errors)


def _line_text(project: ProjectContext, path: str, number: int) -> str:
    """
        Text of a project line, for fingerprints.

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            File, relative POSIX path.
        number : int
            1-based line number.

        Returns
        ----------
        str
            The line text, or "" when the file or the line does not exist.
    """
    source: SourceFile | None = project.files.get(path)
    if source is None or not 1 <= number <= len(source.lines):
        return ""
    return source.line(number).text
