import bisect
import dataclasses
import inspect
import re
import multiprocessing
import signal
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile
from sources.analysis.unit import analysis_cache
from sources.diagnostics.model import Diagnostic
from sources.cache.store import CacheStore
from sources.engine.memory import checkpoint
from sources.engine.incremental import CachedProject, load_project, remember_project, run_with_cache, store_results
from sources.engine.plan import ActivePlan, BoundCheck
from sources.engine.progress import CheckProgress
from sources.engine.pool import pool_start, resolve_workers
from sources.engine.runner import RunResult, run_plan
from sources.enums import FixApplicability, PoolStart, SuppressionScope
from sources.fixers.base import Fixer
from sources.fixers.conflicts import Resolution, apply_edits, priority, resolve_conflicts
from sources.fixers.model import Edit, Fix, FixContext, IndentStyle, split_edits
from sources.fixers.project import FixProject
from sources.fixers.registry import get_fixer
from sources.fixers.scope import ScopedCounter, restricted_plan
from sources.fixers.verify import encode_text, fixable_file
from sources.diagnostics.directives import Directive, has_candidate
from sources.diagnostics.fingerprint import strip_directive_comments
from sources.diagnostics.suppression import file_directives
from sources.constants import FALLBACK_PROOF, KEPT_UNITS_MEMO_KEY, PROGRESS_CHECKING, PROGRESS_COLLECTING, PROGRESS_FIX_GROUP, PROGRESS_FIXING, PROGRESS_PASS, RENAME_PUBLIC_PARAMETER, SUPPRESSION_HYGIENE_CODES, UNIT_BYTES_PER_SOURCE_BYTE, UNUSED_SUPPRESSION_FIXER, WHITESPACE_PROOF
from sources.languages.frontend import Health, Verifier


# Largest number of analyse-and-fix passes (plan 07, FIX-03).
MAX_PASSES: int = 5

# Largest number of passes when the passes after MAX_PASSES keep applying multi-file fixes (plan 28, C6): a multi-file
# fix whose edits conflict with a fix of higher priority waits for the next pass, so a run goes on while the previous
# pass applied one, up to this bound (since plan 30, the fixes that do not conflict go together in one pass).
MAX_MULTI_FILE_PASSES: int = 20

# Primitive kind of the space indentation checks (C-L2, CGNU-L2) whose `unit` and `brace_levels` give the indentation
# style of the ruleset (plan 28, C8), and the modes that measure the level of a line.
SPACE_INDENTATION_KIND: str = "indentation"
SPACE_INDENTATION_MODES: frozenset[str] = frozenset({"block", "multiple_of"})

# Primitive kind of the tab indentation checks (CLINUX-L1), whose `tab_width` gives the indentation style (plan 28, C8).
TAB_INDENTATION_KIND: str = "tab_indentation"

# Estimated bytes of the units that a project of the fix engine keeps after their checks ran (KEPT_UNITS_MEMO_KEY, plan
# 30; in bytes since plan 38, MEM-05): every pass reads the units of the files again (proofs, renames, the rules of
# project scope); the oldest are dropped beyond this cap.
FIX_UNIT_CACHE_BYTES: int = 128 * 1024 * 1024

# Plan settings text of the result cache kept in memory by a fix run (`_Passes`, plan 30 FIXSPEED-07): one plan and one
# configuration for the whole run, so a constant.
FIX_CACHE_SETTINGS: str = "fix-run"

# Estimated bytes of the one-file projects that `_single_file` keeps, most recent last (plan 30, FIXSPEED-04; in bytes
# since plan 38, MEM-05): the content after the fixes of a file in one pass is its content before in the next pass,
# and every retry of a file starts from the same content.
FIX_CONTEXT_CACHE_BYTES: int = 128 * 1024 * 1024

# Key of the memo of a one-file project that keeps the counts of `_rule_counts` by plan (plan 30, FIXSPEED-04).
COUNTS_MEMO_KEY: str = "fix:counts"

# Words of the reason of a fix refused for a new finding on its own line (`_suspects`): only such refusals are
# remembered between passes (`_refusal_key`).
LOCAL_REFUSAL_MARKER: str = " gets a new finding on line "

# A line break, to number the lines of a fixed file (`_suspects`).
LINE_BREAK_PATTERN: re.Pattern[str] = re.compile("\n")

# One-file projects kept by `_single_file`: key -> (language registry, `[addon:*]` values and project files, project).
_SINGLE_FILES: "OrderedDict[tuple[Any, ...], tuple[tuple[Any, ...], ProjectContext]]" = OrderedDict()

# Lock of _SINGLE_FILES (the fix session of `jccs ui` fixes in a job thread).
_SINGLE_FILES_LOCK: threading.Lock = threading.Lock()

# Forecast cost of `fix_file` per file with fixes (seconds), compared with PARALLEL_MIN_SECONDS by `resolve_workers` to
# decide whether a pass is worth the process pool (plan 30, FIXSPEED-06; measured at 15 to 21 ms on the C projects of
# plan 30, section 2).
FIX_SECONDS_PER_FILE: float = 0.02

# Fixers whose proof reads only the text and the unit of the file it is given (plan 30, FIXSPEED-03): the edits that
# several of their multi-file fixes make in one other file (a shared header) are proved together, on the text with all
# of them, instead of once per fix.
BATCH_PROOF_KINDS: frozenset[str] = frozenset({"add_const"})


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
        parallel : int | None
            Worker processes that fix the files of a pass (plan 30, FIXSPEED-06): 1 for serial in this process, None
            for auto (the usable CPUs, serial for a small pass), N for N workers (`pool.resolve_workers`); the pool
            starts only by `fork` from the main thread, so `jccs ui` fixes serially.
        changed_lines : Mapping[str, frozenset[int] | None] | None
            `--fix --changed-lines` (plan 37, HARDEN-03): the lines a fix may edit, by file (None: every line of a new
            file; a file left out gets no fix), or None for no limit. Only the fixes of diagnostics on those lines
            whose edits all stay in them, in their own file, are applied.
    """

    applicability: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE})
    max_passes: int = MAX_PASSES
    max_multi_file_passes: int = MAX_MULTI_FILE_PASSES
    parallel: int | None = 1
    changed_lines: Mapping[str, frozenset[int] | None] | None = None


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


@dataclass(frozen=True, slots=True)
class _Deferred:
    """
        A multi-file fix collected with the proofs of its other files left for its group (plan 30, FIXSPEED-03).
        (dataclass)

        Attributes
        ----------
        fixer : Fixer
            The fixer.
        fallback : bool
            Whether the edits are a fallback (`Fixer.fallback_proof`).
        diagnostic : Diagnostic
            The diagnostic being fixed.
        parameters : Mapping[str, Any]
            Effective parameters of the check.
    """

    fixer: Fixer
    fallback: bool
    diagnostic: Diagnostic
    parameters: Mapping[str, Any]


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
    return _collect(plan, project, diagnostics, options, None, frozenset())


def _diagnostic_key(diagnostic: Diagnostic, kind: str) -> tuple[str, str, str, str, str]:
    """
        Key of a diagnostic and its fixer that stays the same from one pass to the next (offsets may move).

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.
        kind : str
            Kind of its fixer.

        Returns
        ----------
        tuple[str, str, str, str, str]
            File, rule, check, fixer kind, message.
    """
    return diagnostic.location.path, diagnostic.rule_id, diagnostic.check_id or "", kind, diagnostic.message


def diagnostic_lines(diagnostic: Diagnostic) -> range:
    """
        Lines a diagnostic spans.

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.

        Returns
        ----------
        range
            From its line to its end line (its line alone without one).
    """
    location = diagnostic.location
    return range(location.line, max(location.end_line or location.line, location.line) + 1)


def edit_lines(text: str, edits: Iterable[Edit]) -> frozenset[int]:
    """
        Lines of a text that some edits touch (an insertion touches the line it is in).

        Parameters
        ----------
        text : str
            The text before the edits.
        edits : Iterable[Edit]
            The edits.

        Returns
        ----------
        frozenset[int]
            The 1-based line numbers.
    """
    lines: set[int] = set()
    for item in edits:
        first: int = text.count("\n", 0, item.start) + 1
        last: int = text.count("\n", 0, max(item.end - 1, item.start)) + 1
        lines.update(range(first, last + 1))
    return frozenset(lines)


def _collect(plan: ActivePlan, project: ProjectContext, diagnostics: Iterable[Diagnostic], options: FixOptions, deferred: dict[Fix, _Deferred] | None,
             eager: frozenset[tuple[str, str, str, str, str]], on_file: Callable[[int, int], None] | None = None) -> list[Fix]:
    """
        `collect_fixes`, with the proofs of the other files of some multi-file fixes left for later (plan 30,
        FIXSPEED-03): when `deferred` is a mapping, a multi-file fix of a fixer of `BATCH_PROOF_KINDS` is proved in
        the file of its diagnostic only, and recorded in `deferred`; `_prove_group` proves its other files with the
        fixes of its group, if the pass applies it. The diagnostics of `eager` are proved in full here (their batch
        proof failed in an earlier pass, so their fallback is looked for as `collect_fixes` does).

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
        deferred : dict[Fix, _Deferred] | None
            Receives the fixes whose other files are still to prove, or None to prove every file here.
        eager : frozenset[tuple[str, str, str, str, str]]
            Diagnostics (`_diagnostic_key`) always proved in full.
        on_file : Callable[[int, int], None] | None
            Called with the files done and the files with fixable diagnostics: once with 0 before the first, then after
            the diagnostics of each file.

        Returns
        ----------
        list[Fix]
            One fix per fixable diagnostic.
    """
    bounds: dict[tuple[str, str], BoundCheck] = _bound_checks(plan)
    styles: dict[str, IndentStyle] = indent_styles(plan)
    fixes: list[Fix] = []
    candidates: list[tuple[Diagnostic, Fixer, SourceFile]] = []
    for diagnostic in diagnostics:
        if diagnostic.fix not in options.applicability:
            continue
        found: Fixer | None = get_fixer(diagnostic.fix_kind, plan.fixers)
        known: SourceFile | None = project.files.get(diagnostic.location.path)
        if found is not None and known is not None and fixable_file(known):
            candidates.append((diagnostic, found, known))
    total: int = len({known.path for _, _, known in candidates})
    done: set[str] = set()
    if on_file is not None and total:
        on_file(0, total)
    for position, (diagnostic, fixer, source) in enumerate(candidates):
        if on_file is not None and position and candidates[position - 1][2].path != source.path:
            done.add(candidates[position - 1][2].path)
            on_file(len(done), total)
        bound: BoundCheck | None = bounds.get((diagnostic.rule_id, diagnostic.check_id or ""))
        parameters: Mapping[str, Any] = MappingProxyType({**(bound.parameters if bound is not None else {}), RENAME_PUBLIC_PARAMETER: plan.rename_public})
        context: FixContext = _context(project, diagnostic, source.path, styles, parameters)

        def other(path: str, diagnostic: Diagnostic = diagnostic, parameters: Mapping[str, Any] = parameters) -> FixContext:
            return _context(project, diagnostic, path, styles, parameters)

        later: bool = deferred is not None and fixer.kind in BATCH_PROOF_KINDS and _diagnostic_key(diagnostic, fixer.kind) not in eager
        applicability: FixApplicability = diagnostic.fix
        fallback: bool = False
        allowed: frozenset[int] | None = frozenset()
        if options.changed_lines is not None:
            if source.path not in options.changed_lines:
                continue
            allowed = options.changed_lines[source.path]
            if allowed is not None and not any(line in allowed for line in diagnostic_lines(diagnostic)):
                continue
        edits, extra = split_edits(source.path, fixer.propose(context))
        if options.changed_lines is not None and (extra or (allowed is not None and not edit_lines(source.text, edits) <= allowed)):
            continue
        if extra and (not edits or not _editable(project, source.path, extra)):
            edits, extra = (), ()
        held: bool = later and bool(extra) and _needs_proof(fixer, applicability)
        if edits and _needs_proof(fixer, applicability) and not _proven(fixer, context, () if held else extra, edits, False, other):
            edits, extra = (), ()
        if not edits and applicability is FixApplicability.SAFE and FixApplicability.UNSAFE in options.applicability:
            edits, extra = split_edits(source.path, fixer.fallback(context))
            applicability = FixApplicability.UNSAFE
            fallback = True
            if extra and (not edits or not _editable(project, source.path, extra)):
                edits, extra = (), ()
            held = later and bool(extra)
            if edits and not _proven(fixer, context, () if held else extra, edits, True, other):
                edits, extra = (), ()
        if not edits:
            continue
        proofs: tuple[str, ...] = fixer.declared_proofs() if applicability is diagnostic.fix else (FALLBACK_PROOF,)
        fix: Fix = Fix(source.path, diagnostic.rule_id, diagnostic.check_id, fixer.kind, fixer.description, edits, applicability, diagnostic, proofs, extra)
        if held and extra and deferred is not None:
            deferred[fix] = _Deferred(fixer, fallback, diagnostic, parameters)
        fixes.append(fix)
    if on_file is not None and total:
        on_file(total, total)
    return fixes


def _prove_group(plan: ActivePlan, project: ProjectContext, group: tuple[Fix, ...], deferred: Mapping[Fix, _Deferred],
                 eager: set[tuple[str, str, str, str, str]]) -> tuple[Fix, ...]:
    """
        Prove the other files of the deferred fixes of a group (plan 30, FIXSPEED-03): the edits that the fixes of one
        fixer make in one file are proved together, once, on the text with all of them; when that proof fails, each
        fix is proved alone, as `collect_fixes` does. A fix that fails alone is left out of the pass and its
        diagnostic joins `eager`, so that the next pass proves it in full and looks for its fallback.

        Parameters
        ----------
        plan : ActivePlan
            The plan (indentation styles).
        project : ProjectContext
            The project the fixes were proposed for.
        group : tuple[Fix, ...]
            Fixes of a group (`_multi_groups`).
        deferred : Mapping[Fix, _Deferred]
            The fixes whose other files are still to prove.
        eager : set[tuple[str, str, str, str, str]]
            Diagnostics to prove in full from the next pass on (extended in place).

        Returns
        ----------
        tuple[Fix, ...]
            The fixes of the group whose proofs hold, in the same order.
    """
    held: list[Fix] = [fix for fix in group if fix in deferred]
    if not held:
        return group
    styles: dict[str, IndentStyle] = indent_styles(plan)
    buckets: dict[tuple[str, str, bool], list[Fix]] = {}
    for fix in held:
        for path, _ in fix.extra_edits:
            buckets.setdefault((path, fix.kind, deferred[fix].fallback), []).append(fix)
    failed: set[Fix] = set()
    for (path, _, fallback), fixes in sorted(buckets.items(), key=lambda item: item[0]):
        first: _Deferred = deferred[fixes[0]]
        check: Any = first.fixer.fallback_proof if fallback else first.fixer.proof
        context: FixContext = _context(project, first.diagnostic, path, styles, first.parameters)
        if check(context, apply_edits(context.source.text, resolve_conflicts(fixes, path).edits)):
            continue
        for fix in fixes:
            alone: _Deferred = deferred[fix]
            own: FixContext = _context(project, alone.diagnostic, path, styles, alone.parameters)
            if not check(own, apply_edits(own.source.text, dict(fix.extra_edits)[path])):
                failed.add(fix)
    for fix in failed:
        eager.add(_diagnostic_key(fix.diagnostic, fix.kind))
    return tuple(fix for fix in group if fix not in failed)


def _single_file(project: ProjectContext, path: str, content: bytes) -> ProjectContext:
    """
        Project made of one file, parsed with the typedef names of the whole project, and detected like in the
        whole project (same languages, `[files]` entries and checked languages: a `.h` file mapped to another
        language keeps it). The last projects are kept up to FIX_CONTEXT_CACHE_BYTES estimated bytes (plan 30, FIXSPEED-04;
        plan 38, MEM-05): a one-file project
        depends only on these inputs, and its memo keeps its counts (`_rule_counts`).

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
    refs: tuple[Any, ...] = (project.languages, project.addon_settings, project.project_files)
    key: tuple[Any, ...] = (path, content, project.type_names, project.file_kinds, project.checked, id(project.languages))
    with _SINGLE_FILES_LOCK:
        found: tuple[tuple[Any, ...], ProjectContext] | None = _SINGLE_FILES.get(key)
        if found is not None and found[0][0] is refs[0] and found[0][1:] == refs[1:]:
            _SINGLE_FILES.move_to_end(key)
            return found[1]
    built: ProjectContext = build_project_context({path: content}, extra_type_names=project.type_names, languages=project.languages,
                                                  addon_settings=project.addon_settings, project_files=project.project_files,
                                                  file_kinds=project.file_kinds, checked=project.checked)
    with _SINGLE_FILES_LOCK:
        _SINGLE_FILES[key] = (refs, built)
        while len(_SINGLE_FILES) > 1 and sum(len(cached[1]) for cached in _SINGLE_FILES) * UNIT_BYTES_PER_SOURCE_BYTE > FIX_CONTEXT_CACHE_BYTES:
            _SINGLE_FILES.popitem(last=False)
    return built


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
        C3), so a fix that creates a finding of any rule is seen, not only of the rule it fixes. The counts are kept in
        the memo of the one-file project, by the rules and settings of the plan (plan 30, FIXSPEED-04).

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
    refs: tuple[Any, ...] = (*plan.rules, plan.overrides, plan.layer, plan.fixers, plan.suppressions)
    key: tuple[Any, ...] = (path, tuple(id(item) for item in refs))
    memo: dict[tuple[Any, ...], tuple[tuple[Any, ...], _Counts]] = project._memo.setdefault(COUNTS_MEMO_KEY, {})
    found: tuple[tuple[Any, ...], _Counts] | None = memo.get(key)
    if found is not None and len(found[0]) == len(refs) and all(first is second for first, second in zip(found[0], refs)):
        return found[1]
    diagnostics: tuple[Diagnostic, ...] = tuple(run_plan(plan, project, [path]).diagnostics)
    counts: _Counts = _Counts(
        Counter(item.rule_id for item in diagnostics if not item.review or item.fix is not FixApplicability.NONE),
        Counter(item.rule_id for item in diagnostics if not item.review),
        diagnostics,
        project,
    )
    memo[key] = (refs, counts)
    return counts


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
         counter: ScopedCounter, options: FixOptions) -> tuple[bytes, Resolution, str | None, frozenset[str], _Counts | None]:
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
        tuple[bytes, Resolution, str | None, frozenset[str], _Counts | None]
            New content, conflict resolution, why the result is rejected (None when it is accepted), the rules that got
            more findings, and the counts of the result (None when it was rejected before they were counted).
    """
    checkpoint()
    source = project.files[path]
    resolution: Resolution = resolve_conflicts(fixes)
    content: bytes = encode_text(source, apply_edits(source.text, resolution.edits))
    safe: bool = all(fix.applicability is FixApplicability.SAFE for fix in resolution.kept)
    problem: str | None = None if safe else _safe_part(project, before, path, resolution.kept)
    if problem is not None:
        return content, resolution, problem, frozenset(), None
    after: ProjectContext = _single_file(project, path, content)
    problem = _health(before, after, path, resolution.kept) or _directives_kept(before, after, path, resolution.kept)
    if problem is not None:
        return content, resolution, problem, frozenset(), None
    base, counts = _with_scope(plan, counter, content, baseline, _rule_counts(_local_plan(plan, counter), after, path))
    problem, grown = _regression(plan, base, counts, (fix.rule_id for fix in resolution.kept), options)
    return content, resolution, problem, grown, counts


def _line_starts(text: str) -> list[int]:
    """
        Offsets of the line breaks of a text, for `_line_of`.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[int]
            Offset of each `\\n`, in order.
    """
    return [match.start() for match in LINE_BREAK_PATTERN.finditer(text)]


def _line_of(breaks: list[int], offset: int) -> int:
    """
        1-based line of an offset.

        Parameters
        ----------
        breaks : list[int]
            Offsets of the line breaks (`_line_starts`).
        offset : int
            The offset.

        Returns
        ----------
        int
            The line.
    """
    return bisect.bisect_left(breaks, offset) + 1


def _suspects(text: str, path: str, resolution: Resolution, baseline: _Counts, after: _Counts, grown: frozenset[str]) -> list[tuple[str, list[Fix], bool]]:
    """
        The fixes of a rejected batch that may cause the new findings of the grown rules (plan 37, HARDEN-44), grouped
        by finding: the fixes whose edits touch the line of a new one-line finding of the batch, or the fixes inside
        the lines of a longer one, where the lines they replaced had no finding of that rule before. A line ending fix that pushes its line past
        the column limit is the only fix of its group; the fixes that make a function too long share the group of
        that function. A fix may be in several groups.

        Parameters
        ----------
        text : str
            Original text of the file.
        path : str
            The file.
        resolution : Resolution
            Conflict resolution of the batch (its kept fixes and applied edits).
        baseline : _Counts
            Diagnostics before fixing.
        after : _Counts
            Diagnostics of the batch.
        grown : frozenset[str]
            Rules that got new findings no fix of the run clears (`_regression`).

        Returns
        ----------
        list[tuple[str, list[Fix], bool]]
            Each group with the reason that names its first finding, and whether its fixes are on that line (True) or
            inside its lines (False), in the order of the file.
    """
    if not grown:
        return []
    old_cover: dict[str, set[int]] = {rule_id: set() for rule_id in grown}
    for item in baseline.diagnostics:
        if item.rule_id in grown and not item.review and item.location.path == path:
            old_cover[item.rule_id].update(range(item.location.line, (item.location.end_line or item.location.line) + 1))
    fixed_text: str = apply_edits(text, resolution.edits)
    old_texts: list[str] = text.splitlines()
    new_texts: list[str] = fixed_text.splitlines()
    # A finding of the batch is new unless the original had one of the same rule on a line of the same text (the
    # lines a fix moved keep their findings: a removed blank line shifts the lines after it).
    known: Counter[tuple[str, str]] = Counter(
        (item.rule_id, old_texts[item.location.line - 1] if 0 < item.location.line <= len(old_texts) else "")
        for item in baseline.diagnostics if item.rule_id in grown and not item.review and item.location.path == path
    )
    findings: list[tuple[str, int, int]] = []
    for rule_id, line, end_line in sorted({
        (item.rule_id, item.location.line, item.location.end_line or item.location.line)
        for item in after.diagnostics if item.rule_id in grown and not item.review and item.location.path == path
    }, key=lambda finding: (finding[1], finding[0])):
        key: tuple[str, str] = (rule_id, new_texts[line - 1] if 0 < line <= len(new_texts) else "")
        if known[key] > 0:
            known[key] -= 1
        else:
            findings.append((rule_id, line, end_line))
    old_breaks: list[int] = _line_starts(text)
    new_breaks: list[int] = _line_starts(fixed_text)
    shift: dict[Edit, int] = {}
    delta: int = 0
    for edit in resolution.edits:
        shift.setdefault(edit, delta)
        delta += len(edit.replacement) - (edit.end - edit.start)
    on_line: dict[tuple[str, int, int], list[Fix]] = {}
    in_span: dict[tuple[str, int, int], list[Fix]] = {}
    for fix in resolution.kept:
        for edit in fix.edits:
            if edit not in shift:
                continue
            start: int = edit.start + shift[edit]
            first: int = _line_of(new_breaks, start)
            last: int = _line_of(new_breaks, max(start, start + len(edit.replacement) - 1))
            old_span: range = range(_line_of(old_breaks, edit.start), _line_of(old_breaks, max(edit.start, edit.end - 1)) + 1)
            for finding in findings:
                rule_id, line, end_line = finding
                if line > last:
                    break
                if end_line < first or any(number in old_cover[rule_id] for number in old_span):
                    continue
                for table in ((on_line, in_span) if first <= line else (in_span,)):
                    members: list[Fix] = table.setdefault(finding, [])
                    if fix not in members:
                        members.append(fix)
    groups: list[tuple[str, list[Fix], bool]] = []
    for finding in findings:
        # The fixes on the line of a one-line finding (a line past the column limit), or every fix inside a longer
        # one (a function past its line budget). A finding the joined lines of a macro carry starts on its line too.
        members = (on_line.get(finding) if finding[1] == finding[2] else None) or in_span.get(finding) or []
        if members:
            groups.append((f"rule {finding[0]} gets a new finding on line {finding[1]}", members, finding[1] == finding[2]))
    return groups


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
           accepted: list[Fix], rejected: list[RejectedFix], options: FixOptions, alone: bool = True) -> bytes | None:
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
        alone : bool
            Whether a single fix that fails is tried alone before it is rejected (False for the suspects of
            `_suspects`, whose group shows they fail on their own lines).

        Returns
        ----------
        bytes | None
            Content with every accepted fix after this step, or None when the step accepted nothing.
    """
    if not group:
        return None
    candidate, combined, reason, _, _ = _try(plan, project, before, path, accepted + group, baseline, counter, options)
    if reason is None and len(combined.kept) == len(accepted) + len(group):
        accepted.extend(group)
        return candidate
    if len(group) == 1:
        if accepted and alone:
            reason = _try(plan, project, before, path, group, baseline, counter, options)[2]
        if reason is not None:
            rejected.append(RejectedFix(group[0], reason))
        return None
    middle: int = len(group) // 2
    first: bytes | None = _split(plan, project, before, path, group[:middle], baseline, counter, accepted, rejected, options, alone)
    second: bytes | None = _split(plan, project, before, path, group[middle:], baseline, counter, accepted, rejected, options, alone)
    return second or first


def _one_each(plan: ActivePlan, project: ProjectContext, before: ProjectContext, path: str, group: list[Fix], reason: str, baseline: _Counts,
              counter: ScopedCounter, accepted: list[Fix], rejected: list[RejectedFix], options: FixOptions) -> bytes | None:
    """
        Try a group of suspects of `_suspects` on the same line on top of the accepted fixes (plan 37, HARDEN-44):
        the whole group first, then each fix in turn. The fixes of such a group edit the line of the new finding, so
        most of them fail (each of the line ending fixes that join a macro into one line too long): one try per fix
        costs less than halves.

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
            The suspects.
        reason : str
            Why the group is suspected: the reason of the fixes of the group that fail.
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
            Content with every accepted fix, or None when no fix of the group was accepted.
    """
    content: bytes | None = None
    for members in ([group] if len(group) > 1 else []) + [[fix] for fix in group]:
        if all(fix in accepted for fix in members):
            continue
        candidate, combined, problem, _, _ = _try(plan, project, before, path, accepted + members, baseline, counter, options)
        if problem is None and len(combined.kept) == len(accepted) + len(members):
            accepted.extend(members)
            content = candidate
            if len(members) > 1:
                return content
        elif len(members) == 1 and problem is not None:
            rejected.append(RejectedFix(members[0], reason))
    return content


def fix_file(plan: ActivePlan, project: ProjectContext, path: str, fixes: list[Fix], options: FixOptions = FixOptions()) -> tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]:
    """
        Apply the fixes of one file with verification (plan 07, pipeline steps 4-6): all together first; when
        the result is rejected because rules got new findings, the fixes that may cause them (`_suspects`, plan 37
        HARDEN-44) are set aside and the others tried again: when they pass, a suspect alone in its group is rejected
        and each larger group is tried by halves on top of them; otherwise, the whole batch goes by halves down to
        single fixes (`_one_by_one`). Every rule of the plan is counted on the file before and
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
    content, resolution, problem, grown, counts = _try(plan, project, before, path, fixes, baseline, counter, options)
    if problem is None:
        return content, resolution.kept, ()
    blamed: list[RejectedFix] = []
    candidates: tuple[Fix, ...] = resolution.kept
    grown_first: frozenset[str] = grown
    groups: list[tuple[str, list[Fix], bool]] = _suspects(source.text, path, resolution, baseline, counts, grown) if counts is not None else []
    if groups:
        suspects: set[Fix] = {fix for _, members, _ in groups for fix in members}
        rest: list[Fix] = [fix for fix in resolution.kept if fix not in suspects]
        candidate, retried, problem, grown, _ = _try(plan, project, before, path, rest, baseline, counter, options)
        if problem is None and len(retried.kept) == len(rest):
            passed: list[Fix] = list(rest)
            refused: list[RejectedFix] = []
            content = candidate if rest else source.raw
            watched_plan: ActivePlan = restricted_plan(plan, {fix.rule_id for fix in resolution.kept} | grown_first)
            decided: set[Fix] = set()
            for reason, members, same_line in groups:
                left: list[Fix] = [fix for fix in members if fix not in decided]
                decided.update(left)
                if len(left) == 1:
                    # The only fix left that edits the lines of the new finding: the others of its group were kept or
                    # refused, and the kept fixes passed without this finding, so this fix is its cause.
                    refused.append(RejectedFix(left[0], reason))
                elif left and same_line:
                    content = _one_each(watched_plan, project, before, path, left, reason, baseline, counter, passed, refused, options) or content
                elif left:
                    # The fixes inside a function past its budget: few of them are the cause, halves find them.
                    content = _split(watched_plan, project, before, path, left, baseline, counter, passed, refused, options, alone=False) or content
            # The groups were tried with the fixed and grown rules only: the result is checked once with every rule.
            if not passed:
                return source.raw, (), tuple(refused)
            if _try(plan, project, before, path, passed, baseline, counter, options)[2] is None:
                return content, tuple(passed), tuple(refused)
        blamed = [RejectedFix(members[0], reason) for reason, members, _ in groups if len(members) == 1]
        candidates = tuple(fix for fix in resolution.kept if fix not in {item.fix for item in blamed})
    watched: set[str] = {fix.rule_id for fix in candidates} | grown
    while True:
        content, accepted, rejected = _one_by_one(restricted_plan(plan, watched), project, before, path, candidates, baseline, counter, options)
        if not accepted:
            return source.raw, (), (*blamed, *rejected)
        _, _, problem, grown, _ = _try(plan, project, before, path, accepted, baseline, counter, options)
        if problem is None:
            return content, tuple(accepted), (*blamed, *rejected)
        if grown <= watched:
            content, accepted, rejected = _one_by_one(plan, project, before, path, candidates, baseline, counter, options)
            return content, tuple(accepted), (*blamed, *rejected)
        watched |= grown


def _verify_multi(plan: ActivePlan, project: ProjectContext, fixes: tuple[Fix, ...], options: FixOptions) -> tuple[dict[str, bytes], str | None]:
    """
        Apply some multi-file fixes together and verify every file they edit (plan 28, C6; plan 30, FIXSPEED-02): each
        file is verified as a fixed file is (`_health`: same program or no new parse error, with the proofs of the fixes
        that edit it; the rules of the plan counted before and after, C3). The rules of project scope are counted once
        on the project with every edited file replaced (`ScopedCounter.compare_files`), in the edited files and the
        files whose cross-file dependencies changed. The count of each fixed rule must go down in the files of its
        diagnostics; no file may get a finding that no fix of the run clears. A file that fails rejects the whole set.

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        project : ProjectContext
            The whole project (the content the fixes were proposed for).
        fixes : tuple[Fix, ...]
            The fixes, without conflicts between them (`resolve_conflicts`), in priority order.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[dict[str, bytes], str | None]
            New content of every edited file, and why the set is rejected (None when it is accepted); for one fix, the
            reason names the file that failed, as `fix_multi` reports it.
    """
    resolution: Resolution = resolve_conflicts(fixes)
    contents: dict[str, bytes] = {}
    for path, edits in resolution.files.items():
        source: SourceFile = project.files[path]
        contents[path] = encode_text(source, apply_edits(source.text, edits))
    named: bool = any(fix.multi_file for fix in fixes)
    counter: ScopedCounter = ScopedCounter(plan, project, fixes[0].path)
    local: ActivePlan = _local_plan(plan, counter)
    scoped_before: tuple[Diagnostic, ...] = ()
    scoped_after: tuple[Diagnostic, ...] = ()
    whole: ProjectContext = project
    if counter.active:
        scoped_before, scoped_after, whole = counter.compare_files(contents, counter.rule_ids)
    for path in sorted(contents):
        editing: tuple[Fix, ...] = tuple(fix for fix in fixes if path in fix.files)
        before: ProjectContext = _single_file(project, path, project.files[path].raw)
        after: ProjectContext = _single_file(project, path, contents[path])
        problem: str | None = _health(before, after, path, editing) or _directives_kept(before, after, path, editing)
        if problem is None:
            baseline: _Counts = _rule_counts(local, before, path)
            counts: _Counts = _rule_counts(local, after, path)
            if counter.active:
                baseline = _merged(baseline, tuple(item for item in scoped_before if item.location.path == path), project)
                counts = _merged(counts, tuple(item for item in scoped_after if item.location.path == path), whole)
            problem = _regression(plan, baseline, counts, (fix.rule_id for fix in fixes if fix.path == path), options)[0]
        if problem is not None:
            return {}, f"in {path}: {problem}" if named else problem
    for path in sorted({item.location.path for item in (*scoped_before, *scoped_after)} - set(contents)):
        empty: _Counts = _Counts(Counter(), Counter(), (), project)
        baseline = _merged(empty, tuple(item for item in scoped_before if item.location.path == path), project)
        counts = _merged(dataclasses.replace(empty, project=whole), tuple(item for item in scoped_after if item.location.path == path), whole)
        problem = _regression(plan, baseline, counts, (), options)[0]
        if problem is not None:
            return {}, f"in {path}: {problem}"
    return contents, None


def fix_multi(plan: ActivePlan, project: ProjectContext, fix: Fix, options: FixOptions = FixOptions()) -> tuple[dict[str, bytes], RejectedFix | None]:
    """
        Apply one multi-file fix with verification (plan 28, C6): its edits are applied to every file it edits, and
        each file is verified as a fixed file is (`_verify_multi`). A file that fails rejects the whole fix.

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
    contents, problem = _verify_multi(plan, project, (fix,), options)
    return (contents, None) if problem is None else ({}, RejectedFix(fix, problem))


def fix_multi_group(plan: ActivePlan, project: ProjectContext, fixes: Iterable[Fix],
                    options: FixOptions = FixOptions()) -> tuple[dict[str, bytes], tuple[Fix, ...], tuple[RejectedFix, ...]]:
    """
        Apply a group of multi-file fixes without conflicts between them, together (plan 30, FIXSPEED-02): the whole
        group is verified once (`_verify_multi`); when it fails, the fixes that pass are found by halves, as
        `_one_by_one` does for one file: a part that passes with the fixes kept before it is kept, a part that fails
        is split, down to single fixes; a single fix that fails alone is rejected with the reason `fix_multi` gives,
        one that fails only with others waits for the next pass.

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        project : ProjectContext
            The whole project (the content the fixes were proposed for).
        fixes : Iterable[Fix]
            The fixes, in priority order.
        options : FixOptions
            Applicability levels of the run.

        Returns
        ----------
        tuple[dict[str, bytes], tuple[Fix, ...], tuple[RejectedFix, ...]]
            New content of every file edited by the accepted fixes, the accepted fixes, the rejected fixes.
    """
    group: tuple[Fix, ...] = tuple(fixes)
    if not group:
        return {}, (), ()
    contents, problem = _verify_multi(plan, project, group, options)
    if problem is None:
        return contents, group, ()
    if len(group) == 1:
        return {}, (), (RejectedFix(group[0], problem),)
    accepted: list[Fix] = []
    rejected: list[RejectedFix] = []
    kept: dict[str, bytes] = {}

    def split(part: tuple[Fix, ...]) -> None:
        nonlocal kept
        if not part:
            return
        candidate, reason = _verify_multi(plan, project, (*accepted, *part), options)
        if reason is None:
            accepted.extend(part)
            kept = candidate
            return
        if len(part) == 1:
            if accepted:
                reason = _verify_multi(plan, project, part, options)[1]
            if reason is not None:
                rejected.append(RejectedFix(part[0], reason))
            return
        middle: int = len(part) // 2
        split(part[:middle])
        split(part[middle:])

    middle: int = len(group) // 2
    split(group[:middle])
    split(group[middle:])
    return kept, tuple(accepted), tuple(rejected)


# What the parent of a forked fix pass shares with its workers (plan 30, FIXSPEED-06): the plan, the project of the
# start of the pass, the fixes by file and the options; set before the fork, read by `_fix_worker`.
_FIX_STATE: tuple[ActivePlan, ProjectContext, Mapping[str, list[Fix]], FixOptions] | None = None


def _initialize_fix_worker() -> None:
    """
        Initializer of a worker of a fix pass: Ctrl+C is left to the parent, which stops the pool (as for the check,
        `sources/engine/pool.py`).

        Returns
        ----------
        None
            Nothing.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def _fix_worker(path: str) -> tuple[str, bytes, tuple[int, ...], tuple[tuple[int, str], ...]]:
    """
        `fix_file` of one file in a forked worker (plan 30, FIXSPEED-06). The fixes are named by their position in the
        list of the file, which the parent holds too, so that no diagnostic crosses the process boundary.

        Parameters
        ----------
        path : str
            The file.

        Returns
        ----------
        tuple[str, bytes, tuple[int, ...], tuple[tuple[int, str], ...]]
            The file, its new content, the positions of the applied fixes, the positions and reasons of the rejected
            ones.
    """
    assert _FIX_STATE is not None
    plan, project, by_path, options = _FIX_STATE
    fixes: list[Fix] = by_path[path]
    position: dict[int, int] = {id(fix): index for index, fix in enumerate(fixes)}
    content, applied, rejected = fix_file(plan, project, path, fixes, options)
    return path, content, tuple(position[id(fix)] for fix in applied), tuple((position[id(item.fix)], item.reason) for item in rejected)


def _refusal_key(project: ProjectContext, fix: Fix) -> tuple[Any, ...]:
    """
        What makes a rejected fix the same in a later pass (plan 37, HARDEN-44): its rule, check and kind, and each
        edit as the text of the lines it starts on, the text it replaces and its replacement. Offsets are left out, as
        the fixes of a pass move the lines below them; a change of an edited line gives another key.

        Parameters
        ----------
        project : ProjectContext
            The project of the pass (the text of the fix).
        fix : Fix
            The fix.

        Returns
        ----------
        tuple[Any, ...]
            The key.
    """
    text: str = project.files[fix.path].text if fix.path in project.files else ""
    edits: list[tuple[str, str, str]] = []
    for edit in fix.edits:
        start: int = text.rfind("\n", 0, edit.start) + 1
        end: int = text.find("\n", edit.end)
        edits.append((text[start:end if end >= 0 else len(text)], text[edit.start:edit.end], edit.replacement))
    return (fix.path, fix.rule_id, fix.check_id, fix.kind, tuple(edits))


def _fix_files(plan: ActivePlan, project: ProjectContext, by_path: Mapping[str, list[Fix]], options: FixOptions,
               on_file: Callable[[int], None] | None = None) -> dict[str, tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]]:
    """
        `fix_file` of every file of a pass, in path order: in the process pool when the pass is large enough and the
        pool may fork (plan 30, FIXSPEED-06: `options.parallel`, `resolve_workers` with FIX_SECONDS_PER_FILE, `fork`
        from the main thread only), else one after the other. Each file reads only the project of the start of the
        pass, so the result does not depend on the worker count. A worker that dies makes the pass run serially.

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        project : ProjectContext
            The project of the start of the pass.
        by_path : Mapping[str, list[Fix]]
            Fixes of one file, by file.
        options : FixOptions
            Applicability levels and worker count.
        on_file : Callable[[int], None] | None
            Called with the number of files done after each file (in path order with the pool too).

        Returns
        ----------
        dict[str, tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]]
            New content, applied and rejected fixes of each file, in path order.
    """
    global _FIX_STATE
    paths: list[str] = sorted(by_path)
    workers: int = 1
    if len(paths) > 1 and pool_start() is PoolStart.FORK and threading.current_thread() is threading.main_thread():
        workers = min(resolve_workers(options.parallel, FIX_SECONDS_PER_FILE * len(paths), len(paths)), len(paths))
    if workers > 1:
        _FIX_STATE = (plan, project, by_path, options)
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("fork"), initializer=_initialize_fix_worker) as executor:
                results: dict[str, tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]] = {}
                for path, content, applied, rejected in executor.map(_fix_worker, paths, chunksize=max(1, len(paths) // (workers * 4))):
                    fixes: list[Fix] = by_path[path]
                    results[path] = (content, tuple(fixes[index] for index in applied), tuple(RejectedFix(fixes[index], reason) for index, reason in rejected))
                    if on_file is not None:
                        on_file(len(results))
            return results
        except (BrokenProcessPool, OSError):
            pass
        finally:
            _FIX_STATE = None
    serial: dict[str, tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]] = {}
    for path in paths:
        serial[path] = fix_file(plan, project, path, by_path[path], options)
        if on_file is not None:
            on_file(len(serial))
    return serial


class _Passes:
    """
        Analysis of the contents after each pass of `fix_project` (plan 30, FIXSPEED-07): the result cache of the check
        (`sources/engine/incremental.py`) kept in memory for the run, so that a file whose content, typedef names,
        hints and dependency digests did not change keeps its facts and its diagnostics, and only the changed files and
        the files that depend on them are analysed and checked again; the checks that are never cached (those that span
        the file set) run on every file, as in a cached check run.
        (class)

        Attributes
        ----------
        store : CacheStore
            The cache, in memory only.
        options : dict[str, Any]
            Keyword arguments of `load_project`.
        targets : list[str] | None
            Files to analyse (None: every file).
    """

    def __init__(self, root: str, skipped: Mapping[str, str] | None, context: Mapping[str, Any], targets: list[str] | None) -> None:
        """
            Open the cache.

            Parameters
            ----------
            root : str
                Display name of the project root.
            skipped : Mapping[str, str] | None
                Files listed without content.
            context : Mapping[str, Any]
                The `analysis` of `fix_project`.
            targets : list[str] | None
                Files to analyse (None: every file).

            Returns
            ----------
            None
                Nothing.
        """
        self.store: CacheStore = CacheStore(None, Path(), "fix", read_only=True)
        self.options: dict[str, Any] = {"root": root, "skipped": dict(skipped or {}), **context}
        self.targets: list[str] | None = targets

    def remember(self, plan: ActivePlan, project: ProjectContext, result: RunResult) -> None:
        """
            Store the facts and the diagnostics of a run made without the cache (the first pass).

            Parameters
            ----------
            plan : ActivePlan
                The plan.
            project : ProjectContext
                The project the run analysed.
            result : RunResult
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        store_results(plan, remember_project(project, self.store), result, self.store, FIX_CACHE_SETTINGS)

    def analyse(self, plan: ActivePlan, contents: Mapping[str, bytes], on_file: Callable[[int, int], None] | None = None) -> tuple[ProjectContext, RunResult]:
        """
            Project and run of new contents, with the facts and diagnostics of the files that did not change.

            Parameters
            ----------
            plan : ActivePlan
                The plan.
            contents : Mapping[str, bytes]
                Content of every file.
            on_file : Callable[[int, int], None] | None
                Called with the files checked and the files to check, after the files served by the cache and after
                each other file.

            Returns
            ----------
            tuple[ProjectContext, RunResult]
                The project and the run.
        """
        loaded: CachedProject = load_project(contents, store=self.store, **self.options)
        project: ProjectContext = _kept(loaded.project)
        targets: list[str] = self.targets if self.targets is not None else list(project.files)
        report: Callable[[Sequence[str]], None] | None = None
        if on_file is not None:
            total: int = len([path for path in set(targets) if path in project.files])
            checked: list[int] = [0]
            notify: Callable[[int, int], None] = on_file

            def report(paths: Sequence[str]) -> None:
                checked[0] += len(paths)
                notify(checked[0], total)

        result, _ = run_with_cache(plan, loaded, targets, self.store, FIX_CACHE_SETTINGS, report)
        return project, result


def _step(step: str, number: int) -> str:
    """
        Name of a step of the progress of `fix_project`: the step alone in the first pass, with its pass from the second
        pass on (PROGRESS_PASS).

        Parameters
        ----------
        step : str
            PROGRESS_FIXING or PROGRESS_CHECKING.
        number : int
            The pass, from 1.

        Returns
        ----------
        str
            The name.
    """
    return step if number == 1 else PROGRESS_PASS.format(step=step, number=number)


def _kept(project: ProjectContext) -> ProjectContext:
    """
        Make a project of the fix engine keep its units after their checks ran, up to FIX_UNIT_CACHE_BYTES estimated bytes
        (KEPT_UNITS_MEMO_KEY, plan 30): every pass reads them again.

        Parameters
        ----------
        project : ProjectContext
            A project built by the fix engine.

        Returns
        ----------
        ProjectContext
            The same project.
    """
    project._memo.setdefault(KEPT_UNITS_MEMO_KEY, (FIX_UNIT_CACHE_BYTES, OrderedDict()))
    return project


def _distinct(fixes: Iterable[Fix]) -> list[Fix]:
    """
        Multi-file fixes without the copies: two diagnostics of one name (its declaration in a header and its
        definition) may give the same edits in the same files; only the first, in priority order, is applied, the
        others are fixed by it (the engine applied one multi-file fix per file and pass before plan 30, so the copy
        found nothing left to fix in the next pass).

        Parameters
        ----------
        fixes : Iterable[Fix]
            Fixes in priority order.

        Returns
        ----------
        list[Fix]
            The fixes whose edits differ from every fix before them.
    """
    seen: set[tuple[tuple[str, tuple[Edit, ...]], ...]] = set()
    kept: list[Fix] = []
    for fix in fixes:
        key: tuple[tuple[str, tuple[Edit, ...]], ...] = tuple(sorted(fix.files.items()))
        if key not in seen:
            seen.add(key)
            kept.append(fix)
    return kept


def _multi_groups(fixes: Iterable[Fix]) -> list[tuple[Fix, ...]]:
    """
        Groups of multi-file fixes linked by the files they edit (union-find over `Fix.paths`, plan 30 FIXSPEED-02):
        two fixes that edit a common file, directly or through other fixes, are in one group. Each group keeps the
        priority order of the fixes; groups come in the order of their first fix.

        Parameters
        ----------
        fixes : Iterable[Fix]
            Fixes without conflicts between them, in priority order.

        Returns
        ----------
        list[tuple[Fix, ...]]
            The groups.
    """
    ordered: list[Fix] = list(fixes)
    parent: dict[str, str] = {}

    def find(path: str) -> str:
        parent.setdefault(path, path)
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    for fix in ordered:
        paths: tuple[str, ...] = tuple(fix.paths)
        for other in paths[1:]:
            parent[find(other)] = find(paths[0])
    groups: dict[str, list[Fix]] = {}
    for fix in ordered:
        groups.setdefault(find(fix.path), []).append(fix)
    return [tuple(group) for group in groups.values()]


def fix_project(
        plan: ActivePlan,
        contents: Mapping[str, bytes],
        *,
        targets: Iterable[str] | None = None,
        skipped: Mapping[str, str] | None = None,
        root: str = ".",
        options: FixOptions = FixOptions(),
        analysis: Mapping[str, Any] | None = None,
        start: tuple[ProjectContext, RunResult] | None = None,
        progress: Callable[[CheckProgress], None] | None = None,
) -> FixOutcome:
    """
        Fix a project in memory (plan 07, section 4): analyse, collect, resolve conflicts, apply with
        verification, and repeat on the new contents until nothing changes or the pass cap is reached
        (`max_passes`, raised to `max_multi_file_passes` while each pass applies a multi-file fix). Nothing
        is written: the caller decides what to do with the new contents (write, diff). In each pass the fixes of
        one file go file by file (`fix_file`, in the process pool when `options.parallel` allows it, plan 30
        FIXSPEED-06); the multi-file fixes (plan 28, C6) follow: those whose files no fix of one file changed in the
        pass are resolved together by priority, grouped by the files they share, and each group is applied at once
        (`fix_multi_group`, plan 30 FIXSPEED-02); a fix that conflicts with one of higher priority waits for the next
        pass. A multi-file fix is recorded as applied (or rejected) in the result of the file of its diagnostic; every
        file it changed gets a result. A refused multi-file fix is not tried again.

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
        start : tuple[ProjectContext, RunResult] | None
            The project and the run of the check of these contents and targets (`check --fix` gives those of its
            report, plan 30), so that the first pass does not analyse the project again; None: analysed here.
        progress : Callable[[CheckProgress], None] | None
            Called after each item of each step of a pass: PROGRESS_COLLECTING over the files with fixable diagnostics,
            PROGRESS_FIXING over the files with fixes of one file, then over the groups of multi-file fixes (unit
            PROGRESS_FIX_GROUP), then PROGRESS_CHECKING over the files checked again; from the second pass on, the step
            names its pass (PROGRESS_PASS). The collection that finds no fix left is reported too. None: no progress.

        Returns
        ----------
        FixOutcome
            New contents, per-file results and the diagnostics that remain.
    """
    with analysis_cache():
        return _fix_project(plan, contents, targets=targets, skipped=skipped, root=root, options=options, analysis=analysis, start=start, progress=progress)


def _fix_project(
        plan: ActivePlan,
        contents: Mapping[str, bytes],
        *,
        targets: Iterable[str] | None = None,
        skipped: Mapping[str, str] | None = None,
        root: str = ".",
        options: FixOptions = FixOptions(),
        analysis: Mapping[str, Any] | None = None,
        start: tuple[ProjectContext, RunResult] | None = None,
        progress: Callable[[CheckProgress], None] | None = None,
) -> FixOutcome:
    """
        `fix_project` without the analysis cache (same parameters).

        Returns
        ----------
        FixOutcome
            See `fix_project`.
    """
    current: dict[str, bytes] = dict(contents)
    paths: list[str] | None = sorted(set(targets)) if targets is not None else None
    states: dict[str, _FileState] = {}
    passes: int = 0
    converged: bool = False
    context: Mapping[str, Any] = analysis or {}
    if start is not None:
        project, result = start
        project._memo.setdefault(KEPT_UNITS_MEMO_KEY, (FIX_UNIT_CACHE_BYTES, OrderedDict()))
    else:
        project = _kept(build_project_context(current, root=root, skipped=skipped, **context))
        result = run_plan(plan, project, paths)
    runs: _Passes = _Passes(root, skipped, context, paths)
    runs.remember(plan, project, result)
    refused: set[Fix] = set()
    # Single-file fixes rejected by an earlier pass for a new finding on their own line (`_suspects`), by
    # `_refusal_key`: the same edit of the same lines is not tried again (plan 37, HARDEN-44); it is already in the
    # rejected fixes of its file. Other refusals may depend on the rest of the file and are tried again.
    refusals_seen: set[tuple[Any, ...]] = set()
    eager: set[tuple[str, str, str, str, str]] = set()
    multi_applied: bool = False
    while passes < options.max_passes or (multi_applied and passes < options.max_multi_file_passes):
        deferred: dict[Fix, _Deferred] = {}
        collecting: str = _step(PROGRESS_COLLECTING, passes + 1)
        on_collect: Callable[[int, int], None] | None = (lambda done, total: progress(CheckProgress(collecting, done, total))) if progress is not None else None
        fixes: list[Fix] = [fix for fix in _collect(plan, project, result.diagnostics, options, deferred, frozenset(eager), on_collect)
                            if not fix.multi_file or fix not in refused]
        if not fixes:
            converged = True
            break
        passes += 1
        by_path: dict[str, list[Fix]] = {}
        for fix in fixes:
            if not fix.multi_file and _refusal_key(project, fix) not in refusals_seen:
                by_path.setdefault(fix.path, []).append(fix)
        touched: set[str] = set()
        multi_applied = False
        on_file: Callable[[int], None] | None = None
        if progress is not None:
            report_step: Callable[[CheckProgress], None] = progress
            fixing: str = _step(PROGRESS_FIXING, passes)
            count: int = len(by_path)
            on_file = lambda done: report_step(CheckProgress(fixing, done, count))  # noqa: E731
            if count:
                report_step(CheckProgress(fixing, 0, count))
        for path, (content, applied, rejected) in _fix_files(plan, project, by_path, options, on_file).items():
            state: _FileState = states.setdefault(path, _FileState(current[path]))
            state.applied.extend(applied)
            state.rejected.extend(rejected)
            refusals_seen.update(_refusal_key(project, item.fix) for item in rejected if LOCAL_REFUSAL_MARKER in item.reason)
            if content != current[path]:
                current[path] = content
                touched.add(path)
        waiting: list[Fix] = [fix for fix in sorted((fix for fix in fixes if fix.multi_file), key=priority) if not touched & set(fix.paths)]
        known: int = len(eager)
        groups: list[tuple[Fix, ...]] = list(_multi_groups(_distinct(resolve_conflicts(waiting).kept)))
        for position, found in enumerate(groups):
            if progress is not None:
                progress(CheckProgress(_step(PROGRESS_FIXING, passes), position, len(groups), PROGRESS_FIX_GROUP))
            group: tuple[Fix, ...] = _prove_group(plan, project, found, deferred, eager)
            new_contents, accepted, refusals = fix_multi_group(plan, project, group, options)
            for refusal in refusals:
                states.setdefault(refusal.fix.path, _FileState(current[refusal.fix.path])).rejected.append(refusal)
                refused.add(refusal.fix)
            for fix in accepted:
                for path in fix.paths:
                    states.setdefault(path, _FileState(current[path]))
                states[fix.path].applied.append(fix)
            if accepted:
                current.update(new_contents)
                touched.update(new_contents)
                multi_applied = True
        if progress is not None and groups:
            progress(CheckProgress(_step(PROGRESS_FIXING, passes), len(groups), len(groups), PROGRESS_FIX_GROUP))
        changed: bool = bool(touched) or len(eager) > known
        checking: str = _step(PROGRESS_CHECKING, passes)
        project, result = runs.analyse(plan, current, (lambda done, total: progress(CheckProgress(checking, done, total))) if progress is not None else None)
        if not changed:
            converged = True
            break
    if not converged and not any(not fix.multi_file or fix not in refused for fix in _collect(plan, project, result.diagnostics, options, {}, frozenset(eager))):
        converged = True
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
