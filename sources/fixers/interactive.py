from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile
from sources.analysis.unit import analysis_cache
from sources.constants import ANSWER_ALL, ANSWER_FILE, ANSWER_NO, ANSWER_QUIT, ANSWER_YES
from sources.engine.plan import ActivePlan
from sources.engine.runner import RunResult, run_plan
from sources.fixers.engine import FileFixResult, FixOptions, FixOutcome, RejectedFix, collect_fixes, fix_file, fix_multi
from sources.fixers.model import Fix


# Identity of a fix across passes: path, rule, check, message and the text of its line without blanks (positions move
# when earlier fixes change the file; the text of a line only loses or gains whitespace with safe fixes).
FixKey = tuple[str, str, str, str, str]


def fix_key(fix: Fix, source: SourceFile) -> FixKey:
    """
        Identity of a fix, so that a fix answered `n` is never asked again in a later pass (plan 07, section 12.2).

        Parameters
        ----------
        fix : Fix
            The fix.
        source : SourceFile
            Its file, as the fix was proposed for it.

        Returns
        ----------
        FixKey
            The key.
    """
    line: int = fix.diagnostic.location.line
    text: str = source.lines[line - 1].text if 1 <= line <= len(source.lines) else ""
    return fix.path, fix.rule_id, fix.check_id or "", fix.diagnostic.message, "".join(text.split())


@dataclass(slots=True)
class InteractiveOutcome:
    """
        Result of an interactive fix session.
        (dataclass)

        Attributes
        ----------
        outcome : FixOutcome
            New contents and per-file results; only the files finished before an interruption are changed.
        interrupted : bool
            Whether Ctrl-C stopped the session (the file being asked was left unchanged).
        declined : int
            Fixes answered `n` (or skipped by `q`).
    """

    outcome: FixOutcome
    interrupted: bool = False
    declined: int = 0


@dataclass(slots=True)
class _State:
    """
        Per-file state of the session.
        (dataclass)

        Attributes
        ----------
        original : bytes
            Content before any fix.
        applied : list[Fix]
            Fixes applied.
        rejected : list[RejectedFix]
            Fixes the verification refused.
    """

    original: bytes
    applied: list[Fix] = field(default_factory=list)
    rejected: list[RejectedFix] = field(default_factory=list)


def other_sources(fix: Fix, project: ProjectContext) -> dict[str, SourceFile]:
    """
        The other files of a multi-file fix as they are in a project (plan 28, C6), passed to the question so that it
        shows every file of the fix.

        Parameters
        ----------
        fix : Fix
            The fix.
        project : ProjectContext
            The project the fix was proposed for.

        Returns
        ----------
        dict[str, SourceFile]
            File by path, without the file of the diagnostic (empty for a fix of one file).
    """
    return {path: project.files[path] for path in fix.paths[1:]}


def fix_project_interactive(
        plan: ActivePlan,
        contents: Mapping[str, bytes],
        ask: Callable[..., str],
        *,
        targets: Iterable[str] | None = None,
        skipped: Mapping[str, str] | None = None,
        root: str = ".",
        options: FixOptions = FixOptions(),
        analysis: Mapping[str, Any] | None = None,
) -> InteractiveOutcome:
    """
        `check --fix --interactive` (plan 07, section 12): files in path order; in each file, the fixes that pass the
        verification alone are asked in offset order, the accepted ones are applied together with verification, and
        the file is analysed again (later passes ask the new fixes, never one answered `n`). `a` accepts the rest of
        the file, `A` everything, `q` stops asking (the work so far is kept). Ctrl-C leaves the current file unchanged
        and keeps the files finished before. A multi-file fix (plan 28, C6) of the file is asked first, as one unit
        (the question gets the other files as a third argument), and applied alone at once when accepted
        (`fix_multi`), every file it edits included; the file is then analysed again before the next question. Ctrl-C
        also undoes the other files a multi-file fix of the current file changed.

        Parameters
        ----------
        plan : ActivePlan
            Active rules.
        contents : Mapping[str, bytes]
            Content of every file of the project.
        ask : Callable[..., str]
            Asks about one fix against the current text of its file (`ask(fix, source)`; a multi-file fix adds the
            other files, `ask(fix, source, others)`, `other_sources`); returns ANSWER_YES, ANSWER_NO, ANSWER_FILE,
            ANSWER_ALL or ANSWER_QUIT; may raise KeyboardInterrupt.
        targets : Iterable[str] | None
            Files to analyse and fix (None: every file).
        skipped : Mapping[str, str] | None
            Files listed without content.
        root : str
            Display name of the project root.
        options : FixOptions
            What to apply.
        analysis : Mapping[str, Any] | None
            Keyword arguments of `build_project_context` reproducing the analysis of the check run
            (`sources.fixers.engine.analysis_of`); None: vanilla.

        Returns
        ----------
        InteractiveOutcome
            The result.
    """
    with analysis_cache():
        return _fix_project_interactive(plan, contents, ask, targets=targets, skipped=skipped, root=root, options=options, analysis=analysis)


def _fix_project_interactive(
        plan: ActivePlan,
        contents: Mapping[str, bytes],
        ask: Callable[..., str],
        *,
        targets: Iterable[str] | None = None,
        skipped: Mapping[str, str] | None = None,
        root: str = ".",
        options: FixOptions = FixOptions(),
        analysis: Mapping[str, Any] | None = None,
) -> InteractiveOutcome:
    """
        `fix_project_interactive` without the analysis cache (same parameters).

        Returns
        ----------
        InteractiveOutcome
            See `fix_project_interactive`.
    """
    current: dict[str, bytes] = dict(contents)
    paths: list[str] | None = sorted(set(targets)) if targets is not None else None
    states: dict[str, _State] = {}
    declined: set[FixKey] = set()
    accept_all: bool = False
    stopped: bool = False
    interrupted: bool = False
    passes: int = 0
    project: ProjectContext = build_project_context(current, root=root, skipped=skipped, **(analysis or {}))
    result: RunResult = run_plan(plan, project, paths)
    files: list[str] = sorted({fix.path for fix in collect_fixes(plan, project, result.diagnostics, options)})
    for path in files:
        if stopped:
            break
        state: _State = states.setdefault(path, _State(current[path]))
        before: dict[str, bytes] = dict(current)
        accept_file: bool = False
        try:
            for _ in range(options.max_passes):
                project = build_project_context(current, root=root, skipped=skipped, **(analysis or {}))
                result = run_plan(plan, project, [path])
                candidates: list[Fix] = sorted(
                    (fix for fix in collect_fixes(plan, project, result.diagnostics, options) if fix.path == path and fix_key(fix, project.files[path]) not in declined),
                    key=lambda fix: (not fix.multi_file, min(edit.start for edit in fix.edits)),
                )
                chosen: list[Fix] = []
                restart: bool = False
                for fix in candidates:
                    if fix.multi_file:
                        new_contents, refusal = fix_multi(plan, project, fix, options)
                        if refusal is not None:
                            state.rejected.append(refusal)
                            declined.add(fix_key(fix, project.files[path]))
                            continue
                    else:
                        _, applied, rejected = fix_file(plan, project, path, [fix], options)
                        if rejected or not applied:
                            state.rejected.extend(rejected)
                            declined.add(fix_key(fix, project.files[path]))
                            continue
                    if not (accept_all or accept_file):
                        answer: str = ask(fix, project.files[path], other_sources(fix, project)) if fix.multi_file else ask(fix, project.files[path])
                        if answer == ANSWER_QUIT:
                            stopped = True
                            break
                        if answer == ANSWER_NO:
                            declined.add(fix_key(fix, project.files[path]))
                            continue
                        accept_file = accept_file or answer == ANSWER_FILE
                        accept_all = accept_all or answer == ANSWER_ALL
                    if fix.multi_file:
                        for other in fix.paths:
                            states.setdefault(other, _State(current[other]))
                        state.applied.append(fix)
                        current.update(new_contents)
                        passes += 1
                        restart = True
                        break
                    chosen.append(fix)
                if restart and not stopped:
                    continue
                if not chosen:
                    break
                passes += 1
                content, applied, rejected = fix_file(plan, project, path, chosen, options)
                state.applied.extend(applied)
                state.rejected.extend(rejected)
                for fix in chosen:
                    if fix not in applied:
                        declined.add(fix_key(fix, project.files[path]))
                if content == current[path] or stopped:
                    current[path] = content
                    break
                current[path] = content
        except KeyboardInterrupt:
            current.update(before)
            state.applied.clear()
            interrupted = True
            break
    project = build_project_context(current, root=root, skipped=skipped, **(analysis or {}))
    result = run_plan(plan, project, paths)
    results: tuple[FileFixResult, ...] = tuple(
        FileFixResult(path, state.original, current[path], tuple(state.applied), tuple(state.rejected))
        for path, state in sorted(states.items())
    )
    outcome: FixOutcome = FixOutcome(MappingProxyType(current), results, passes, not interrupted and not stopped, project, result)
    return InteractiveOutcome(outcome, interrupted, len(declined))
