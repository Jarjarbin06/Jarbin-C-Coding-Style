import dataclasses
import inspect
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
from sources.enums import FixApplicability, SuppressionScope
from sources.fixers.base import FALLBACK_PROOF, WHITESPACE_PROOF, Fixer
from sources.fixers.conflicts import Resolution, apply_edits, priority, resolve_conflicts
from sources.fixers.model import Edit, Fix, FixContext, IndentStyle, split_edits
from sources.fixers.project import FixProject
from sources.fixers.registry import get_fixer
from sources.fixers.scope import ScopedCounter, restricted_plan
from sources.fixers.verify import encode_text, fixable_file
from sources.diagnostics.directives import Directive, has_candidate
from sources.diagnostics.fingerprint import strip_directive_comments
from sources.diagnostics.suppression import UNUSED_SUPPRESSION_FIXER, file_directives
from sources.constants import SUPPRESSION_HYGIENE_CODES
from sources.languages.frontend import Health, Verifier


# Largest number of analyse-and-fix passes (plan 07, FIX-03).
MAX_PASSES: int = 5

# Largest number of passes when the passes after MAX_PASSES keep applying multi-file fixes (plan 28, C6): multi-file
# fixes that edit one file (renames of the names of a header) wait for each other, one per pass, so a run goes on while
# the previous pass applied one, up to this bound.
MAX_MULTI_FILE_PASSES: int = 20

# Primitive kind of the space indentation checks (C-L2, CGNU-L2) whose `unit` and `brace_levels` give the indentation
# style of the ruleset (plan 28, C8), and the modes that measure the level of a line.
SPACE_INDENTATION_KIND: str = "indentation"
SPACE_INDENTATION_MODES: frozenset[str] = frozenset({"block", "multiple_of"})

# Primitive kind of the tab indentation checks (CLINUX-L1), whose `tab_width` gives the indentation style (plan 28, C8).
TAB_INDENTATION_KIND: str = "tab_indentation"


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
        max_multi_file_passes : int
            Largest number of passes while the previous pass applied a multi-file fix (at least `max_passes`).
    """

    applicability: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE})
    max_passes: int = MAX_PASSES
    max_multi_file_passes: int = MAX_MULTI_FILE_PASSES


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


def indent_styles(plan: ActivePlan) -> dict[str, IndentStyle]:
    """
        Indentation style of each language of a plan (plan 28, C8), from the bound parameters of its indentation rule:
        a tab indentation check (CLINUX-L1 `tab_width`) gives tabs; a space indentation check that measures levels
        (C-L2, CGNU-L2 in `block` or `multiple_of` mode) gives its `unit` and `brace_levels`. A language without either
        keeps the default style (`IndentStyle()`: 4 spaces).

        Parameters
        ----------
        plan : ActivePlan
            The plan.

        Returns
        ----------
        dict[str, IndentStyle]
            Style by language (only the languages that have an indentation rule).
    """
    styles: dict[str, IndentStyle] = {}
    for rule in plan.rules:
        for bound in rule.checks:
            parameters: Mapping[str, Any] = bound.parameters
            language: str = rule.rule.language
            if bound.check.kind == TAB_INDENTATION_KIND and isinstance(parameters.get("tab_width"), int):
                width: int = parameters["tab_width"]
                styles[language] = IndentStyle(width, True, width, 0)
            elif bound.check.kind == SPACE_INDENTATION_KIND and parameters.get("mode") in SPACE_INDENTATION_MODES and isinstance(parameters.get("unit"), int):
                current: IndentStyle | None = styles.get(language)
                if current is None or not current.tabs:
                    levels: int = max(parameters.get("brace_levels") or 0, current.brace_levels if current is not None else 0)
                    styles[language] = IndentStyle(parameters["unit"], False, parameters["unit"], levels)
    return styles


def _needs_proof(fixer: Fixer, applicability: FixApplicability) -> bool:
    """
        Whether a fix is checked by its fixer's own proof before it is proposed (plan 28, C2): every unsafe fix with a
        declared proof, and every safe fix with a proof other than `whitespace_only` (the verifier checks that one).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        applicability : FixApplicability
            Applicability of the fix.

        Returns
        ----------
        bool
            True when `Fixer.proof` must run.
    """
    names: tuple[str, ...] = fixer.declared_proofs()
    if applicability is FixApplicability.SAFE:
        return any(name != WHITESPACE_PROOF for name in names)
    return bool(names)


def _context(project: ProjectContext, diagnostic: Diagnostic, path: str, styles: Mapping[str, IndentStyle],
             parameters: Mapping[str, Any]) -> FixContext:
    """
        Context of a fixer on one file of the project: the file of the diagnostic, or another file of a multi-file fix
        whose proof is checked (plan 28, C6; the diagnostic stays the one being fixed).

        Parameters
        ----------
        project : ProjectContext
            The project.
        diagnostic : Diagnostic
            The diagnostic being fixed.
        path : str
            The file.
        styles : Mapping[str, IndentStyle]
            Indentation style by language (`indent_styles`).
        parameters : Mapping[str, Any]
            Effective parameters of the check.

        Returns
        ----------
        FixContext
            The context.
    """
    source: SourceFile = project.files[path]
    return FixContext(source, project.unit(path), diagnostic, parameters, project.root, styles.get(source.language, IndentStyle()), FixProject(project, path))


def _proven(fixer: Fixer, context: FixContext, extra: tuple[tuple[str, tuple[Edit, ...]], ...], own: tuple[Edit, ...], fallback: bool,
            other: Any) -> bool:
    """
        Whether the per-fix proof of a fix holds in every file it edits (plan 28, C2 and C6): `Fixer.proof` (or
        `Fixer.fallback_proof` for a fallback) on the file of the diagnostic, then on each other file of a multi-file
        fix with a context of that file.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        context : FixContext
            Context of the file of the diagnostic.
        extra : tuple[tuple[str, tuple[Edit, ...]], ...]
            Edits of the other files (`Fix.extra_edits`).
        own : tuple[Edit, ...]
            Edits of the file of the diagnostic.
        fallback : bool
            Whether the edits are a fallback (`Fixer.fallback_proof`).
        other : Any
            Builds the context of another file: a callable taking its path.

        Returns
        ----------
        bool
            True when the proof holds in every file.
    """
    check: Any = fixer.fallback_proof if fallback else fixer.proof
    if not check(context, apply_edits(context.source.text, own)):
        return False
    for path, edits in extra:
        file_context: FixContext = other(path)
        if not check(file_context, apply_edits(file_context.source.text, edits)):
            return False
    return True


def _editable(project: ProjectContext, path: str, extra: tuple[tuple[str, tuple[Edit, ...]], ...]) -> bool:
    """
        Whether the other files of a multi-file fix can be fixed (plan 28, C6): files of the project with content,
        plain valid UTF-8 text, edits inside the text.

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            File of the diagnostic.
        extra : tuple[tuple[str, tuple[Edit, ...]], ...]
            Edits of the other files.

        Returns
        ----------
        bool
            True when every file can be edited.
    """
    for other, edits in extra:
        source: SourceFile | None = project.files.get(other)
        if other == path or source is None or source.skipped is not None or not fixable_file(source):
            return False
        if any(not 0 <= edit.start <= edit.end <= len(source.text) for edit in edits):
            return False
    return True


def collect_fixes(plan: ActivePlan, project: ProjectContext, diagnostics: Iterable[Diagnostic], options: FixOptions = FixOptions()) -> list[Fix]:
    """
        Ask the fixers for the fixes of the diagnostics (plan 07, pipeline steps 2-3). A review item (heuristic or
        uncertain) whose check declares a fix is fixed like a finding, with the same applicability; manual review
        items declare none. Files that are not plain valid UTF-8 text are never fixed. A fixer of a safe check that
        finds no safe edit may give an unsafe fallback (`Fixer.fallback`, plan 28 C4), collected with
        `--unsafe-fixes` only. A fix whose fixer declares a proof is proposed only when the proof holds on the fix alone
        (`Fixer.proof`, `Fixer.fallback_proof`, plan 28 C2), in every file it edits. Each context carries a
        `FixProject` bound to its file (plan 28, C5): a cheap wrapper whose answers are cached in the memo of the
        project, shared by every fix. Edits whose `Edit.path` names another file make a multi-file fix (plan 28, C6,
        `Fix.extra_edits`); it needs at least one edit in the file of the diagnostic, and is dropped when another file
        is not a fixable file of the project.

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
    styles: dict[str, IndentStyle] = indent_styles(plan)
    fixes: list[Fix] = []
    for diagnostic in diagnostics:
        if diagnostic.fix not in options.applicability:
            continue
        fixer: Fixer | None = get_fixer(diagnostic.fix_kind, plan.fixers)
        source = project.files.get(diagnostic.location.path)
        if fixer is None or source is None or not fixable_file(source):
            continue
        bound: BoundCheck | None = bounds.get((diagnostic.rule_id, diagnostic.check_id or ""))
        parameters: Mapping[str, Any] = bound.parameters if bound is not None else MappingProxyType({})
        context: FixContext = _context(project, diagnostic, source.path, styles, parameters)

        def other(path: str, diagnostic: Diagnostic = diagnostic, parameters: Mapping[str, Any] = parameters) -> FixContext:
            return _context(project, diagnostic, path, styles, parameters)

        applicability: FixApplicability = diagnostic.fix
        edits, extra = split_edits(source.path, fixer.propose(context))
        if extra and (not edits or not _editable(project, source.path, extra)):
            edits, extra = (), ()
        if edits and _needs_proof(fixer, applicability) and not _proven(fixer, context, extra, edits, False, other):
            edits, extra = (), ()
        if not edits and applicability is FixApplicability.SAFE and FixApplicability.UNSAFE in options.applicability:
            edits, extra = split_edits(source.path, fixer.fallback(context))
            applicability = FixApplicability.UNSAFE
            if extra and (not edits or not _editable(project, source.path, extra)):
                edits, extra = (), ()
            if edits and not _proven(fixer, context, extra, edits, True, other):
                edits, extra = (), ()
        if not edits:
            continue
        proofs: tuple[str, ...] = fixer.declared_proofs() if applicability is diagnostic.fix else (FALLBACK_PROOF,)
        fixes.append(Fix(source.path, diagnostic.rule_id, diagnostic.check_id, fixer.kind, fixer.description, edits, applicability, diagnostic, proofs, extra))
    return fixes


def _single_file(project: ProjectContext, path: str, content: bytes) -> ProjectContext:
    """
        Project made of one file, parsed with the typedef names of the whole project, and detected like in the
        whole project (same languages, `[files]` entries and checked languages: a `.h` file mapped to another
        language keeps it).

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
                                 project_files=project.project_files, file_kinds=project.file_kinds, checked=project.checked)


def _same_program(verifier: Verifier, old: Any, new: Any, proofs: frozenset[str]) -> str | None:
    """
        `Verifier.same_program` of a batch of safe fixes, given the named proofs of its fixes (plan 28, C2) when the
        verifier accepts them (`CVerifier`: "safe with proof" fixes); other verifiers get the two units only.

        Parameters
        ----------
        verifier : Verifier
            Verifier of the language.
        old : Any
            Unit before the fixes.
        new : Any
            Unit after the fixes.
        proofs : frozenset[str]
            Named proofs of the fixes of the batch.

        Returns
        ----------
        str | None
            Why the result is rejected, or None.
    """
    names: frozenset[str] = proofs - {WHITESPACE_PROOF}
    if names and "proofs" in inspect.signature(verifier.same_program).parameters:
        return verifier.same_program(old, new, proofs=names)
    return verifier.same_program(old, new)


def _directive_keys(project: ProjectContext, path: str, safe: bool) -> Counter[tuple[Any, ...]]:
    """
        The inline suppression directives of a file, as comparable keys (plan 25, section 7.5): verb, form, the
        case-folded selectors, and what the directive covers, so that a fix that moves a directive away from its
        code is refused. For a safe fix the key holds the reason and the covered code without any whitespace; for an
        unsafe fix (a rename may rewrite names in the code and the reason) only the number of covered lines that hold
        something.

        Parameters
        ----------
        project : ProjectContext
            The project that holds the file.
        path : str
            The file.
        safe : bool
            Whether the fixes are all safe.

        Returns
        ----------
        Counter[tuple[Any, ...]]
            The keys, counted (an `ignore-begin` stands for its block).
    """
    source: SourceFile = project.files[path]
    keys: Counter[tuple[Any, ...]] = Counter()
    for directive in file_directives(project, path).directives:
        covered: Any = None
        if directive.scope is not SuppressionScope.FILE:
            lines: list[str] = ["".join(strip_directive_comments(source.lines[number - 1].text).split())
                                for number in range(directive.first, directive.last + 1) if 0 < number <= len(source.lines)] if directive.first else []
            covered = tuple(lines) if safe else sum(1 for line in lines if line)
        keys[(directive.verb, directive.form, tuple(sorted(item.key for item in directive.selectors)), directive.reason if safe else "", covered)] += 1
    return keys


def _directives_kept(before: ProjectContext, after: ProjectContext, path: str, fixes: Iterable[Fix]) -> str | None:
    """
        Inline directives of a fixed file (plan 25, section 7.5): a safe fix never changes them (lines may shift), an
        unsafe fix may change a reason only (a rename rewriting a name in it), and the unused-directive fixer
        (section 9.4) may only remove selectors or whole directives; it is verified apart from the other fixes (a
        batch that mixes them is refused, so the engine splits it), so no other fix can hide a directive removal
        behind it.

        Parameters
        ----------
        before : ProjectContext
            One-file project of the original content.
        after : ProjectContext
            One-file project of the fixed content.
        path : str
            The file.
        fixes : Iterable[Fix]
            The fixes applied.

        Returns
        ----------
        str | None
            Why the result is rejected, or None.
    """
    applied: list[Fix] = list(fixes)
    if not has_candidate(before.files[path].text) and not has_candidate(after.files[path].text):
        return None
    if any(fix.kind == UNUSED_SUPPRESSION_FIXER for fix in applied):
        if any(fix.kind != UNUSED_SUPPRESSION_FIXER for fix in applied):
            return "a directive removal is verified apart from the other fixes"
        old: list[Directive] = list(file_directives(before, path).directives)
        for directive in file_directives(after, path).directives:
            keys: set[str] = {item.key for item in directive.selectors}
            match: Directive | None = next((item for item in old if item.verb is directive.verb and item.form == directive.form and item.reason == directive.reason
                                            and keys <= {selector.key for selector in item.selectors}), None)
            if match is None:
                return "the fix changed an inline suppression directive"
            old.remove(match)
        return None
    safe: bool = all(fix.applicability is FixApplicability.SAFE for fix in applied)
    if _directive_keys(before, path, safe) != _directive_keys(after, path, safe):
        return "the fix changed an inline suppression directive"
    return None


def _health(before: ProjectContext, after: ProjectContext, path: str, fixes: Iterable[Fix]) -> str | None:
    """
        Structural verification of a fixed file (plan 07, FIX-02): only safe fixes, the same program
        (`Verifier.same_program`, which accepts the named proofs of the fixes, plan 28 C2); with an unsafe fix
        (`--unsafe-fixes`, FIX-08), no new parse error (`Verifier.health`), since an unsafe fix may change tokens and
        split or add items (each unsafe fix with a proof passed it alone in `collect_fixes`; the safe fixes of such a
        batch are verified with `same_program` before, `_safe_part`). A language without a `Verifier` (Make) has every
        fix rejected, unless every fix passed a proof of its own (`Fix.proofs`, e.g. `Fixer.proves_comments_only`).

        Parameters
        ----------
        before : ProjectContext
            One-file project of the original content.
        after : ProjectContext
            One-file project of the fixed content.
        path : str
            The file.
        fixes : Iterable[Fix]
            The applied fixes.

        Returns
        ----------
        str | None
            Why the result is rejected, or None.
    """
    applied: tuple[Fix, ...] = tuple(fixes)
    safe: bool = all(fix.applicability is FixApplicability.SAFE for fix in applied)
    source: SourceFile = after.file(path)
    frontend: Any = after.frontend(source.language)
    verifier: Verifier | None = frontend.verifier() if frontend is not None else None
    if verifier is None:
        proven: bool = all(fix.proofs for fix in applied)
        return f"the {source.language or 'other'} language has no fix verifier" if source.language and not proven else None
    old: Any = before.language_unit(path)
    new: Any = after.language_unit(path)
    if new is None and after.analysis_failure(path) is not None:
        return f"the {source.language} frontend raised on the fixed file"
    if old is None or new is None:
        return None
    if safe:
        return _same_program(verifier, old, new, frozenset(name for fix in applied for name in fix.proofs))
    old_health: Health = verifier.health(old)
    new_health: Health = verifier.health(new)
    if new_health.errors > old_health.errors:
        return f"parse errors went from {old_health.errors} to {new_health.errors}"
    return None


@dataclass(frozen=True, slots=True)
class _Counts:
    """
        Diagnostics of one file that the verification compares (plan 07; plan 28, C3).
        (dataclass)

        Attributes
        ----------
        fixable : Counter[str]
            Per rule: the findings, and the review items whose check declares a fix (a fixed heuristic item must
            disappear too); the count of a fixed rule must go down.
        findings : Counter[str]
            Per rule: the findings of the automatic checks; no rule of the ruleset may get more (C3), unless the new
            ones can be fixed (`_unfixable`).
        diagnostics : tuple[Diagnostic, ...]
            The diagnostics of the file.
        project : ProjectContext
            The project they come from: the one-file project, or the whole project (original or with the fixed file
            replaced) when rules of project scope are counted (`_with_scope`).
    """

    fixable: Counter[str]
    findings: Counter[str]
    diagnostics: tuple[Diagnostic, ...]
    project: ProjectContext


def _rule_counts(plan: ActivePlan, project: ProjectContext, path: str) -> _Counts:
    """
        Diagnostics per rule in one file that the verification compares: the full plan runs once on the file (plan 28,
        C3), so a fix that creates a finding of any rule is seen, not only of the rule it fixes.

        Parameters
        ----------
        plan : ActivePlan
            The plan (every rule).
        project : ProjectContext
            One-file project.
        path : str
            The file.

        Returns
        ----------
        _Counts
            Counts by rule ID.
    """
    diagnostics: tuple[Diagnostic, ...] = tuple(run_plan(plan, project, [path]).diagnostics)
    return _Counts(
        Counter(item.rule_id for item in diagnostics if not item.review or item.fix is not FixApplicability.NONE),
        Counter(item.rule_id for item in diagnostics if not item.review),
        diagnostics,
        project,
    )


def _local_plan(plan: ActivePlan, counter: ScopedCounter) -> ActivePlan:
    """
        The rules of a plan that the one-file project counts: every rule but those of project scope (`ScopedCounter`).

        Parameters
        ----------
        plan : ActivePlan
            The plan being verified (the whole plan, or the rules watched by the retry).
        counter : ScopedCounter
            Counter of the rules of project scope of the file.

        Returns
        ----------
        ActivePlan
            The plan without the rules of project scope.
    """
    if not counter.active:
        return plan
    return restricted_plan(plan, (bound.rule.id for bound in (*plan.rules, *plan.dormant) if bound.rule.id not in counter.rule_ids))


def _with_scope(plan: ActivePlan, counter: ScopedCounter, content: bytes, baseline: _Counts, counts: _Counts) -> tuple[_Counts, _Counts]:
    """
        Add the rules of project scope of a plan to the counts of the one-file project: they are counted on the whole
        project with only the fixed file replaced, in that file and in the files whose cross-file dependencies changed,
        before and after (`ScopedCounter.compare`).

        Parameters
        ----------
        plan : ActivePlan
            The plan being verified.
        counter : ScopedCounter
            Counter of the rules of project scope of the file.
        content : bytes
            Fixed content of the file.
        baseline : _Counts
            Counts of the other rules before fixing (one-file project).
        counts : _Counts
            Counts of the other rules after fixing (one-file project).

        Returns
        ----------
        tuple[_Counts, _Counts]
            Counts before and after, with the rules of project scope.
    """
    rule_ids: frozenset[str] = frozenset(bound.rule.id for bound in (*plan.rules, *plan.dormant)) & counter.rule_ids
    if not rule_ids:
        return baseline, counts
    before, after, project = counter.compare(content, rule_ids)
    return _merged(baseline, before, counter.project), _merged(counts, after, project)


def _merged(local: _Counts, scoped: tuple[Diagnostic, ...], whole: ProjectContext) -> _Counts:
    """
        Counts of the one-file project plus the diagnostics of the rules of project scope.

        Parameters
        ----------
        local : _Counts
            Counts of the one-file project.
        scoped : tuple[Diagnostic, ...]
            Diagnostics of the rules of project scope.
        whole : ProjectContext
            The whole project they come from.

        Returns
        ----------
        _Counts
            The merged counts.
    """
    return _Counts(
        local.fixable + Counter(item.rule_id for item in scoped if not item.review or item.fix is not FixApplicability.NONE),
        local.findings + Counter(item.rule_id for item in scoped if not item.review),
        local.diagnostics + scoped,
        whole,
    )


def _unfixable(plan: ActivePlan, counts: _Counts, rule_ids: frozenset[str], options: FixOptions) -> Counter[str]:
    """
        Findings of some rules that no fix of the run can clear: no fixer at the selected applicability, or a fixer that
        proposes nothing for them (C-F4, a line budget, has no fix at all).

        Parameters
        ----------
        plan : ActivePlan
            The plan (check parameters and addon fixers).
        counts : _Counts
            Diagnostics of the file.
        rule_ids : frozenset[str]
            Rules to look at.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        Counter[str]
            Unfixable findings by rule ID.
    """
    findings: list[Diagnostic] = [item for item in counts.diagnostics if item.rule_id in rule_ids and not item.review]
    fixed: Counter[str] = Counter(fix.rule_id for fix in collect_fixes(plan, counts.project, findings, options))
    total: Counter[str] = Counter(item.rule_id for item in findings)
    return Counter({rule_id: total[rule_id] - fixed[rule_id] for rule_id in total})


def _regression(plan: ActivePlan, baseline: _Counts, counts: _Counts, fixed: Iterable[str], options: FixOptions) -> tuple[str | None, frozenset[str]]:
    """
        Why a fixed file is rejected by the diagnostics it still has: a fixed rule whose count did not go down
        (plan 07), or any rule with more findings than before that no fix of the run can clear (plan 28, C3: a fix must
        not create a finding of another rule, e.g. a blank line that pushes a function past C-F4, which has no fix). A
        new finding that a fix of the run clears is accepted: it is fixed in the next pass (a chain of fixes, such as a
        JSDoc made multi-line whose continuation lines are then re-indented). The hygiene diagnostics of inline
        directives (plan 25) are left out: they describe the directives, which `_directives_kept` verifies, so the
        unused-directive fixer needs no count to go down and a fix that leaves a directive unused is not refused.

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        baseline : _Counts
            Counts before fixing.
        counts : _Counts
            Counts after fixing.
        fixed : Iterable[str]
            Rules of the applied fixes.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[str | None, frozenset[str]]
            The reason (None when the result is accepted), and the rules that got more unfixable findings.
    """
    for rule_id in sorted(set(fixed) - SUPPRESSION_HYGIENE_CODES):
        if counts.fixable[rule_id] >= baseline.fixable[rule_id]:
            return f"rule {rule_id}: {baseline.fixable[rule_id]} finding(s) before, {counts.fixable[rule_id]} after", frozenset()
    grown: frozenset[str] = frozenset(rule_id for rule_id in counts.findings
                                      if counts.findings[rule_id] > baseline.findings[rule_id] and rule_id not in SUPPRESSION_HYGIENE_CODES)
    if not grown:
        return None, grown
    after: Counter[str] = _unfixable(plan, counts, grown, options)
    before: Counter[str] = _unfixable(plan, baseline, grown, options)
    regressed: frozenset[str] = frozenset(rule_id for rule_id in grown if after[rule_id] > before[rule_id])
    for rule_id in sorted(regressed):
        return f"rule {rule_id} gets a new finding: {baseline.findings[rule_id]} finding(s) before, {counts.findings[rule_id]} after", regressed
    return None, regressed


def _safe_part(project: ProjectContext, before: ProjectContext, path: str, kept: Iterable[Fix]) -> str | None:
    """
        Verify the safe fixes of a batch that holds unsafe fixes (plan 28, C1): applied alone, as one sub-batch, they
        must keep the same program (`Verifier.same_program`), as in a batch of safe fixes only. The `health` check of
        the whole batch comes after; when this sub-batch fails, `fix_file` tries the fixes one by one, so a safe fix
        that fails alone is rejected and the rest of the batch goes on.

        Parameters
        ----------
        project : ProjectContext
            The whole project (original content).
        before : ProjectContext
            One-file project of the original content.
        path : str
            The file.
        kept : Iterable[Fix]
            Fixes kept by the conflict resolution.

        Returns
        ----------
        str | None
            Why the safe fixes are rejected, or None (also when the batch holds no safe fix).
    """
    safe_fixes: list[Fix] = [fix for fix in kept if fix.applicability is FixApplicability.SAFE]
    if not safe_fixes:
        return None
    source = project.files[path]
    content: bytes = encode_text(source, apply_edits(source.text, resolve_conflicts(safe_fixes).edits))
    problem: str | None = _health(before, _single_file(project, path, content), path, safe_fixes)
    return f"safe fixes of a batch with unsafe fixes: {problem}" if problem is not None else None


def _try(plan: ActivePlan, project: ProjectContext, before: ProjectContext, path: str, fixes: list[Fix], baseline: _Counts,
         counter: ScopedCounter, options: FixOptions) -> tuple[bytes, Resolution, str | None, frozenset[str]]:
    """
        Apply a set of fixes to one file and verify the result. In a batch that holds unsafe fixes, its safe fixes
        are first verified alone with `Verifier.same_program` (`_safe_part`), then the whole batch with `_health`;
        last, the rules of the plan run once on the result (`_regression`, plan 28 C3): on the one-file project, and
        the rules of project scope on the whole project with the file replaced (`_with_scope`).

        Parameters
        ----------
        plan : ActivePlan
            The plan whose rules are counted.
        project : ProjectContext
            The whole project (original content).
        before : ProjectContext
            One-file project of the original content.
        path : str
            The file.
        fixes : list[Fix]
            Candidate fixes.
        baseline : _Counts
            Diagnostics per rule before fixing (one-file project, rules of project scope excluded).
        counter : ScopedCounter
            Counter of the rules of project scope of the file.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[bytes, Resolution, str | None, frozenset[str]]
            New content, conflict resolution, why the result is rejected (None when it is accepted), and the rules
            that got more findings.
    """
    source = project.files[path]
    resolution: Resolution = resolve_conflicts(fixes)
    content: bytes = encode_text(source, apply_edits(source.text, resolution.edits))
    safe: bool = all(fix.applicability is FixApplicability.SAFE for fix in resolution.kept)
    problem: str | None = None if safe else _safe_part(project, before, path, resolution.kept)
    if problem is not None:
        return content, resolution, problem, frozenset()
    after: ProjectContext = _single_file(project, path, content)
    problem = _health(before, after, path, resolution.kept) or _directives_kept(before, after, path, resolution.kept)
    if problem is not None:
        return content, resolution, problem, frozenset()
    base, counts = _with_scope(plan, counter, content, baseline, _rule_counts(_local_plan(plan, counter), after, path))
    problem, grown = _regression(plan, base, counts, (fix.rule_id for fix in resolution.kept), options)
    return content, resolution, problem, grown


def _one_by_one(plan: ActivePlan, project: ProjectContext, before: ProjectContext, path: str, fixes: Iterable[Fix], baseline: _Counts,
                counter: ScopedCounter, options: FixOptions) -> tuple[bytes, list[Fix], list[RejectedFix]]:
    """
        Find the fixes of a rejected batch that pass, by halves (`_split`): a group that passes with the fixes kept
        before it is kept whole, a group that fails is split in two, down to single fixes. A single fix that fails is
        tried alone: it is rejected when it fails alone too, otherwise left for the next pass, like conflicting fixes.
        One bad fix among n costs about 2 log2(n) verifications instead of n.

        Parameters
        ----------
        plan : ActivePlan
            The plan whose rules are counted.
        project : ProjectContext
            The whole project (original content).
        before : ProjectContext
            One-file project of the original content.
        path : str
            The file.
        fixes : Iterable[Fix]
            Fixes kept by the conflict resolution of the whole batch, in priority order.
        baseline : _Counts
            Diagnostics per rule before fixing.
        counter : ScopedCounter
            Counter of the rules of project scope of the file.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[bytes, list[Fix], list[RejectedFix]]
            New content (the original when nothing passed), accepted fixes, rejected fixes.
    """
    accepted: list[Fix] = []
    rejected: list[RejectedFix] = []
    group: list[Fix] = list(fixes)
    halves: list[list[Fix]] = [group[:len(group) // 2], group[len(group) // 2:]] if len(group) > 1 else [group]
    content: bytes = project.files[path].raw
    for half in halves:
        content = _split(plan, project, before, path, half, baseline, counter, accepted, rejected, options) or content
    return content, accepted, rejected


def _split(plan: ActivePlan, project: ProjectContext, before: ProjectContext, path: str, group: list[Fix], baseline: _Counts, counter: ScopedCounter,
           accepted: list[Fix], rejected: list[RejectedFix], options: FixOptions) -> bytes | None:
    """
        One step of `_one_by_one`: keep a group of fixes when it passes with the accepted fixes, else split it.

        Parameters
        ----------
        plan : ActivePlan
            The plan whose rules are counted.
        project : ProjectContext
            The whole project (original content).
        before : ProjectContext
            One-file project of the original content.
        path : str
            The file.
        group : list[Fix]
            Fixes to try.
        baseline : _Counts
            Diagnostics per rule before fixing.
        counter : ScopedCounter
            Counter of the rules of project scope of the file.
        accepted : list[Fix]
            Fixes kept so far (extended in place).
        rejected : list[RejectedFix]
            Fixes rejected so far (extended in place).
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        bytes | None
            Content with every accepted fix after this step, or None when the step accepted nothing.
    """
    if not group:
        return None
    candidate, combined, reason, _ = _try(plan, project, before, path, accepted + group, baseline, counter, options)
    if reason is None and len(combined.kept) == len(accepted) + len(group):
        accepted.extend(group)
        return candidate
    if len(group) == 1:
        if accepted:
            reason = _try(plan, project, before, path, group, baseline, counter, options)[2]
        if reason is not None:
            rejected.append(RejectedFix(group[0], reason))
        return None
    middle: int = len(group) // 2
    first: bytes | None = _split(plan, project, before, path, group[:middle], baseline, counter, accepted, rejected, options)
    second: bytes | None = _split(plan, project, before, path, group[middle:], baseline, counter, accepted, rejected, options)
    return second or first


def fix_file(plan: ActivePlan, project: ProjectContext, path: str, fixes: list[Fix], options: FixOptions = FixOptions()) -> tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]:
    """
        Apply the fixes of one file with verification (plan 07, pipeline steps 4-6): all together first; when
        the result is rejected, by halves down to single fixes (`_one_by_one`). Every rule of the plan is counted on the file before and
        after the batch (plan 28, C3); to keep the cost of the one-by-one step low, it counts only the fixed rules and
        the rules that got more findings, then the fixes it kept are checked against every rule once more, and the
        step is repeated with the rules that grew until the check passes. The rules of project scope are counted on
        the whole project with only this file replaced (`ScopedCounter`, built once per call).

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        project : ProjectContext
            The whole project.
        path : str
            The file.
        fixes : list[Fix]
            Fixes of the file.
        options : FixOptions
            Applicability levels of the run (a new finding that a fix at these levels clears is no regression).

        Returns
        ----------
        tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]
            New content (unchanged when nothing passed), applied fixes, rejected fixes.
    """
    source = project.files[path]
    before: ProjectContext = _single_file(project, path, source.raw)
    counter: ScopedCounter = ScopedCounter(plan, project, path)
    baseline: _Counts = _rule_counts(_local_plan(plan, counter), before, path)
    content, resolution, problem, grown = _try(plan, project, before, path, fixes, baseline, counter, options)
    if problem is None:
        return content, resolution.kept, ()
    watched: set[str] = {fix.rule_id for fix in resolution.kept} | grown
    while True:
        content, accepted, rejected = _one_by_one(restricted_plan(plan, watched), project, before, path, resolution.kept, baseline, counter, options)
        if not accepted:
            return source.raw, (), tuple(rejected)
        _, _, problem, grown = _try(plan, project, before, path, accepted, baseline, counter, options)
        if problem is None:
            return content, tuple(accepted), tuple(rejected)
        if grown <= watched:
            content, accepted, rejected = _one_by_one(plan, project, before, path, resolution.kept, baseline, counter, options)
            return content, tuple(accepted), tuple(rejected)
        watched |= grown


def fix_multi(plan: ActivePlan, project: ProjectContext, fix: Fix, options: FixOptions = FixOptions()) -> tuple[dict[str, bytes], RejectedFix | None]:
    """
        Apply one multi-file fix with verification (plan 28, C6): its edits are applied to every file it edits, and
        each file is verified as a fixed file is (`_health`: same program or no new parse error, with the proofs of the
        fix; the rules of the plan counted before and after, C3). The rules of project scope are counted once on the
        project with every edited file replaced (`ScopedCounter.compare_files`), in the edited files and the files
        whose cross-file dependencies changed. The count of the fixed rule must go down in the file of the diagnostic;
        no file may get a finding that no fix of the run clears. A file that fails rejects the whole fix.

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        project : ProjectContext
            The whole project (the content the fix was proposed for).
        fix : Fix
            The fix (a fix of one file is verified the same way).
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[dict[str, bytes], RejectedFix | None]
            New content of every edited file and None when the fix is accepted; an empty mapping and the rejection
            otherwise (the reason names the file that failed).
    """
    contents: dict[str, bytes] = {}
    for path, edits in fix.files.items():
        source: SourceFile = project.files[path]
        contents[path] = encode_text(source, apply_edits(source.text, edits))
    counter: ScopedCounter = ScopedCounter(plan, project, fix.path)
    local: ActivePlan = _local_plan(plan, counter)
    scoped_before: tuple[Diagnostic, ...] = ()
    scoped_after: tuple[Diagnostic, ...] = ()
    whole: ProjectContext = project
    if counter.active:
        scoped_before, scoped_after, whole = counter.compare_files(contents, counter.rule_ids)
    for path in fix.paths:
        before: ProjectContext = _single_file(project, path, project.files[path].raw)
        after: ProjectContext = _single_file(project, path, contents[path])
        problem: str | None = _health(before, after, path, (fix,)) or _directives_kept(before, after, path, (fix,))
        if problem is None:
            baseline: _Counts = _rule_counts(local, before, path)
            counts: _Counts = _rule_counts(local, after, path)
            if counter.active:
                baseline = _merged(baseline, tuple(item for item in scoped_before if item.location.path == path), project)
                counts = _merged(counts, tuple(item for item in scoped_after if item.location.path == path), whole)
            problem = _regression(plan, baseline, counts, (fix.rule_id,) if path == fix.path else (), options)[0]
        if problem is not None:
            return {}, RejectedFix(fix, f"in {path}: {problem}" if fix.multi_file else problem)
    for path in sorted({item.location.path for item in (*scoped_before, *scoped_after)} - set(contents)):
        empty: _Counts = _Counts(Counter(), Counter(), (), project)
        baseline = _merged(empty, tuple(item for item in scoped_before if item.location.path == path), project)
        counts = _merged(dataclasses.replace(empty, project=whole), tuple(item for item in scoped_after if item.location.path == path), whole)
        problem = _regression(plan, baseline, counts, (), options)[0]
        if problem is not None:
            return {}, RejectedFix(fix, f"in {path}: {problem}")
    return contents, None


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
        verification, and repeat on the new contents until nothing changes or the pass cap is reached
        (`max_passes`, raised to `max_multi_file_passes` while each pass applies a multi-file fix). Nothing
        is written: the caller decides what to do with the new contents (write, diff). In each pass the fixes of
        one file go file by file (`fix_file`); the multi-file fixes (plan 28, C6) follow, by priority, each applied
        alone with `fix_multi`, and one is left for a later pass when a file it edits already changed in this pass (by
        a fix of one file, which wins, or by a multi-file fix of higher priority: conflicts across files resolve at
        the file level). A multi-file fix is recorded as applied (or rejected) in the result of the file of its
        diagnostic; every file it changed gets a result. A refused multi-file fix is not tried again.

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
    refused: set[Fix] = set()
    multi_applied: bool = False
    while passes < options.max_passes or (multi_applied and passes < options.max_multi_file_passes):
        fixes: list[Fix] = [fix for fix in collect_fixes(plan, project, result.diagnostics, options) if not fix.multi_file or fix not in refused]
        if not fixes:
            converged = True
            break
        passes += 1
        by_path: dict[str, list[Fix]] = {}
        for fix in fixes:
            if not fix.multi_file:
                by_path.setdefault(fix.path, []).append(fix)
        touched: set[str] = set()
        multi_applied = False
        for path in sorted(by_path):
            state: _FileState = states.setdefault(path, _FileState(current[path]))
            content, applied, rejected = fix_file(plan, project, path, by_path[path], options)
            state.applied.extend(applied)
            state.rejected.extend(rejected)
            if content != current[path]:
                current[path] = content
                touched.add(path)
        for fix in sorted((fix for fix in fixes if fix.multi_file), key=priority):
            if touched & set(fix.paths):
                continue
            new_contents, refusal = fix_multi(plan, project, fix, options)
            state = states.setdefault(fix.path, _FileState(current[fix.path]))
            if refusal is not None:
                state.rejected.append(refusal)
                refused.add(fix)
                continue
            for path in fix.paths:
                states.setdefault(path, _FileState(current[path]))
            state.applied.append(fix)
            current.update(new_contents)
            touched.update(fix.paths)
            multi_applied = True
        changed: bool = bool(touched)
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
