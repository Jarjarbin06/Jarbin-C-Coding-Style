import string
import traceback
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext
from sources.analysis.source import SourceFile
from sources.constants import (
    ANALYSIS_ERROR_CODE,
    ENCODING_CODE,
    FILE_SKIPPED_CODE,
    INTERNAL_ERROR_CODE,
    OTHER_KIND,
    PROGRESS_CHECK_UNIT,
    PROGRESS_FINDING_BATCH,
    PROGRESS_FINDING_UNIT,
    PROGRESS_FINISHING,
    PROGRESS_PROJECT_RULES,
    SYNTAX_ERROR_CODE,
    WIDE_ENCODING_BOMS,
)
from sources.diagnostics.model import Diagnostic, Location
from sources.diagnostics.fingerprint import assign_fingerprints
from sources.diagnostics.directives import DirectiveFile
from sources.diagnostics.suppression import apply_suppressions, file_directives, remember_directives
from sources.engine.budget import RunBudget
from sources.engine.memory import checkpoint
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, CheckSelection
from sources.engine.progress import StepCallback
from sources.enums import Detection, Layer, ReportMode, SeverityLevel
from sources.rules.primitives.base import CheckRun, Finding


# Checks whose findings for one file depend on the other files analysed in the same run, as (primitive kind,
# target): `naming` on `path_component` reports each directory once, on the first analysed file inside it. They are
# never cached: they run on every analysed file at each run (cheap, no parsing) (plan 09, section 8).
FILE_SET_CHECKS: frozenset[tuple[str, str]] = frozenset({("naming", "path_component")})


@dataclass(frozen=True, slots=True)
class RunResult:
    """
        Outcome of running a plan on a project.
        (dataclass)

        Attributes
        ----------
        diagnostics : tuple[Diagnostic, ...]
            Every diagnostic that is not suppressed (hygiene diagnostics of the directives included), sorted and
            de-duplicated.
        files_analyzed : tuple[str, ...]
            Files that were analysed.
        checks_run : int
            Number of checks run on at least one file.
        internal_errors : int
            Number of checks that crashed, plus the files whose analysis raised (`jccs/analysis-error`).
        suppressed : tuple[Diagnostic, ...]
            Diagnostics an inline directive suppresses (plan 25), sorted: never counted, never fixed, shown on
            request only.
    """

    diagnostics: tuple[Diagnostic, ...]
    files_analyzed: tuple[str, ...]
    checks_run: int
    internal_errors: int
    suppressed: tuple[Diagnostic, ...] = ()

    @classmethod
    def split(cls, diagnostics: Iterable[Diagnostic], files_analyzed: tuple[str, ...], checks_run: int, internal_errors: int) -> "RunResult":
        """
            Result whose suppressed diagnostics are kept apart from the others.

            Parameters
            ----------
            diagnostics : Iterable[Diagnostic]
                Final diagnostics of the run (`finish_diagnostics`).
            files_analyzed : tuple[str, ...]
                Files that were analysed.
            checks_run : int
                Number of checks run.
            internal_errors : int
                Number of crashes.

            Returns
            ----------
            RunResult
                The result.
        """
        items: tuple[Diagnostic, ...] = tuple(diagnostics)
        return cls(tuple(item for item in items if item.suppressed is None), files_analyzed, checks_run, internal_errors,
                   tuple(item for item in items if item.suppressed is not None))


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


# Conversions of a message placeholder (`{name!r}`) the compiled templates apply themselves; another one goes
# through `string.Formatter`.
_CONVERSIONS: dict[str | None, Callable[[Any], Any]] = {None: lambda value: value, "s": str, "r": repr, "a": ascii}


@lru_cache(maxsize=None)
def compile_message(template: str) -> tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...] | None:
    """
        Parse a message template once (plan 26, SPEED-06): its literal parts and its placeholders.

        Parameters
        ----------
        template : str
            The template, e.g. "{code}: '{name}' is too long".

        Returns
        ----------
        tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...] | None
            (literal text, placeholder name or None, format spec, conversion) per part; None when a placeholder is
            not a plain name (attribute, index, positional, nested spec, unknown conversion) or the template is
            malformed: `render_message` then uses `string.Formatter`, which gives the same text or error as before.
    """
    parts: list[tuple[str, str | None, str, Callable[[Any], Any]]] = []
    try:
        for literal, name, spec, conversion in string.Formatter().parse(template):
            if name is None:
                parts.append((literal, None, "", _CONVERSIONS[None]))
                continue
            if not name.isidentifier() or "{" in (spec or "") or conversion not in _CONVERSIONS:
                return None
            parts.append((literal, name, spec or "", _CONVERSIONS[conversion]))
    except ValueError:
        return None
    return tuple(parts)


def _fill(parts: tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...], lookup: Callable[[str], Any]) -> str:
    """
        Fill a compiled template.

        Parameters
        ----------
        parts : tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...]
            The template, from `compile_message`.
        lookup : Callable[[str], Any]
            Value of a placeholder; "{name}" for an unknown one.

        Returns
        ----------
        str
            The message.
    """
    pieces: list[str] = []
    for literal, name, spec, convert in parts:
        pieces.append(literal)
        if name is not None:
            pieces.append(format(convert(lookup(name)), spec))
    return "".join(pieces)


def render_message(template: str, values: Mapping[str, Any]) -> str:
    """
        Fill a message template; unknown placeholders are kept as written.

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
    parts: tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...] | None = compile_message(template)
    if parts is None:
        return string.Formatter().vformat(template, (), _MessageValues(values))
    return _fill(parts, lambda name: values[name] if name in values else "{" + name + "}")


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


def _finding_value(bound: BoundCheck, arguments: Mapping[str, Any], finding: Finding, name: str) -> Any:
    """
        Value of one message placeholder for a finding: its own fields first, then its data, then the rule
        arguments (the precedence of `_finding_values`).

        Parameters
        ----------
        bound : BoundCheck
            The check that produced the finding.
        arguments : Mapping[str, Any]
            Effective arguments of the rule.
        finding : Finding
            The finding.
        name : str
            The placeholder.

        Returns
        ----------
        Any
            The value, or "{name}" when nothing gives one.
    """
    match name:
        case "code":
            return bound.rule.code
        case "check":
            return bound.check.id
        case "path":
            return finding.path
        case "line":
            return finding.line
        case "column":
            return finding.column
        case "name":
            return finding.name if finding.name is not None else ""
        case "value":
            return finding.value if finding.value is not None else ""
        case "limit":
            return finding.limit if finding.limit is not None else ""
    if name in finding.data:
        return finding.data[name]
    if name in arguments:
        return arguments[name]
    return "{" + name + "}"


def _finding_values(bound: BoundCheck, arguments: Mapping[str, Any], finding: Finding) -> dict[str, Any]:
    """
        Every placeholder value of a finding: rule arguments, overridden by the finding data, overridden by the
        fields of the finding.

        Parameters
        ----------
        bound : BoundCheck
            The check that produced the finding.
        arguments : Mapping[str, Any]
            Effective arguments of the rule.
        finding : Finding
            The finding.

        Returns
        ----------
        dict[str, Any]
            The values.
    """
    values: dict[str, Any] = dict(arguments)
    values.update(finding.data)
    values.update({
        "code": bound.rule.code,
        "check": bound.check.id,
        "path": finding.path,
        "line": finding.line,
        "column": finding.column,
        "name": finding.name if finding.name is not None else "",
        "value": finding.value if finding.value is not None else "",
        "limit": finding.limit if finding.limit is not None else "",
    })
    return values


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
    message: str = finding.message
    if not message:
        template: str = bound.check.message or bound.primitive.default_message
        parts: tuple[tuple[str, str | None, str, Callable[[Any], Any]], ...] | None = compile_message(template)
        if parts is None:
            message = render_message(template, _finding_values(bound, arguments, finding))
        else:
            message = _fill(parts, lambda name: _finding_value(bound, arguments, finding, name))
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


def spans_files(bound: BoundCheck) -> bool:
    """
        Whether the findings of a check for one file depend on the other files analysed with it (FILE_SET_CHECKS).

        Parameters
        ----------
        bound : BoundCheck
            The check.

        Returns
        ----------
        bool
            True for a check that runs on the whole file set at once (never per file, never cached).
    """
    target: str = bound.check.selection.target or (bound.primitive.targets[0] if bound.primitive.targets else "")
    return (bound.primitive.kind, target) in FILE_SET_CHECKS


def _analyse(project: ProjectContext, path: str) -> BaseException | None:
    """
        Analyse a file before the checks that need its tokens or more run on it (plan 20, section 6.2: a file is
        analysed only when a rule of its language needs it).

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            The file.

        Returns
        ----------
        BaseException | None
            The exception its frontend raised, None when the analysis worked.
    """
    if path not in project.units:
        project.language_unit(path)
    return project.analysis_failure(path)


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
        Internal diagnostics about a file itself (skipped, invalid UTF-8, partially parsed); a source file with binary
        content gets a minor `jccs/file-skipped`, or `jccs/encoding` when it is UTF-16 or UTF-32 text (plan 37,
        HARDEN-12), so that it never passes silently.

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
    if source.binary and source.skipped is None and source.kind != OTHER_KIND:
        encoding: str | None = next((name for bom, name in WIDE_ENCODING_BOMS if source.raw.startswith(bom)), None)
        if encoding is not None:
            diagnostics.append(Diagnostic(ENCODING_CODE, None, ENCODING_CODE, SeverityLevel.MINOR, f"file is {encoding} text, not UTF-8; it is not checked",
                                          Location(source.path, 1, 1)))
        else:
            diagnostics.append(Diagnostic(FILE_SKIPPED_CODE, None, FILE_SKIPPED_CODE, SeverityLevel.MINOR,
                                          "file not analysed: binary content (NUL bytes) in a source file", Location(source.path, 1, 1)))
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


def _run_check(bound: BoundCheck, rule: BoundRule, project: ProjectContext, files: tuple[SourceFile, ...],
               lost: Callable[[], tuple[SourceFile, ...]] | None = None) -> tuple[list[Diagnostic], bool]:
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
        lost : Callable[[], tuple[SourceFile, ...]] | None
            Gives the other files the check will not run on if it crashes now, named by the `jccs/internal-error`
            diagnostic (called on a crash only).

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
        return [_internal_error(bound, files + (lost() if lost is not None else ()), error, rule)], True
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


@dataclass(slots=True)
class FileLoop:
    """
        Run state of the per-file part of `execute_plan`, shared by the serial loop and the workers of the process
        pool (`sources/engine/pool.py`, plan 26 section 5.2).
        (dataclass)

        Attributes
        ----------
        plan : ActivePlan
            What runs.
        project : ProjectContext
            The whole project.
        selected : list[tuple[BoundRule, BoundCheck, tuple[SourceFile, ...]]]
            Every check that runs, with its rule and the files it runs on (path order).
        per_file : dict[str, list[int]]
            Indexes (in `selected`) of the checks that run file by file on each path.
        analysed : set[str]
            Paths analysed before their checks run (a check needs their tokens or more).
        file_diagnostics : bool
            Whether the internal diagnostics about the files themselves are produced.
        layers : dict[str, Layer]
            Highest layer of the rules of each language, filled on demand.
        kept : frozenset[str]
            Paths whose analysis stays after their file is done: a check spanning the file set needs their tokens
            or more (`spans_files`). The analysis of every other file is dropped once it is done (plan 26, section 6).
        directives : bool
            Whether each file's inline directives are read while its analysis is in memory, for the finishing of the
            run (`remember_directives`, plan 36 POLISH-02): the loop gives the file diagnostics and the plan honours
            directives.
        deadline : float | None
            `time.monotonic` value past which a worker checks no more file of its batch (`check --timeout`, plan 37
            HARDEN-42), or None without a budget.
    """

    plan: ActivePlan
    project: ProjectContext
    selected: list[tuple[BoundRule, BoundCheck, tuple[SourceFile, ...]]]
    per_file: dict[str, list[int]]
    analysed: set[str]
    file_diagnostics: bool
    layers: dict[str, Layer]
    kept: frozenset[str] = frozenset()
    directives: bool = False
    deadline: float | None = None


def check_file(loop: FileLoop, source: SourceFile, failures: dict[str, BaseException], skip: Callable[[int], bool],
               lost: Callable[[tuple[SourceFile, ...]], tuple[SourceFile, ...]] | None) -> tuple[list[tuple[int | None, Diagnostic]], list[int], list[int]]:
    """
        Process one file of `execute_plan`: analyse it when a check needs it, give its internal diagnostics, run
        every check that runs on it file by file, then drop its analysis (`ProjectContext.release`) unless a check
        spanning the file set needs it (`FileLoop.kept`).

        Parameters
        ----------
        loop : FileLoop
            The run state.
        source : SourceFile
            The file.
        failures : dict[str, BaseException]
            Files whose analysis raised; the file is added when its analysis raises.
        skip : Callable[[int], bool]
            Whether a check (index in `loop.selected`) must not run on this file (it crashed before).
        lost : Callable[[tuple[SourceFile, ...]], tuple[SourceFile, ...]] | None
            Gives, from the files of a check, the other files it will not run on if it crashes on this file (named by
            its `jccs/internal-error`); None names this file only.

        Returns
        ----------
        tuple[list[tuple[int | None, Diagnostic]], list[int], list[int]]
            The diagnostics in production order, each with the index of the check that produced it (None for an
            internal diagnostic about the file), the checks run on the file and the checks that crashed on it.
    """
    project: ProjectContext = loop.project
    items: list[tuple[int | None, Diagnostic]] = []
    ran: list[int] = []
    crashed: list[int] = []
    if source.path in loop.analysed:
        failure: BaseException | None = _analyse(project, source.path)
        if failure is not None:
            failures[source.path] = failure
    if loop.file_diagnostics:
        if source.language not in loop.layers:
            loop.layers[source.language] = loop.plan.language_layer(source.language) if source.language else Layer.REPOSITORY
        items.extend((None, item) for item in _file_diagnostics(project, source, loop.layers[source.language]))
    if source.path not in failures:
        for index in loop.per_file.get(source.path, ()):
            if skip(index):
                continue
            rule, bound, files = loop.selected[index]
            produced, crash = _run_check(bound, rule, project, (source,), (lambda files=files: lost(files)) if lost is not None else None)
            ran.append(index)
            if crash:
                crashed.append(index)
            items.extend((index, item) for item in produced)
    if loop.directives:
        remember_directives(project, source.path)
    if source.path not in loop.kept:
        project.release(source.path)
    return items, ran, crashed


def analysis_error_of(project: ProjectContext, source: SourceFile, failures: Mapping[str, BaseException]) -> Diagnostic | None:
    """
        `jccs/analysis-error` of a file whose frontend raised during the run, if any.

        Parameters
        ----------
        project : ProjectContext
            The project.
        source : SourceFile
            The file.
        failures : Mapping[str, BaseException]
            Files whose analysis raised before their checks.

        Returns
        ----------
        Diagnostic | None
            The diagnostic, or None.
    """
    failure: BaseException | None = failures.get(source.path) or project.analysis_failure(source.path)
    return _analysis_error(project, source, failure) if failure is not None else None


def build_file_loop(plan: ActivePlan, project: ProjectContext, sources: Sequence[SourceFile], chooser: CheckSelection, allowed: Sequence[bool],
                    file_diagnostics: bool) -> FileLoop:
    """
        Run state of the per-file part of `execute_plan`: the checks that run, the files of each, the checks of each
        path, the paths analysed before their checks and those whose analysis is kept. Shared by `execute_plan` and the `forkserver` workers of the
        process pool, which rebuild it from the same inputs (plan 26, section 5.3), so that check indexes agree.

        Parameters
        ----------
        plan : ActivePlan
            What runs.
        project : ProjectContext
            The whole project.
        sources : Sequence[SourceFile]
            The files of the run, in path order.
        chooser : CheckSelection
            Checks of each file (`CheckSelection` of the plan).
        allowed : Sequence[bool]
            Per entry of `chooser.entries`: whether the check may run (`include` of `execute_plan`).
        file_diagnostics : bool
            Whether the internal diagnostics about the files themselves are produced.

        Returns
        ----------
        FileLoop
            The run state.
    """
    entries: tuple[tuple[BoundRule, BoundCheck, bool], ...] = chooser.entries
    files_of: dict[int, list[SourceFile]] = {}
    for source in sources:
        for position in chooser.indexes(source.path, source.kind):
            if allowed[position]:
                files_of.setdefault(position, []).append(source)
    selected: list[tuple[BoundRule, BoundCheck, tuple[SourceFile, ...]]] = [
        (entries[position][0], entries[position][1], tuple(files_of[position])) for position in sorted(files_of)
    ]
    analysed: set[str] = {source.path for _, bound, files in selected if bound.primitive.required_layer(bound.check) >= Layer.TOKENS for source in files}
    per_file: dict[str, list[int]] = {}
    kept: set[str] = set()
    for index, (_, bound, files) in enumerate(selected):
        if not spans_files(bound):
            for source in files:
                per_file.setdefault(source.path, []).append(index)
        elif bound.primitive.required_layer(bound.check) >= Layer.TOKENS:
            kept.update(source.path for source in files)
    context: Any = plan.suppressions
    directives: bool = file_diagnostics and context is not None and bool(context.honoured)
    return FileLoop(plan, project, selected, per_file, analysed, file_diagnostics, {}, frozenset(kept), directives)


def execute_plan(
        plan: ActivePlan,
        project: ProjectContext,
        targets: Iterable[str] | None = None,
        *,
        include: Callable[[BoundCheck], bool] | None = None,
        file_diagnostics: bool = True,
        on_file: Callable[[Sequence[str]], None] | None = None,
        selection: CheckSelection | None = None,
        workers: int = 1,
        rebuild: Any = None,
        budget: RunBudget | None = None,
        step: StepCallback | None = None,
) -> tuple[list[Diagnostic], tuple[str, ...], int, int]:
    """
        Run the active checks on the files to analyse, without merging the diagnostics (see `run_plan`). The files
        are processed one by one, in path order: the file is analysed when a check needing its tokens or more
        receives it, then every check whose findings for a file depend on that file only runs on it. The checks that
        span the file set (`spans_files`) run last, on every file at once. A check that crashes on a file gives one
        `jccs/internal-error` naming that file and the files it still had to check, and is not run again. With
        `workers` above 1, the per-file part runs in a process pool (`sources/engine/pool.py`) and gives the same
        diagnostics in the same order.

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
        on_file : Callable[[Sequence[str]], None] | None
            Called with the paths of the files done: first with no path (the step starts), then each file as a
            one-item sequence when serial, each batch in completion order with a pool (the checks spanning the file
            set run after the last call).
        selection : CheckSelection | None
            Checks of each file, indexed by file kind and memoised per path (plan 26, SPEED-02); shared with the
            `PlanSigner` of a cached run. None (or one built for another plan) builds a new one.
        workers : int
            Worker processes of the per-file part (`pool.resolve_workers`); 1 runs every file in this process.
        rebuild : RunSpec | None
            With a pool, the description of the run its `forkserver` workers rebuild (`pool.RunSpec`, plan 26
            section 5.3); None forks workers that inherit the run state.
        budget : RunBudget | None
            Time budget of `check --timeout`, asked before each file (each batch with a pool) and before the checks
            that span the file set: once spent, the files left are recorded in it as not analysed and get no
            diagnostic here, and the spanning checks do not run.

        step : StepCallback | None
            Called with `PROGRESS_COLLECTING_RESULTS` while the results of a pool are merged, then with
            `PROGRESS_PROJECT_RULES` after each check that spans the file set (unit `PROGRESS_CHECK_UNIT`), or None.

        Returns
        ----------
        tuple[list[Diagnostic], tuple[str, ...], int, int]
            The raw diagnostics, the files analysed (sorted, without the files the budget left), the number of checks
            run on at least one file and the number of checks that crashed plus the files whose analysis raised (plus
            one when a worker process died).
    """
    paths: list[str] = sorted(set(targets)) if targets is not None else list(project.files)
    sources: list[SourceFile] = [project.files[path] for path in paths if path in project.files]
    diagnostics: list[Diagnostic] = []
    chooser: CheckSelection = selection if selection is not None and selection.plan is plan else CheckSelection(plan)
    allowed: list[bool] = [include is None or include(bound) for _, bound, _ in chooser.entries]
    loop: FileLoop = build_file_loop(plan, project, sources, chooser, allowed, file_diagnostics)
    selected: list[tuple[BoundRule, BoundCheck, tuple[SourceFile, ...]]] = loop.selected
    per_file: dict[str, list[int]] = loop.per_file
    failures: dict[str, BaseException] = {}
    failed: Collection[str] = failures
    ran: set[int] = set()
    crashed: set[int] = set()
    pooled: Any = None
    if on_file is not None and sources:
        on_file(())
    if workers > 1 and len(sources) > 1 and (per_file or file_diagnostics):
        from sources.engine.pool import loop_spec, run_pool
        pooled = run_pool(loop, sources, workers, on_file, loop_spec(rebuild, sources, chooser, allowed, file_diagnostics) if rebuild is not None else None,
                          budget, step)
        diagnostics.extend(pooled.diagnostics)
        failed = pooled.failed
        ran.update(pooled.ran)
        crashed.update(pooled.crashed)
    else:
        for position, source in enumerate(sources):
            checkpoint()
            if budget is not None and budget.expired():
                budget.leave(other.path for other in sources[position:])
                break
            items, ran_here, crashed_here = check_file(loop, source, failures, crashed.__contains__,
                                                       lambda files, path=source.path: tuple(other for other in files if other.path > path and other.path not in failures))
            diagnostics.extend(item for _, item in items)
            ran.update(ran_here)
            crashed.update(crashed_here)
            if on_file is not None:
                on_file((source.path,))
    spanning: list[int] = [index for index, (_, bound, _) in enumerate(selected) if spans_files(bound)]
    if spanning and budget is not None and budget.expired():
        spanning = []
    for position, index in enumerate(spanning, 1):
        checkpoint()
        if budget is not None and budget.expired():
            break
        if step is not None:
            step(PROGRESS_PROJECT_RULES, position - 1, len(spanning), unit=PROGRESS_CHECK_UNIT)
        rule, bound, files = selected[index]
        kept: tuple[SourceFile, ...] = tuple(source for source in files if source.path not in failed)
        if not kept:
            continue
        produced, crash = _run_check(bound, rule, project, kept)
        ran.add(index)
        if crash:
            crashed.add(index)
        diagnostics.extend(produced)
    if step is not None and spanning:
        step(PROGRESS_PROJECT_RULES, len(spanning), len(spanning), unit=PROGRESS_CHECK_UNIT)
    internal_errors: int = len(crashed)
    left: Collection[str] = budget.not_analysed if budget is not None else ()
    if file_diagnostics:
        for source in sources:
            if source.path in left:
                continue
            error: Diagnostic | None = pooled.analysis_errors.get(source.path) if pooled is not None else None
            if error is None:
                error = analysis_error_of(project, source, failures)
            if error is not None:
                diagnostics.append(error)
                internal_errors += 1
    if pooled is not None and pooled.broken is not None:
        diagnostics.append(pooled.broken)
        internal_errors += 1
    return diagnostics, tuple(source.path for source in sources if source.path not in left), len(ran), internal_errors


def finish_diagnostics(project: ProjectContext, diagnostics: Iterable[Diagnostic], plan: ActivePlan | None = None, files: Iterable[str] = (),
                       read: Callable[[Any, str], DirectiveFile] | None = None, step: StepCallback | None = None) -> tuple[Diagnostic, ...]:
    """
        Final form of the diagnostics of a run: de-duplicated (same rule, check, location and message), the
        inline directives of the files applied (plan 25: suppressed diagnostics marked, hygiene diagnostics added),
        sorted, with their fingerprints.

        Parameters
        ----------
        project : ProjectContext
            The project (line texts of the fingerprints).
        diagnostics : Iterable[Diagnostic]
            Raw diagnostics, in any order.
        plan : ActivePlan | None
            The plan, whose `suppressions` context applies the directives (None: no directive is honoured).
        files : Iterable[str]
            Files analysed by the run, whose directives are read.
        read : Callable[[Any, str], DirectiveFile] | None
            Reads the directives of one file (None: `file_directives`; the cached run passes its cached reader).
        step : StepCallback | None
            Called with `PROGRESS_FINISHING` while the directives of the files are read (files), then while the
            fingerprints are given (unit `PROGRESS_FINDING_UNIT`), or None.

        Returns
        ----------
        tuple[Diagnostic, ...]
            The diagnostics.
    """
    analysed: list[str] = list(files)
    if step is not None:
        step(PROGRESS_FINISHING, 0, len(analysed))
    unique: dict[tuple[Any, ...], Diagnostic] = {}
    for diagnostic in diagnostics:
        unique.setdefault((diagnostic.rule_id, diagnostic.check_id, diagnostic.location, diagnostic.message), diagnostic)
    ordered: list[Diagnostic] = list(unique.values())
    context: Any = plan.suppressions if plan is not None else None
    if context is not None:
        read_files: Callable[[int, int], None] | None = (lambda done, total: step(PROGRESS_FINISHING, done, total)) if step is not None else None
        ordered = apply_suppressions(project, ordered, context, analysed, read or file_directives, read_files)
    ordered.sort(key=Diagnostic.sort_key)
    report: Callable[[int, int], None] | None = None
    if step is not None:
        report = lambda done, total: step(PROGRESS_FINISHING, done, total, unit=PROGRESS_FINDING_UNIT)  # noqa: E731
        report(0, len(ordered))
    return assign_fingerprints(ordered, lambda path, line: _line_text(project, path, line), report, PROGRESS_FINDING_BATCH)


def run_plan(plan: ActivePlan, project: ProjectContext, targets: Iterable[str] | None = None, on_file: Callable[[Sequence[str]], None] | None = None,
             workers: int = 1, rebuild: Any = None, budget: RunBudget | None = None, step: StepCallback | None = None) -> RunResult:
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
        on_file : Callable[[Sequence[str]], None] | None
            Called with the paths of the files done (`execute_plan`).
        workers : int
            Worker processes of the per-file part (`execute_plan`); 1 runs serial.
        rebuild : RunSpec | None
            Run the `forkserver` workers rebuild (`execute_plan`); None forks.
        budget : RunBudget | None
            Time budget of `check --timeout` (`execute_plan`); each file it left gets one `jccs/timeout` diagnostic.
        step : StepCallback | None
            Progress of the project rules and of the finishing (`execute_plan`, `finish_diagnostics`), or None.

        Returns
        ----------
        RunResult
            Sorted, de-duplicated diagnostics and counters.
    """
    diagnostics, analysed, checks_run, internal_errors = execute_plan(plan, project, targets, on_file=on_file, workers=workers, rebuild=rebuild, budget=budget,
                                                                      step=step)
    if budget is not None:
        diagnostics.extend(budget.diagnostics())
    return RunResult.split(finish_diagnostics(project, diagnostics, plan, analysed, step=step), analysed, checks_run, internal_errors)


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
