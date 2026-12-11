import dataclasses
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import ActivePlan, BoundCheck
from sources.engine.runner import RunResult, run_plan
from sources.enums import FixApplicability
from sources.fixers.base import Fixer
from sources.fixers.conflicts import Resolution, apply_edits, resolve_conflicts
from sources.fixers.model import Edit, Fix, FixContext
from sources.fixers.registry import get_fixer
from sources.fixers.verify import encode_text, fixable_file
from sources.languages.frontend import Health, Verifier


# Largest number of analyse-and-fix passes (plan 07, FIX-03).
MAX_PASSES: int = 5


@dataclass(frozen=True, slots=True)
class FixOptions:
    """
        What the fix engine applies.
        (dataclass)

        Attributes
        ----------
        applicability : frozenset[FixApplicability]
            Applicability levels applied (safe only by default, plan 07 FIX-07).
        max_passes : int
            Largest number of passes.
    """

    applicability: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE})
    max_passes: int = MAX_PASSES


@dataclass(frozen=True, slots=True)
class RejectedFix:
    """
        A fix that was not applied, and why (becomes `jccs/fix-rejected` in reports).
        (dataclass)

        Attributes
        ----------
        fix : Fix
            The fix.
        reason : str
            Why it was rejected.
    """

    fix: Fix
    reason: str


@dataclass(frozen=True, slots=True)
class FileFixResult:
    """
        Fixes of one file over every pass.
        (dataclass)

        Attributes
        ----------
        path : str
            The file.
        original : bytes
            Content before fixing.
        fixed : bytes
            Content after fixing.
        applied : tuple[Fix, ...]
            Fixes applied, pass after pass.
        rejected : tuple[RejectedFix, ...]
            Fixes rejected by the verification.
    """

    path: str
    original: bytes
    fixed: bytes
    applied: tuple[Fix, ...]
    rejected: tuple[RejectedFix, ...]

    @property
    def changed(self) -> bool:
        """
            Whether the content changed.

            Returns
            ----------
            bool
                True when the file must be rewritten.
        """
        return self.original != self.fixed


@dataclass(frozen=True, slots=True)
class FixOutcome:
    """
        Result of fixing a project in memory (nothing is written).
        (dataclass)

        Attributes
        ----------
        contents : Mapping[str, bytes]
            Content of every file after fixing.
        files : tuple[FileFixResult, ...]
            Every file that had at least one fix, sorted by path.
        passes : int
            Number of passes run.
        converged : bool
            Whether the last pass found nothing more to fix (False when the pass cap was reached).
        project : ProjectContext
            The project after fixing.
        result : RunResult
            Diagnostics that remain after fixing.
    """

    contents: Mapping[str, bytes]
    files: tuple[FileFixResult, ...]
    passes: int
    converged: bool
    project: ProjectContext
    result: RunResult


@dataclass(slots=True)
class _FileState:
    """
        Mutable record of one file during the passes.

        Attributes
        ----------
        original : bytes
            Content before the first pass.
        applied : list[Fix]
            Fixes applied so far.
        rejected : list[RejectedFix]
            Fixes rejected so far.
    """

    original: bytes
    applied: list[Fix] = field(default_factory=list)
    rejected: list[RejectedFix] = field(default_factory=list)


def _bound_checks(plan: ActivePlan) -> dict[tuple[str, str], BoundCheck]:
    """
        Bound checks of a plan, by (rule ID, check ID).

        Parameters
        ----------
        plan : ActivePlan
            The plan.

        Returns
        ----------
        dict[tuple[str, str], BoundCheck]
            The checks.
    """
    return {(bound.rule.id, bound.check.id): bound for rule in plan.rules + plan.dormant for bound in rule.checks}


def collect_fixes(plan: ActivePlan, project: ProjectContext, diagnostics: Iterable[Diagnostic], options: FixOptions = FixOptions()) -> list[Fix]:
    """
        Ask the fixers for the fixes of the diagnostics (plan 07, pipeline steps 2-3). Review items (heuristic,
        manual, uncertain) are never fixed; files that are not plain valid UTF-8 text are never fixed.

        Parameters
        ----------
        plan : ActivePlan
            Plan that produced the diagnostics (check parameters).
        project : ProjectContext
            The project the diagnostics refer to.
        diagnostics : Iterable[Diagnostic]
            Diagnostics of a run.
        options : FixOptions
            Applicability levels to collect.

        Returns
        ----------
        list[Fix]
            One fix per fixable diagnostic.
    """
    bounds: dict[tuple[str, str], BoundCheck] = _bound_checks(plan)
    fixes: list[Fix] = []
    for diagnostic in diagnostics:
        if diagnostic.review or diagnostic.fix not in options.applicability:
            continue
        fixer: Fixer | None = get_fixer(diagnostic.fix_kind, plan.fixers)
        source = project.files.get(diagnostic.location.path)
        if fixer is None or source is None or not fixable_file(source):
            continue
        bound: BoundCheck | None = bounds.get((diagnostic.rule_id, diagnostic.check_id or ""))
        parameters: Mapping[str, Any] = bound.parameters if bound is not None else MappingProxyType({})
        edits: tuple[Edit, ...] = fixer.propose(FixContext(source, project.unit(source.path), diagnostic, parameters))
        if not edits:
            continue
        fixes.append(Fix(source.path, diagnostic.rule_id, diagnostic.check_id, fixer.kind, fixer.description, edits, diagnostic.fix, diagnostic))
    return fixes


def _single_file(project: ProjectContext, path: str, content: bytes) -> ProjectContext:
    """
        Project made of one file, parsed with the typedef names of the whole project.

        Parameters
        ----------
        project : ProjectContext
            The whole project.
        path : str
            The file.
        content : bytes
            Its content.

        Returns
        ----------
        ProjectContext
            The one-file project.
    """
    return build_project_context({path: content}, extra_type_names=project.type_names, languages=project.languages, addon_settings=project.addon_settings,
                                 project_files=project.project_files)


def _health(before: ProjectContext, after: ProjectContext, path: str, safe: bool) -> str | None:
    """
        Structural verification of a fixed file (plan 07, FIX-02): only safe fixes, the same program
        (`Verifier.same_program`); with an unsafe fix (`--unsafe-fixes`, FIX-08), no new parse error
        (`Verifier.health`), since an unsafe fix may change tokens and split or add items.

        Parameters
        ----------
        before : ProjectContext
            One-file project of the original content.
        after : ProjectContext
            One-file project of the fixed content.
        path : str
            The file.
        safe : bool
            Whether only safe fixes were applied (whitespace-only invariant).

        Returns
        ----------
        str | None
            Why the result is rejected, or None.
    """
    source: SourceFile = after.file(path)
    frontend: Any = after.frontend(source.language)
    verifier: Verifier | None = frontend.verifier() if frontend is not None else None
    if verifier is None:
        return f"the {source.language or 'other'} language has no fix verifier" if source.language else None
    old: Any = before.language_unit(path)
    new: Any = after.language_unit(path)
    if new is None and after.analysis_failure(path) is not None:
        return f"the {source.language} frontend raised on the fixed file"
    if old is None or new is None:
        return None
    if safe:
        return verifier.same_program(old, new)
    old_health: Health = verifier.health(old)
    new_health: Health = verifier.health(new)
    if new_health.errors > old_health.errors:
        return f"parse errors went from {old_health.errors} to {new_health.errors}"
    return None


def _rule_counts(plan: ActivePlan, project: ProjectContext, path: str) -> Counter[str]:
    """
        Number of non-review diagnostics per rule in one file.

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        project : ProjectContext
            One-file project.
        path : str
            The file.

        Returns
        ----------
        Counter[str]
            Counts by rule ID.
    """
    return Counter(item.rule_id for item in run_plan(plan, project, [path]).diagnostics if not item.review)


def _try(plan: ActivePlan, project: ProjectContext, before: ProjectContext, path: str, fixes: list[Fix], baseline: Counter[str]) -> tuple[bytes, Resolution, str | None]:
    """
        Apply a set of fixes to one file and verify the result.

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        project : ProjectContext
            The whole project (original content).
        before : ProjectContext
            One-file project of the original content.
        path : str
            The file.
        fixes : list[Fix]
            Candidate fixes.
        baseline : Counter[str]
            Diagnostics per rule before fixing.

        Returns
        ----------
        tuple[bytes, Resolution, str | None]
            New content, conflict resolution, and why the result is rejected (None when it is accepted).
    """
    source = project.files[path]
    resolution: Resolution = resolve_conflicts(fixes)
    content: bytes = encode_text(source, apply_edits(source.text, resolution.edits))
    after: ProjectContext = _single_file(project, path, content)
    safe: bool = all(fix.applicability is FixApplicability.SAFE for fix in resolution.kept)
    problem: str | None = _health(before, after, path, safe)
    if problem is None:
        counts: Counter[str] = _rule_counts(plan, after, path)
        for rule_id in sorted({fix.rule_id for fix in resolution.kept}):
            if counts[rule_id] >= baseline[rule_id]:
                problem = f"rule {rule_id}: {baseline[rule_id]} finding(s) before, {counts[rule_id]} after"
                break
    return content, resolution, problem


def fix_file(plan: ActivePlan, project: ProjectContext, path: str, fixes: list[Fix]) -> tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]:
    """
        Apply the fixes of one file with verification (plan 07, pipeline steps 4-6): all together first; when
        the result is rejected, fix by fix, keeping each one that passes on its own. Conflicting fixes are left
        for the next pass (not rejected).

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        project : ProjectContext
            The whole project.
        path : str
            The file.
        fixes : list[Fix]
            Fixes of the file.

        Returns
        ----------
        tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]
            New content (unchanged when nothing passed), applied fixes, rejected fixes.
    """
    source = project.files[path]
    rule_ids: set[str] = {fix.rule_id for fix in fixes}
    plan = dataclasses.replace(
        plan,
        rules=tuple(rule for rule in plan.rules if rule.rule.id in rule_ids),
        dormant=tuple(rule for rule in plan.dormant if rule.rule.id in rule_ids),
    )
    before: ProjectContext = _single_file(project, path, source.raw)
    baseline: Counter[str] = _rule_counts(plan, before, path)
    content, resolution, problem = _try(plan, project, before, path, fixes, baseline)
    if problem is None:
        return content, resolution.kept, ()
    accepted: list[Fix] = []
    rejected: list[RejectedFix] = []
    for fix in resolution.kept:
        _, single, reason = _try(plan, project, before, path, [fix], baseline)
        if reason is not None:
            rejected.append(RejectedFix(fix, reason))
            continue
        candidate, combined, reason = _try(plan, project, before, path, accepted + [fix], baseline)
        if reason is None and len(combined.kept) == len(accepted) + 1:
            accepted.append(fix)
            content = candidate
    if not accepted:
        content = source.raw
    return content, tuple(accepted), tuple(rejected)


def fix_project(
        plan: ActivePlan,
        contents: Mapping[str, bytes],
        *,
        targets: Iterable[str] | None = None,
        skipped: Mapping[str, str] | None = None,
        root: str = ".",
        options: FixOptions = FixOptions(),
        analysis: Mapping[str, Any] | None = None,
) -> FixOutcome:
    """
        Fix a project in memory (plan 07, section 4): analyse, collect, resolve conflicts, apply with
        verification, and repeat on the new contents until nothing changes or the pass cap is reached. Nothing
        is written: the caller decides what to do with the new contents (write, diff).

        Parameters
        ----------
        plan : ActivePlan
            Active rules.
        contents : Mapping[str, bytes]
            Content of every file of the project.
        targets : Iterable[str] | None
            Files to analyse and fix (None: every file).
        skipped : Mapping[str, str] | None
            Files listed without content.
        root : str
            Display name of the project root.
        options : FixOptions
            What to apply.
        analysis : Mapping[str, Any] | None
            Keyword arguments of `build_project_context` that reproduce the analysis of the check run (languages of
            the addons, checked languages, `[files]`, `[addon:*]` values; `analysis_of(report)`); None: vanilla.

        Returns
        ----------
        FixOutcome
            New contents, per-file results and the diagnostics that remain.
    """
    current: dict[str, bytes] = dict(contents)
    paths: list[str] | None = sorted(set(targets)) if targets is not None else None
    states: dict[str, _FileState] = {}
    passes: int = 0
    converged: bool = False
    context: Mapping[str, Any] = analysis or {}
    project: ProjectContext = build_project_context(current, root=root, skipped=skipped, **context)
    result: RunResult = run_plan(plan, project, paths)
    while passes < options.max_passes:
        fixes: list[Fix] = collect_fixes(plan, project, result.diagnostics, options)
        if not fixes:
            converged = True
            break
        passes += 1
        by_path: dict[str, list[Fix]] = {}
        for fix in fixes:
            by_path.setdefault(fix.path, []).append(fix)
        changed: bool = False
        for path in sorted(by_path):
            state: _FileState = states.setdefault(path, _FileState(current[path]))
            content, applied, rejected = fix_file(plan, project, path, by_path[path])
            state.applied.extend(applied)
            state.rejected.extend(rejected)
            if content != current[path]:
                current[path] = content
                changed = True
        project = build_project_context(current, root=root, skipped=skipped, **context)
        result = run_plan(plan, project, paths)
        if not changed:
            converged = True
            break
    files: tuple[FileFixResult, ...] = tuple(
        FileFixResult(path, state.original, current[path], tuple(state.applied), tuple(state.rejected))
        for path, state in sorted(states.items())
    )
    return FixOutcome(MappingProxyType(current), files, passes, converged, project, result)


def analysis_of(report: Any) -> dict[str, Any]:
    """
        How the files of a check run were analysed, as keyword arguments of `build_project_context` (`fix_project`
        `analysis`): the languages of its addons, the checked languages, `[files]`, the `[addon:*]` values and the
        declared project files.

        Parameters
        ----------
        report : CheckReport
            The check run.

        Returns
        ----------
        dict[str, Any]
            The keyword arguments.
    """
    return {
        "languages": report.addons.languages if len(report.addons) else None,
        "checked": report.languages.checked,
        "file_kinds": report.config.files,
        "addon_settings": report.config.addon_settings,
        "project_files": report.project.project_files,
    }
