import multiprocessing
import os
import signal
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from sources.analysis.source import SourceFile
from sources.cache.codec import decode_diagnostic, encode_diagnostic
from sources.constants import (
    INTERNAL_ERROR_CODE,
    PARALLEL_MIN_FILES,
    PARALLEL_MIN_SECONDS,
    POOL_BATCHES_PER_WORKER,
    POOL_CHECK_ID,
    POOL_CHECK_RULE,
    POOL_FILE_OVERHEAD_BYTES,
    PROGRESS_COLLECTING_RESULTS,
)
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.budget import RunBudget
from sources.engine.memory import checkpoint
from sources.engine.plan import CheckSelection
from sources.diagnostics.suppression import remember_directives
from sources.engine.runner import FileLoop, analysis_error_of, build_file_loop, check_file
from sources.enums import Layer, PoolStart, SeverityLevel
from sources.errors.internal import CacheCodecError, PoolRebuildError
from sources.languages.frontend import LanguageFrontend
from sources.utils.build_info import compiled_binary
from sources.languages.view import ContextView

# Files merged between two progress updates of PROGRESS_COLLECTING_RESULTS.
MERGE_BATCH: int = 50


# Index of an internal diagnostic about a file (not produced by a check) in the results of a batch.
NO_CHECK: int = -1


@dataclass(frozen=True, slots=True)
class BatchResult:
    """
        What a worker sends back for one batch of files (only plain, picklable values).
        (dataclass)

        Attributes
        ----------
        files : tuple[tuple[str, tuple[tuple[int, Any], ...]], ...]
            Per path of the batch: its diagnostics in production order, each with the index of the check that
            produced it (NO_CHECK for an internal diagnostic about the file), encoded by `_pack`.
        failed : tuple[str, ...]
            Paths whose analysis raised before their checks.
        analysis_errors : tuple[tuple[str, Any], ...]
            Per path: its encoded `jccs/analysis-error` (with file diagnostics only).
        ran : tuple[int, ...]
            Checks run on at least one file of the batch.
        crashes : tuple[tuple[int, str], ...]
            Per check that crashed in the batch: the first path, in path order, it crashed on.
        paths : tuple[str, ...]
            Paths of the batch, done.
        directives : tuple[tuple[str, Any], ...]
            Per path that may hold one: its inline directives, read while its analysis was in memory
            (`FileLoop.directives`, plan 36 POLISH-02).
        left : tuple[str, ...]
            Paths of the batch the worker did not check because the deadline of `check --timeout` passed (plan 37,
            HARDEN-42).
    """

    files: tuple[tuple[str, tuple[tuple[int, Any], ...]], ...]
    failed: tuple[str, ...]
    analysis_errors: tuple[tuple[str, Any], ...]
    ran: tuple[int, ...]
    crashes: tuple[tuple[int, str], ...]
    paths: tuple[str, ...]
    directives: tuple[tuple[str, Any], ...] = ()
    left: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PoolResult:
    """
        The per-file part of `execute_plan` run by the pool, merged as the serial loop gives it.
        (dataclass)

        Attributes
        ----------
        diagnostics : tuple[Diagnostic, ...]
            Per-file diagnostics in path order, a crashed check reduced to one `jccs/internal-error` on its first
            crashing file.
        failed : frozenset[str]
            Paths whose analysis raised before their checks (excluded from the spanning checks).
        analysis_errors : Mapping[str, Diagnostic]
            `jccs/analysis-error` of each file whose frontend raised in a worker.
        ran : frozenset[int]
            Checks run on at least one file.
        crashed : frozenset[int]
            Checks that crashed.
        broken : Diagnostic | None
            The `jccs/internal-error` of the files a dead worker process left unfinished, or None.
    """

    diagnostics: tuple[Diagnostic, ...]
    failed: frozenset[str]
    analysis_errors: Mapping[str, Diagnostic]
    ran: frozenset[int]
    crashed: frozenset[int]
    broken: Diagnostic | None


@dataclass(frozen=True, slots=True)
class RunSpec:
    """
        What a `forkserver` worker needs to rebuild the run state of a check up to its per-file loop (plan 26,
        section 5.3): only plain, picklable values, built by `api.run_spec`, read by `api.rebuild_run`.
        (dataclass)

        Attributes
        ----------
        start : str
            Directory given to `check_project`.
        cwd : str
            Working directory of the checking process (relative paths resolve the same).
        options : Mapping[str, Any]
            The `CheckOptions` fields that define the configuration, the plan and the discovered files.
        env : tuple[tuple[str, str], ...]
            Environment of the `Services` of the check (addon discovery, JCCS_DISABLE_ADDONS).
        services_cwd : str
            Working directory of the `Services` of the check.
        candidates : tuple[Any, ...] | None
            Addon candidates injected in the `Services` of the check, or None to discover them.
        digest : str
            `api.run_digest` of the run: a worker that reads another project refuses to check it.
    """

    start: str
    cwd: str
    options: Mapping[str, Any]
    env: tuple[tuple[str, str], ...]
    services_cwd: str
    candidates: tuple[Any, ...] | None
    digest: str


@dataclass(frozen=True, slots=True)
class LoopSpec:
    """
        What a `forkserver` worker needs to rebuild the run state of one call of `execute_plan` (`FileLoop`).
        (dataclass)

        Attributes
        ----------
        run : RunSpec
            The run.
        paths : tuple[str, ...]
            The files of the call, in path order.
        allowed : tuple[bool, ...]
            Per entry of the `CheckSelection` of the plan: whether the check may run.
        entries : tuple[str, ...]
            Key of each entry (`_entry_keys`): the worker refuses a plan whose checks differ.
        file_diagnostics : bool
            Whether the internal diagnostics about the files themselves are produced.
    """

    run: RunSpec
    paths: tuple[str, ...]
    allowed: tuple[bool, ...]
    entries: tuple[str, ...]
    file_diagnostics: bool


class _Detached(dict[str, Any]):
    """
        A read-only mapping (MappingProxyType, which cannot be pickled) of diagnostic data on its way back from a
        worker, rebuilt by `_attach`.
        (dict)

        Attributes
        ----------
        (none)
    """


# Run state the forked workers inherit (set by `run_pool` before the pool starts, cleared after it): nothing of the
# project or the plan is pickled.
_STATE: FileLoop | None = None

# Why this `forkserver` worker could not rebuild the run state (worker side only), or None.
_REBUILD_ERROR: str | None = None

# How the workers of this process start (`set_pool_start`): `fork` unless `jccs ui` started its forkserver (plan 26,
# section 5.3).
_START: PoolStart = PoolStart.FORK

# First path, in path order, each check crashed on in this worker process (worker side only): a crashed check does not
# run again on a later path, as in the serial loop, but still runs on an earlier path of a later batch.
_WORKER_CRASHES: dict[int, str] = {}


def set_pool_start(start: PoolStart) -> None:
    """
        Set how the process pools of this process start their workers (process-wide: `jccs ui` sets it once, before
        its threads start; every check of the process then uses it).

        Parameters
        ----------
        start : PoolStart
            FORK (default), FORKSERVER (the server is running) or SERIAL (no worker process).

        Returns
        ----------
        None
            Nothing.
    """
    global _START
    _START = start


def pool_start() -> PoolStart:
    """
        How the process pools of this process start their workers (`set_pool_start`).

        Returns
        ----------
        PoolStart
            The start method.
    """
    return _START


def start_forkserver(modules: Iterable[str], compiled: bool | None = None) -> str | None:
    """
        Start the `forkserver` of this process with `modules` imported in it, and make every later pool use it
        (plan 26, section 5.3). Called by `jccs ui` before its threads start: a worker is then a fork of a
        single-threaded process that already imported JCCS, never a fork of a thread of the UI. A module that cannot
        be imported is skipped by the server. On failure the checks of the process run serial.

        Parameters
        ----------
        modules : Iterable[str]
            Modules the server imports once.
        compiled : bool | None
            Whether JCCS runs as a compiled binary (None: `compiled_binary()`): its `sys.executable` cannot start a
            `forkserver` (it takes jccs arguments, not Python options), so the checks of the process run serial.

        Returns
        ----------
        str | None
            None when the server runs (or the platform has no pool), else why it could not start.
    """
    if not sys.platform.startswith("linux"):
        return None
    if compiled_binary() if compiled is None else compiled:
        set_pool_start(PoolStart.SERIAL)
        return "a compiled binary cannot start a forkserver"
    try:
        from multiprocessing import forkserver

        multiprocessing.get_context("forkserver").set_forkserver_preload(list(modules))
        forkserver.ensure_running()
    except Exception as error:
        set_pool_start(PoolStart.SERIAL)
        return f"{type(error).__name__}: {error}"
    set_pool_start(PoolStart.FORKSERVER)
    return None


def _entry_keys(chooser: CheckSelection) -> tuple[str, ...]:
    """
        Keys of the checks of a selection, in entry order: rule, check, severity and whether the rule is active by
        default.

        Parameters
        ----------
        chooser : CheckSelection
            The selection.

        Returns
        ----------
        tuple[str, ...]
            The keys.
    """
    return tuple(f"{bound.rule.id}:{bound.check.id}:{bound.severity}:{active}" for _, bound, active in chooser.entries)


def loop_spec(run: RunSpec, sources: Sequence[SourceFile], chooser: CheckSelection, allowed: Sequence[bool], file_diagnostics: bool) -> LoopSpec:
    """
        Description of one call of `execute_plan` for its `forkserver` workers.

        Parameters
        ----------
        run : RunSpec
            The run.
        sources : Sequence[SourceFile]
            The files of the call, in path order.
        chooser : CheckSelection
            Checks of each file.
        allowed : Sequence[bool]
            Per entry of `chooser`: whether the check may run.
        file_diagnostics : bool
            Whether the internal diagnostics about the files are produced.

        Returns
        ----------
        LoopSpec
            The description.
    """
    return LoopSpec(run, tuple(source.path for source in sources), tuple(allowed), _entry_keys(chooser), file_diagnostics)


def rebuild_loop(spec: LoopSpec, plan: Any, project: Any) -> FileLoop:
    """
        Run state of a call of `execute_plan` rebuilt in a `forkserver` worker from the plan and the project it
        rebuilt (`runner.build_file_loop`, the code of the checking process).

        Parameters
        ----------
        spec : LoopSpec
            The call.
        plan : ActivePlan
            The rebuilt plan.
        project : ProjectContext
            The rebuilt project.

        Returns
        ----------
        FileLoop
            The run state.

        Raises
        ----------
        PoolRebuildError
            The plan has other checks, or a file of the call is missing.
    """
    chooser: CheckSelection = CheckSelection(plan)
    if _entry_keys(chooser) != spec.entries:
        raise PoolRebuildError("the rebuilt plan has other checks")
    missing: list[str] = [path for path in spec.paths if path not in project.files]
    if missing:
        raise PoolRebuildError(f"'{missing[0]}' is missing from the rebuilt project")
    return build_file_loop(plan, project, [project.files[path] for path in spec.paths], chooser, spec.allowed, spec.file_diagnostics)


def usable_cpus() -> int:
    """
        Number of CPUs this process may run on (affinity mask, so CI quotas count).

        Returns
        ----------
        int
            At least 1.
    """
    counter: Callable[[], int | None] | None = getattr(os, "process_cpu_count", None)
    if counter is not None:
        return max(1, counter() or 1)
    if hasattr(os, "sched_getaffinity"):
        return max(1, len(os.sched_getaffinity(0)))
    return max(1, os.cpu_count() or 1)


def resolve_workers(parallel: int | None, estimate_seconds: float, checked_files: int, *, buffer: bool = False) -> int:
    """
        Worker processes of a check (plan 26, section 5.1).

        Parameters
        ----------
        parallel : int | None
            `CheckOptions.parallel`: None for auto, else the requested count (1: serial).
        estimate_seconds : float
            Forecast duration of the run (`forecast.estimate_run`).
        checked_files : int
            Analysed files of a checked language.
        buffer : bool
            Whether the run checks a `--stdin` buffer (always serial).

        Returns
        ----------
        int
            1 for a serial run (also off Linux and when `pool_start` is SERIAL); auto gives the usable CPUs, but 1 for a run forecast below PARALLEL_MIN_SECONDS or
            with fewer than PARALLEL_MIN_FILES files; an explicit count is kept, even above the CPUs.
    """
    if buffer or not sys.platform.startswith("linux") or _START is PoolStart.SERIAL:
        return 1
    if parallel is not None:
        return max(1, parallel)
    if estimate_seconds < PARALLEL_MIN_SECONDS or checked_files < PARALLEL_MIN_FILES:
        return 1
    return usable_cpus()


def make_batches(sources: Sequence[SourceFile], workers: int) -> list[tuple[str, ...]]:
    """
        Cut the files into batches for the pool: largest files first, about POOL_BATCHES_PER_WORKER batches per
        worker of about the same weight (size plus POOL_FILE_OVERHEAD_BYTES per file); a file heavier than a batch is
        a batch of its own. The batches are submitted in this order, so the last ones are the lightest.

        Parameters
        ----------
        sources : Sequence[SourceFile]
            The files.
        workers : int
            Worker processes.

        Returns
        ----------
        list[tuple[str, ...]]
            The batches, each in path order.
    """
    weighted: list[tuple[int, str]] = sorted(((len(source.raw) + POOL_FILE_OVERHEAD_BYTES, source.path) for source in sources),
                                             key=lambda item: (-item[0], item[1]))
    budget: float = sum(weight for weight, _ in weighted) / max(1, workers * POOL_BATCHES_PER_WORKER)
    batches: list[tuple[str, ...]] = []
    current: list[str] = []
    size: int = 0
    for weight, path in weighted:
        current.append(path)
        size += weight
        if size >= budget:
            batches.append(tuple(sorted(current)))
            current, size = [], 0
    if current:
        batches.append(tuple(sorted(current)))
    return batches


def _detach(value: Any) -> Any:
    """
        Picklable copy of a diagnostic data value: read-only mappings become `_Detached`.

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        Any
            The copy.
    """
    kind: type = type(value)
    if kind is MappingProxyType:
        return _Detached({key: _detach(item) for key, item in value.items()})
    if kind is dict:
        return {key: _detach(item) for key, item in value.items()}
    if kind is tuple or kind is list:
        return kind(_detach(item) for item in value)
    return value


def _attach(value: Any) -> Any:
    """
        Value detached by `_detach`, rebuilt.

        Parameters
        ----------
        value : Any
            The detached value.

        Returns
        ----------
        Any
            The value.
    """
    kind: type = type(value)
    if kind is _Detached:
        return MappingProxyType({key: _attach(item) for key, item in value.items()})
    if kind is dict:
        return {key: _attach(item) for key, item in value.items()}
    if kind is tuple or kind is list:
        return kind(_attach(item) for item in value)
    return value


def _pack(diagnostic: Diagnostic) -> Any:
    """
        Encode a diagnostic for the way back from a worker: the cache codec dict, or, for data the codec refuses,
        the diagnostic itself with its data detached.

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.

        Returns
        ----------
        Any
            A dict (codec) or a Diagnostic (detached).
    """
    try:
        return encode_diagnostic(diagnostic)
    except CacheCodecError:
        return replace(diagnostic, data=_detach(diagnostic.data))


def _unpack(packed: Any) -> Diagnostic:
    """
        Diagnostic encoded by `_pack`.

        Parameters
        ----------
        packed : Any
            The encoded diagnostic.

        Returns
        ----------
        Diagnostic
            The diagnostic (fingerprint "").
    """
    if isinstance(packed, Diagnostic):
        return replace(packed, data=_attach(packed.data))
    return decode_diagnostic(packed)


def _initialize_worker() -> None:
    """
        Initializer of a worker process: Ctrl+C is left to the parent, which stops the pool.

        Returns
        ----------
        None
            Nothing.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _WORKER_CRASHES.clear()


def _initialize_rebuilt(spec: LoopSpec) -> None:
    """
        Initializer of a `forkserver` worker: rebuild the run state of the check as the checking process built it
        (`api.rebuild_run`, then `rebuild_loop`), without cache. A failure is kept in `_REBUILD_ERROR` and sent back
        with each batch (`PoolRebuildError`), so the checking process checks those files itself.

        Parameters
        ----------
        spec : LoopSpec
            The call of `execute_plan`.

        Returns
        ----------
        None
            Nothing.
    """
    global _STATE, _REBUILD_ERROR
    _initialize_worker()
    _STATE, _REBUILD_ERROR = None, None
    try:
        from sources.engine.api import rebuild_run

        os.chdir(spec.run.cwd)
        plan, project = rebuild_run(spec.run)
        _STATE = rebuild_loop(spec, plan, project)
    except Exception as error:
        _REBUILD_ERROR = f"{type(error).__name__}: {error}"


def _check_batch(loop: FileLoop, paths: tuple[str, ...], crashes_seen: dict[int, str]) -> BatchResult:
    """
        Run the per-file part of `execute_plan` on a batch of files (same code as the serial loop,
        `runner.check_file`).

        Parameters
        ----------
        loop : FileLoop
            The run state.
        paths : tuple[str, ...]
            The batch, in path order.
        crashes_seen : dict[int, str]
            First path each check crashed on in this process, updated.

        Returns
        ----------
        BatchResult
            Its results.
    """
    project: Any = loop.project
    failures: dict[str, BaseException] = {}
    files: list[tuple[str, tuple[tuple[int, Any], ...]]] = []
    ran: set[int] = set()
    crashes: dict[int, str] = {}
    left: tuple[str, ...] = ()
    for position, path in enumerate(paths):
        if loop.deadline is not None and time.monotonic() >= loop.deadline:
            left = paths[position:]
            break
        source: SourceFile = project.files[path]
        items, ran_here, crashed_here = check_file(loop, source, failures, lambda index, path=path: index in crashes_seen and crashes_seen[index] < path, None)
        files.append((path, tuple((NO_CHECK if index is None else index, _pack(item)) for index, item in items)))
        ran.update(ran_here)
        for index in crashed_here:
            crashes.setdefault(index, path)
            if index not in crashes_seen or path < crashes_seen[index]:
                crashes_seen[index] = path
    errors: list[tuple[str, Any]] = []
    if loop.file_diagnostics:
        for path in paths:
            error: Diagnostic | None = analysis_error_of(project, project.files[path], failures)
            if error is not None:
                errors.append((path, _pack(error)))
    found: tuple[tuple[str, Any], ...] = ()
    if loop.directives:
        found = tuple((path, directives) for path in paths if (directives := remember_directives(project, path)) is not None)
    return BatchResult(tuple(files), tuple(failures), tuple(errors), tuple(sorted(ran)), tuple(crashes.items()), paths, found, left)


def _run_batch(paths: tuple[str, ...]) -> BatchResult:
    """
        Run a batch of files in a worker, on the run state it inherited (`fork`) or rebuilt (`forkserver`).

        Parameters
        ----------
        paths : tuple[str, ...]
            The batch, in path order.

        Returns
        ----------
        BatchResult
            Its results.

        Raises
        ----------
        PoolRebuildError
            The `forkserver` worker could not rebuild the run state.
    """
    loop: FileLoop | None = _STATE
    if loop is None:
        raise PoolRebuildError(_REBUILD_ERROR or "the pool worker has no run state")
    return _check_batch(loop, paths, _WORKER_CRASHES)


def _warm_hints(loop: FileLoop, sources: Iterable[SourceFile]) -> set[str]:
    """
        Build, before the fork, the language hints the workers would each build (`ProjectContext.language_hints`):
        only for the languages whose files the serial loop would analyse, so a hints `ConfigError` stops the run as
        it would serially.

        Parameters
        ----------
        loop : FileLoop
            The run state.
        sources : Iterable[SourceFile]
            The files of the run.

        Returns
        ----------
        set[str]
            The languages whose files the loop analyses.
    """
    project: Any = loop.project
    done: set[str] = set()
    if project.languages is None:
        return done
    for source in sources:
        if not source.language or source.language in done or source.binary or source.skipped is not None or source.path in project.units:
            continue
        layer: Layer = loop.plan.language_layer(source.language)
        if source.path in loop.analysed or (loop.file_diagnostics and layer >= Layer.SYNTAX):
            done.add(source.language)
            if project.frontend(source.language) is not None:
                project.language_hints(source.language)
    return done


def _facts_batch(language: str, paths: tuple[str, ...]) -> list[tuple[str, Any]]:
    """
        Facts of a batch of files of a language, in a worker forked for the index pre-pass (`_warm_indexes`): each
        file is analysed on the run state the worker inherited, and its unit is dropped once its facts are taken.

        Parameters
        ----------
        language : str
            The language.
        paths : tuple[str, ...]
            The batch, in path order.

        Returns
        ----------
        list[tuple[str, Any]]
            (path, facts) of the files whose unit exists.

        Raises
        ----------
        PoolRebuildError
            The worker has no run state.
    """
    loop: FileLoop | None = _STATE
    if loop is None:
        raise PoolRebuildError("the pool worker has no run state")
    project: Any = loop.project
    frontend: Any = ContextView(project).frontend(language)
    found: list[tuple[str, Any]] = []
    for path in paths:
        unit: Any = project.language_unit(path)
        if unit is not None:
            found.append((path, frontend.facts(unit)))
        project.release(path)
    return found


def _parallel_facts(loop: FileLoop, language: str, workers: int) -> dict[str, Any] | None:
    """
        Facts of every file of a language, computed by forked workers (each analyses a share of the files).

        Parameters
        ----------
        loop : FileLoop
            The run state (the workers inherit it).
        language : str
            The language.
        workers : int
            Worker processes.

        Returns
        ----------
        dict[str, Any] | None
            Facts by path of the files whose unit exists, or None when a worker failed (the caller links serially).

        Raises
        ----------
        KeyboardInterrupt
            Ctrl+C: the pool is stopped (queued batches cancelled) first.
    """
    global _STATE
    files: list[SourceFile] = [source for source in loop.project.files.values() if source.language == language]
    batches: list[tuple[str, ...]] = make_batches(files, workers)
    if not batches:
        return {}
    facts: dict[str, Any] = {}
    _STATE = loop
    try:
        executor: ProcessPoolExecutor = ProcessPoolExecutor(max_workers=min(workers, len(batches)), mp_context=multiprocessing.get_context("fork"),
                                                            initializer=_initialize_worker)
        try:
            futures: list[Future[list[tuple[str, Any]]]] = [executor.submit(_facts_batch, language, batch) for batch in batches]
            for future in as_completed(futures):
                facts.update(future.result())
        except Exception:  # noqa: BLE001 - any worker failure: the caller links the index serially
            executor.shutdown(wait=False, cancel_futures=True)
            return None
        except BaseException:
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        executor.shutdown(wait=True)
    finally:
        _STATE = None
    return facts


def _warm_indexes(loop: FileLoop, languages: Iterable[str], workers: int) -> None:
    """
        Build, before the checks fork, the cross-file index of each analysed language that has a PROJECT check and
        whose frontend links one (`link` overridden; `ContextView.index`, kept in the memo of the project context), so
        that the forked workers inherit it instead of each analysing every file of the language to link its own copy
        (plan 26, step 6). The facts of the files are computed by a first pool of forked workers (`_parallel_facts`);
        the parent only links them. When that pool fails, the parent builds the index itself; a frontend that raises
        then is left to raise again in the check that asks for the index, as in a serial run.

        Parameters
        ----------
        loop : FileLoop
            The run state.
        languages : Iterable[str]
            Languages whose files the loop analyses (`_warm_hints`).
        workers : int
            Worker processes.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        KeyboardInterrupt
            Ctrl+C during the pre-pass.
    """
    view: ContextView = ContextView(loop.project)
    for language in sorted(languages):
        frontend: Any = view.frontend(language)
        if frontend is None or type(frontend).link is LanguageFrontend.link or loop.plan.language_layer(language) < Layer.PROJECT:
            continue
        if loop.project.hints_failure(language) is not None:
            continue
        facts: dict[str, Any] | None = _parallel_facts(loop, language, workers)
        try:
            view.link_index(language, facts)
        except Exception:  # noqa: BLE001 - the check that needs the index reports the failure, as serially
            continue


def _pool_error(paths: Sequence[str], error: BaseException) -> Diagnostic:
    """
        `jccs/internal-error` of the files a dead worker process left unfinished.

        Parameters
        ----------
        paths : Sequence[str]
            The unfinished files, in path order.
        error : BaseException
            The pool error (`BrokenProcessPool`).

        Returns
        ----------
        Diagnostic
            The diagnostic, on the first unfinished file.
    """
    frame: str = traceback.format_exception_only(type(error), error)[-1].strip()
    return Diagnostic(
        rule_id=INTERNAL_ERROR_CODE,
        check_id=None,
        code=INTERNAL_ERROR_CODE,
        severity=SeverityLevel.FATAL,
        message=f"check '{POOL_CHECK_RULE}:{POOL_CHECK_ID}' crashed: {frame}",
        location=Location(paths[0] if paths else ".", 1, 1),
        data=MappingProxyType({"rule": POOL_CHECK_RULE, "check": POOL_CHECK_ID, "files": tuple(paths)}),
    )


def _merge(loop: FileLoop, sources: Sequence[SourceFile], results: Iterable[BatchResult],
           step: Callable[..., None] | None = None) -> tuple[list[Diagnostic], dict[int, str]]:
    """
        Per-file diagnostics of the batches in path order, as the serial loop gives them: a crashed check keeps its
        diagnostics up to its first crashing file in path order, where its `jccs/internal-error` names that file and
        every later file of the check.

        Parameters
        ----------
        loop : FileLoop
            The run state.
        sources : Sequence[SourceFile]
            The files of the run, in path order.
        results : Iterable[BatchResult]
            The finished batches, in any order.
        step : Callable[..., None] | None
            Called with `PROGRESS_COLLECTING_RESULTS` every `MERGE_BATCH` files and after the last one, or None.

        Returns
        ----------
        tuple[list[Diagnostic], dict[int, str]]
            The diagnostics, and the first crashing path of each crashed check.
    """
    per_path: dict[str, tuple[tuple[int, Any], ...]] = {}
    first: dict[int, str] = {}
    for result in results:
        per_path.update(result.files)
        for index, path in result.crashes:
            if index not in first or path < first[index]:
                first[index] = path
    diagnostics: list[Diagnostic] = []
    if step is not None and sources:
        step(PROGRESS_COLLECTING_RESULTS, 0, len(sources))
    for done, source in enumerate(sources, 1):
        if step is not None and (done % MERGE_BATCH == 0 or done == len(sources)):
            step(PROGRESS_COLLECTING_RESULTS, done, len(sources))
        for index, packed in per_path.get(source.path, ()):
            if index != NO_CHECK and index in first:
                if source.path > first[index]:
                    continue
                if source.path == first[index]:
                    diagnostic: Diagnostic = _unpack(packed)
                    files: tuple[str, ...] = (source.path, *(other.path for other in loop.selected[index][2] if other.path > source.path))
                    diagnostics.append(replace(diagnostic, data=MappingProxyType({**diagnostic.data, "files": files})))
                    continue
            diagnostics.append(_unpack(packed))
    return diagnostics, first


def run_pool(loop: FileLoop, sources: Sequence[SourceFile], workers: int, on_file: Callable[[Sequence[str]], None] | None,
             rebuild: LoopSpec | None = None, budget: RunBudget | None = None, step: Callable[..., None] | None = None) -> PoolResult:
    """
        Run the per-file part of `execute_plan` in a pool of worker processes (plan 26, sections 5.2 and 5.3). Without
        `rebuild`, the workers are forked and inherit the run state (`_STATE`); with it, they are forked from the
        forkserver of `jccs ui` and rebuild the run state (`_initialize_rebuilt`). Each batch comes back as plain data
        and is merged in path order, so the result is the one of the serial loop whatever the completion order. The
        batches a `forkserver` worker could not check (rebuild refused, or no worker could start) are checked here,
        after the pool, by the same code.

        Parameters
        ----------
        loop : FileLoop
            The run state.
        sources : Sequence[SourceFile]
            The files of the run, in path order.
        workers : int
            Worker processes.
        on_file : Callable[[Sequence[str]], None] | None
            Called with the paths of each batch done, in completion order (and with the files a dead worker left).
        rebuild : LoopSpec | None
            The call the `forkserver` workers rebuild, or None to fork.
        budget : RunBudget | None
            Time budget of `check --timeout`: once spent, the batches no worker started are cancelled and their files
            recorded as not analysed; the batches already running finish and are kept.
        step : Callable[..., None] | None
            Called with `PROGRESS_COLLECTING_RESULTS` while the results of the workers are merged (`_merge`), or None.

        Returns
        ----------
        PoolResult
            The merged results.

        Raises
        ----------
        KeyboardInterrupt
            Ctrl+C: the pool is stopped (queued batches cancelled) first.
    """
    global _STATE
    languages: set[str] = _warm_hints(loop, sources)
    if rebuild is None:
        _warm_indexes(loop, languages, workers)
    batches: list[tuple[str, ...]] = make_batches(sources, workers)
    results: list[BatchResult] = []
    unfinished: list[str] = []
    local: list[tuple[str, ...]] = []
    broken: BaseException | None = None
    executor: ProcessPoolExecutor
    futures: dict[Future[BatchResult], tuple[str, ...]] = {}
    loop.deadline = budget.deadline if budget is not None else None
    if rebuild is None:
        _STATE = loop
    try:
        if rebuild is None:
            executor = ProcessPoolExecutor(max_workers=min(workers, len(batches)), mp_context=multiprocessing.get_context("fork"), initializer=_initialize_worker)
        else:
            executor = ProcessPoolExecutor(max_workers=min(workers, len(batches)), mp_context=multiprocessing.get_context("forkserver"),
                                           initializer=_initialize_rebuilt, initargs=(rebuild,))
        try:
            try:
                for batch in batches:
                    futures[executor.submit(_run_batch, batch)] = batch
            except Exception:
                if rebuild is None:
                    raise
                executor.shutdown(wait=False, cancel_futures=True)
                futures = {}
                local = list(batches)
            handled: set[Future[BatchResult]] = set()

            def take(future: Future[BatchResult]) -> None:
                nonlocal broken
                try:
                    result: BatchResult = future.result()
                except PoolRebuildError:
                    local.append(futures[future])
                    return
                except BrokenProcessPool as error:
                    broken = broken or error
                    unfinished.extend(futures[future])
                    if on_file is not None:
                        on_file(futures[future])
                    return
                results.append(result)
                if result.left and budget is not None:
                    budget.leave(result.left)
                if on_file is not None:
                    on_file(result.paths)

            for future in as_completed(futures):
                handled.add(future)
                take(future)
                checkpoint()
                if budget is not None and len(handled) < len(futures) and budget.expired():
                    break
            rest: list[Future[BatchResult]] = [future for future in futures if future not in handled]
            for future in [future for future in rest if future.cancel()]:
                if budget is not None:
                    budget.leave(futures[future])
            for future in rest:
                if not future.cancelled():
                    take(future)
        except BaseException:
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        executor.shutdown(wait=True)
    finally:
        _STATE = None
    crashes_seen: dict[int, str] = {}
    for batch in sorted(local):
        checkpoint()
        if budget is not None and budget.expired():
            budget.leave(batch)
            continue
        checked: BatchResult = _check_batch(loop, batch, crashes_seen)
        results.append(checked)
        if on_file is not None:
            on_file(checked.paths)
    diagnostics, first = _merge(loop, sources, results, step)
    errors: dict[str, Diagnostic] = {path: _unpack(packed) for result in results for path, packed in result.analysis_errors}
    for result in results:
        for path, directives in result.directives:
            remember_directives(loop.project, path, directives)
    return PoolResult(
        tuple(diagnostics),
        frozenset(path for result in results for path in result.failed),
        MappingProxyType(errors),
        frozenset(index for result in results for index in result.ran),
        frozenset(first),
        _pool_error(sorted(unfinished), broken) if broken is not None else None,
    )
