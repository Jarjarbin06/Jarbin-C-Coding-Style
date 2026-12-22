import io
import os
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from jccs_api._rulesets import addon_set
from jccs_api.testing import _run_config, _write_project
from sources.analysis.project import build_project_context
from sources.analysis.source import SourceFile
from sources.configs.project import ProjectConfig
from sources.constants import ANALYSIS_ERROR_CODE, FORKSERVER_PRELOAD, INTERNAL_ERROR_CODE, POOL_BATCHES_PER_WORKER
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckOptions, CheckReport, PreparedRun, check_project, prepare_run, rebuild_run, run_spec
from sources.engine.forecast import RunForecast
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, CheckSelection, build_plan
from sources.utils.build_info import compiled_binary
from sources.engine.pool import LoopSpec, RunSpec, loop_spec, make_batches, pool_start, rebuild_loop, resolve_workers, set_pool_start, start_forkserver, usable_cpus
from sources.engine.runner import RunResult, run_plan
from sources.enums import Detection, ExitCode, FileKind, Layer, PoolStart, SeverityLevel
from sources.errors.internal import PoolRebuildError
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.outputs.json.renderer import json_data
from sources.services import Services
from tests.JT.helpers import module_command, require, suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


# Process that imported this test group: a worker of the pool is any other process.
PARENT_PID: int = os.getpid()

# Rule whose first check finds "TODO" in C files only.
RULE_TEXT: str = "[rule]\nschema = 2\nid = demo/todo\nseverity = minor\napplies_to = c\n[check:todo]\nkind = text_regex\npattern = TODO\n"

# Files of the generated C project.
C_FILES: int = 60


class SometimesCrashingPrimitive(Primitive):
    """
        Primitive that raises on the files containing "BOOM" and reports line 1 of the others.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "sometimes_crash".
    """

    kind = "sometimes_crash"
    layer = Layer.TEXT

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report line 1 of each file, or raise on a file containing "BOOM".

            Parameters
            ----------
            run : CheckRun
                Files to analyse.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for source in run.files:
            if "BOOM" in source.text:
                raise RuntimeError(f"boom in {source.path}")
            yield Finding(source.path, 1, 1, data={"size": len(source.raw)})


class WorkerKillingPrimitive(Primitive):
    """
        Primitive that kills the process it runs in when it is a pool worker (a worker process crash).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "kill_worker".
    """

    kind = "kill_worker"
    layer = Layer.TEXT

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Exit at once in a worker; report nothing in the parent.

            Parameters
            ----------
            run : CheckRun
                Ignored.

            Returns
            ----------
            Iterator[Finding]
                Nothing.
        """
        if os.getpid() != PARENT_PID:
            os._exit(3)
        return iter(())


def _c_files(count: int) -> dict[str, str]:
    """
        Varied C files with findings of several rules (layout, naming, functions, syntax errors).

        Parameters
        ----------
        count : int
            Number of C files.

        Returns
        ----------
        dict[str, str]
            Content by path (plus one header and one Makefile).
    """
    files: dict[str, str] = {}
    for index in range(count):
        body: list[str] = [f"int Func_{index}(int a,int b, int c, int d, int e)", "{"]
        body.extend(f"    a = a + {line} ;  " for line in range(index % 30))
        body.append("    return a+b;")
        body.append("}")
        if index % 7 == 0:
            body.append("int broken( {")
        if index % 5 == 0:
            body.append("// TODO " + "x" * (70 + index))
        files[f"src/dir_{index % 4}/file_{index:02d}.c"] = "\n".join(body) + "\n"
    files["include/my.h"] = "int Func_0(int a, int b, int c, int d, int e);\n"
    files["Makefile"] = "all:\n\tcc *.c\n"
    return files


def _check(files: Mapping[str, str], parallel: int | None, addons: Sequence[Any] = (), only: Sequence[str] = (), discover: bool = False,
           on_forecast: Callable[[RunForecast], None] | None = None) -> CheckReport:
    """
        Run `check_project` on a scratch project (no cache), like `jccs_api.testing.run_check`, with a worker count.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        parallel : int | None
            `CheckOptions.parallel`.
        addons : Sequence[Any]
            Addon manifests to enable.
        only : Sequence[str]
            Selectors replacing the active rules.
        discover : bool
            Whether the addons are discovered from the installed entry points instead of injected (test-kit
            candidates cannot be sent to a `forkserver` worker).
        on_forecast : Callable[[RunForecast], None] | None
            `CheckOptions.on_forecast`.

        Returns
        ----------
        CheckReport
            The report.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-pool-") as directory:
        root: Path = Path(directory).resolve()
        _write_project(root, files, _run_config("", tuple(addons), None))
        candidates: tuple[Any, ...] | None = None if discover else tuple(addon.candidate for addon in addon_set(tuple(addons)))
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=candidates)
        return check_project(root, CheckOptions(only=tuple(only), use_cache=False, create_project_directory=False, services=services, parallel=parallel,
                                                on_forecast=on_forecast))


@contextmanager
def _forkserver() -> Iterator[None]:
    """
        Run the block with the pools of this process started from a forkserver, as in `jccs ui`; the command-line
        `fork` comes back after it.

        Returns
        ----------
        Iterator[None]
            Once.
    """
    problem: str | None = start_forkserver(FORKSERVER_PRELOAD)
    try:
        Assertion(problem is None, f"the forkserver did not start: {problem}")
        Assertion.eq(pool_start(), PoolStart.FORKSERVER, "start method")
        yield
    finally:
        set_pool_start(PoolStart.FORK)


def JT_pool_compiled_binary_serial() -> None:
    """
        In a binary compiled by Nuitka, `start_forkserver` starts nothing and the checks of the process run serial: the
        binary takes jccs arguments, not the Python options a forkserver passes. A test run is not compiled.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        Assertion.eq(start_forkserver(FORKSERVER_PRELOAD, compiled=True), "a compiled binary cannot start a forkserver", "reason")
        Assertion.eq(pool_start(), PoolStart.SERIAL, "serial")
    finally:
        set_pool_start(PoolStart.FORK)
    Assertion(not compiled_binary(), "the test run is not compiled")


def _same(serial: RunResult, parallel: RunResult, label: str) -> None:
    """
        Assert that two runs gave the same report: diagnostics (every field), order, fingerprints and counters.

        Parameters
        ----------
        serial : RunResult
            The serial run.
        parallel : RunResult
            The pool run.
        label : str
            Assertion label.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(list(parallel.diagnostics), list(serial.diagnostics), f"{label}: diagnostics")
    Assertion.eq([item.fingerprint for item in parallel.diagnostics], [item.fingerprint for item in serial.diagnostics], f"{label}: fingerprints")
    Assertion.eq([dict(item.data) for item in parallel.diagnostics], [dict(item.data) for item in serial.diagnostics], f"{label}: data")
    Assertion.eq((parallel.files_analyzed, parallel.checks_run, parallel.internal_errors),
                 (serial.files_analyzed, serial.checks_run, serial.internal_errors), f"{label}: counters")


def _crash_plan() -> ActivePlan:
    """
        Plan of a check that crashes on some files and of the TODO rule.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    good: BoundRule = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",)).rules[0]
    crashing = BoundCheck(rule, rule.checks[0], SometimesCrashingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    return ActivePlan((BoundRule(rule, MappingProxyType({}), (crashing,)), good), layer=Layer.TEXT)


def JT_pool_resolve_workers() -> None:
    """
        `resolve_workers`: auto gives the usable CPUs, but serial below 2 s of forecast or 50 checked files; an
        explicit count is kept, even above the CPUs; a `--stdin` buffer is always serial.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(resolve_workers(None, 30.0, 500), usable_cpus(), "auto")
    Assertion.eq(resolve_workers(None, 1.9, 500), 1, "short forecast")
    Assertion.eq(resolve_workers(None, 30.0, 49), 1, "few files")
    Assertion.eq(resolve_workers(None, 2.0, 50), usable_cpus(), "thresholds included")
    Assertion.eq(resolve_workers(1, 30.0, 500), 1, "explicit serial")
    Assertion.eq(resolve_workers(3, 0.1, 2), 3, "explicit count on a small run")
    Assertion.eq(resolve_workers(usable_cpus() + 5, 30.0, 500), usable_cpus() + 5, "above the CPUs")
    Assertion.eq(resolve_workers(4, 30.0, 500, buffer=True), 1, "stdin buffer")


def JT_pool_batches() -> None:
    """
        `make_batches` covers every file once, largest first, in about POOL_BATCHES_PER_WORKER batches per worker,
        each in path order.

        Returns
        ----------
        None
            Nothing.

    """
    sources: list[SourceFile] = list(build_project_context({f"f{index:02d}.c": b"x" * (index * 500) for index in range(40)}).files.values())
    batches: list[tuple[str, ...]] = make_batches(sources, 3)
    flat: list[str] = [path for batch in batches for path in batch]
    Assertion.eq(sorted(flat), sorted(source.path for source in sources), "every file once")
    Assertion("f39.c" in batches[0], "largest file not in the first batch")
    Assertion(len(batches) <= 3 * POOL_BATCHES_PER_WORKER + 1, f"too many batches: {len(batches)}")
    Assertion(all(list(batch) == sorted(batch) for batch in batches), "batch not in path order")
    Assertion.eq(make_batches(sources[:1], 8), [(sources[0].path,)], "one file")


def JT_pool_same_report_c() -> None:
    """
        A generated project of 60 C files gives the same report (diagnostics, order, fingerprints, counters, exit
        code) serial and with 2 or 4 workers; `CheckReport.workers` gives the count used.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _c_files(C_FILES)
    serial: CheckReport = _check(files, 1)
    Assertion(len(serial.result.diagnostics) > C_FILES, "the project gives too few diagnostics")
    Assertion.eq(serial.workers, 1, "serial workers")
    for count in (2, 4):
        pooled: CheckReport = _check(files, count)
        Assertion.eq(pooled.workers, count, "workers used")
        _same(serial.result, pooled.result, f"{count} workers")
        Assertion.eq(pooled.exit_code, serial.exit_code, "exit code")
    Assertion.eq(_check(files, None).workers, 1, "auto on a small run")


def JT_pool_same_report_python() -> None:
    """
        A small Python project (python addon) gives the same report serial and with 3 workers.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_python.addon import ADDON as PYTHON
    files: dict[str, str] = {
        f"pkg/module_{index}.py": f"import os\n\n\ndef BadName_{index}(a,b):\n    x=1\n    if a:\n        return b  \n    return None\n"
        for index in range(12)
    }
    files["pkg/broken.py"] = "def f(:\n    pass\n"
    serial: CheckReport = _check(files, 1, addons=(PYTHON,))
    pooled: CheckReport = _check(files, 3, addons=(PYTHON,))
    Assertion(len(serial.result.diagnostics) > 12, "the project gives too few diagnostics")
    _same(serial.result, pooled.result, "python")


def JT_pool_same_report_cpp() -> None:
    """
        A small C++ project (cpp addon, PROJECT checks on classes split over headers and sources) gives the same
        report serial and with 3 workers, and the pool links the C++ index once in the checking process, from facts
        its pre-pass workers computed, before the checks fork.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_cpp.addon import ADDON as CPP
    from sources.languages.view import ContextView
    files: dict[str, str] = {}
    for index in range(10):
        files[f"include/shape_{index}.hpp"] = (f"#pragma once\nclass Base{index} {{ public: virtual void Draw(); ~Base{index}(); }};\n"
                                               f"class Shape{index} : public Base{index} {{ public: Shape{index}(); void Draw(); int size_; int area_; }};\n")
        files[f"src/shape_{index}.cpp"] = (f"#include \"shape_{index}.hpp\"\nShape{index}::Shape{index}() : area_(0), size_(1) {{}}\n"
                                           f"void Shape{index}::Draw() {{ int x=NULL; switch (x) {{ case 1: break; }} }}\n")
    files["src/broken.cpp"] = "class {\n"
    linked: list[bool] = []
    original: Any = ContextView.link_index

    def link_index(self: ContextView, language: str, known: Mapping[str, Any] | None) -> Any:
        """
            Record the links of the checking process, then link.

            Parameters
            ----------
            self : ContextView
                The view.
            language : str
                The language.
            known : Mapping[str, Any] | None
                Facts by path, or None.

            Returns
            ----------
            Any
                The index.
        """
        if os.getpid() == PARENT_PID:
            linked.append(known is not None and len(known) == len(files))
        return original(self, language, known)

    serial: CheckReport = _check(files, 1, addons=(CPP,))
    Assertion(len(serial.result.diagnostics) > 20, "the project gives too few diagnostics")
    linked.clear()
    ContextView.link_index = link_index
    try:
        pooled: CheckReport = _check(files, 3, addons=(CPP,))
    finally:
        ContextView.link_index = original
    _same(serial.result, pooled.result, "cpp")
    Assertion.eq(linked, [True], "one link before the fork, from the facts of every file")


def JT_pool_crash_merge() -> None:
    """
        A check crashing on two files in different batches gives, as serially, one `jccs/internal-error` on the
        first crashing file in path order, naming it and every later file of the check, and no finding of that
        check after it; the other check runs everywhere.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {f"f{index:02d}.c": (b"BOOM\n" if index in (13, 37) else b"TODO\n") * (1 + index % 9) for index in range(C_FILES)}
    plan: ActivePlan = _crash_plan()
    serial: RunResult = run_plan(plan, build_project_context(contents))
    pooled: RunResult = run_plan(plan, build_project_context(contents), workers=4)
    _same(serial, pooled, "crash")
    crashes: list[Diagnostic] = [item for item in pooled.diagnostics if item.rule_id == INTERNAL_ERROR_CODE]
    Assertion.eq(len(crashes), 1, "one crash per check")
    Assertion.eq((crashes[0].location.path, crashes[0].data["files"][:2], len(crashes[0].data["files"])), ("f13.c", ("f13.c", "f14.c"), C_FILES - 13), "crash files")
    Assertion("boom in f13.c" in crashes[0].message, "first crash message")
    Assertion.eq(pooled.internal_errors, 1, "internal errors")


def JT_pool_progress() -> None:
    """
        With a pool, `on_file` reports every file exactly once (in completion order, by batch).

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {f"f{index:02d}.c": b"TODO\n" * (1 + index) for index in range(C_FILES)}
    done: list[str] = []
    result: RunResult = run_plan(_crash_plan(), build_project_context(contents), on_file=done.extend, workers=4)
    Assertion.eq(sorted(done), sorted(contents), "every file once")
    Assertion.eq(len(done), len(contents), "no file twice")
    Assertion.eq(result.internal_errors, 0, "no crash")


def JT_pool_worker_crash() -> None:
    """
        A worker process that dies gives one `jccs/internal-error` (`check 'jccs:pool' crashed`) naming the files it
        left unfinished, counted in `internal_errors`, every file still reported done once, and exit 1.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    killing = BoundCheck(rule, rule.checks[0], WorkerKillingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    plan: ActivePlan = ActivePlan((BoundRule(rule, MappingProxyType({}), (killing,)),), layer=Layer.TEXT)
    contents: dict[str, bytes] = {f"f{index:02d}.c": b"int x;\n" for index in range(10)}
    done: list[str] = []
    result: RunResult = run_plan(plan, build_project_context(contents), on_file=done.extend, workers=2)
    crashes: list[Diagnostic] = [item for item in result.diagnostics if item.rule_id == INTERNAL_ERROR_CODE]
    Assertion.eq(len(crashes), 1, "one pool error")
    Assertion(crashes[0].message.startswith("check 'jccs:pool' crashed: "), f"message: {crashes[0].message}")
    Assertion.eq((crashes[0].location.path, crashes[0].data["files"]), ("f00.c", tuple(sorted(contents))), "unfinished files")
    Assertion.eq(result.internal_errors, 1, "internal errors")
    Assertion.eq(sorted(done), sorted(contents), "every file reported once")
    Assertion.eq(run_plan(plan, build_project_context(contents)).internal_errors, 0, "serial run unaffected")
    serial: RunResult = run_plan(_crash_plan(), build_project_context({"a.c": b"BOOM\n", "b.c": b"TODO\n"}))
    check_crash: Diagnostic = next(item for item in serial.diagnostics if item.rule_id == INTERNAL_ERROR_CODE)
    Assertion.eq((type(crashes[0].data["files"]), sorted(crashes[0].data)), (type(check_crash.data["files"]), sorted(check_crash.data)), "data shape")
    Assertion.eq({key: type(value) for key, value in json_data(crashes[0].data).items()},
                 {key: type(value) for key, value in json_data(check_crash.data).items()}, "JSON data shape")


def JT_pool_analysis_errors() -> None:
    """
        A frontend that raises in a worker gives the same `jccs/analysis-error` diagnostics, counters and exit code
        as serially (demo addon).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {f"src/file_{index:02d}.demo": ("fn f(a, b, c)\nCRASH\nend\n" if index % 9 == 4 else "fn g(a, b, c)\nend\n") for index in range(30)}
    files.update({f"src/file_{index:02d}.c": "int x; \n" for index in range(10)})
    only: tuple[str, ...] = ("demo:demo/structure/function_length", "jccs:epitech/global_scope/trailing_spaces")
    serial: CheckReport = _check(files, 1, addons=(DEMO,), only=only)
    pooled: CheckReport = _check(files, 4, addons=(DEMO,), only=only)
    _same(serial.result, pooled.result, "analysis errors")
    errors: list[str] = [item.location.path for item in pooled.result.diagnostics if item.rule_id == ANALYSIS_ERROR_CODE]
    Assertion.eq(errors, ["src/file_04.demo", "src/file_13.demo", "src/file_22.demo"], "analysis errors")
    Assertion.eq((pooled.exit_code, pooled.result.internal_errors), (ExitCode.INTERNAL, 3), "outcome")


def JT_pool_forkserver_same_report_c() -> None:
    """
        With the forkserver of `jccs ui`, the workers rebuild the run and the generated project of 60 C files gives
        the same report as serially and with forked workers; `rebuild_run` gives the plan and project of the check,
        and refuses a project changed on disk.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _c_files(C_FILES)
    serial: CheckReport = _check(files, 1)
    forked: CheckReport = _check(files, 4)
    with _forkserver():
        rebuilt: CheckReport = _check(files, 4)
    Assertion.eq((forked.workers, rebuilt.workers), (4, 4), "workers used")
    _same(serial.result, rebuilt.result, "forkserver against serial")
    _same(forked.result, rebuilt.result, "forkserver against fork")
    Assertion.eq(rebuilt.exit_code, serial.exit_code, "exit code")
    with tempfile.TemporaryDirectory(prefix="jccs-pool-") as directory:
        root: Path = Path(directory).resolve()
        _write_project(root, files, "")
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=())
        options: CheckOptions = CheckOptions(use_cache=False, create_project_directory=False, services=services)
        prepared: PreparedRun = prepare_run(root, options)
        spec: RunSpec | None = run_spec(root, options, prepared)
        Assertion(spec is not None, "no run spec")
        if spec is not None:
            plan, project = rebuild_run(spec)
            Assertion.eq(sorted(project.files), sorted(prepared.contents), "rebuilt files")
            _same(serial.result, run_plan(plan, project, serial.result.files_analyzed), "rebuilt run")
            (root / "src/dir_0/file_00.c").write_text("int changed;\n", encoding="utf-8")
            try:
                rebuild_run(spec)
                Assertion(False, "a changed project was rebuilt")
            except PoolRebuildError:
                pass


def JT_pool_forkserver_same_report_python() -> None:
    """
        With the forkserver, a Python project (python addon, discovered from its entry point) gives the same report
        as serially.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_python.addon import ADDON as PYTHON
    files: dict[str, str] = {
        f"pkg/module_{index}.py": f"import os\n\n\ndef BadName_{index}(a,b):\n    x=1\n    if a:\n        return b  \n    return None\n"
        for index in range(12)
    }
    files["pkg/broken.py"] = "def f(:\n    pass\n"
    serial: CheckReport = _check(files, 1, addons=(PYTHON,), discover=True)
    with _forkserver():
        rebuilt: CheckReport = _check(files, 3, addons=(PYTHON,), discover=True)
    Assertion(len(serial.result.diagnostics) > 12, "the project gives too few diagnostics")
    Assertion(any(item.location.path.endswith(".py") and item.rule_id.startswith("python") for item in serial.result.diagnostics), "no Python diagnostic")
    Assertion.eq(rebuilt.workers, 3, "workers used")
    _same(serial.result, rebuilt.result, "python forkserver")


def JT_pool_forkserver_rebuild_refused() -> None:
    """
        A file changed on disk after the check loaded it: the forkserver workers refuse to rebuild the run, the
        checking process checks their batches itself, and the report is the one of the loaded contents; every file
        is reported done once.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _c_files(C_FILES)
    serial: CheckReport = _check(files, 1)
    done: list[int] = []

    def change(forecast: RunForecast) -> None:
        (forecast.root / "src/dir_0/file_00.c").write_text("int changed;\n", encoding="utf-8")
        done.append(forecast.files)
    with _forkserver():
        rebuilt: CheckReport = _check(files, 4, on_forecast=change)
    Assertion.eq(len(done), 1, "forecast")
    Assertion.eq(rebuilt.workers, 4, "workers asked")
    _same(serial.result, rebuilt.result, "refused rebuild")


def JT_pool_forkserver_refusals() -> None:
    """
        `rebuild_loop` refuses a plan with other checks and a missing file (`PoolRebuildError`); injected addon
        candidates that cannot be sent to a worker run the check serial; SERIAL (the forkserver could not start)
        makes every check serial.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {"a.c": b"TODO\n", "b.c": b"int x;\n"}
    plan: ActivePlan = _crash_plan()
    project: Any = build_project_context(contents)
    chooser: CheckSelection = CheckSelection(plan)
    run: RunSpec = RunSpec(".", ".", {}, (), ".", None, "")
    spec: LoopSpec = loop_spec(run, list(project.files.values()), chooser, [True] * len(chooser.entries), True)
    Assertion.eq(sorted(rebuild_loop(spec, plan, project).per_file), ["a.c", "b.c"], "same inputs")
    for label, bad in (("other checks", LoopSpec(run, spec.paths, spec.allowed, spec.entries[:-1], True)),
                       ("missing file", LoopSpec(run, ("a.c", "z.c"), spec.allowed, spec.entries, True))):
        try:
            rebuild_loop(bad, plan, project)
        except PoolRebuildError:
            continue
        Assertion(False, f"{label}: not refused")
    files: dict[str, str] = {f"src/file_{index:02d}.c": "int x; \n" for index in range(10)}
    with _forkserver():
        report: CheckReport = _check(files, 4, addons=(DEMO,))
    Assertion.eq(report.workers, 1, "test-kit candidates")
    set_pool_start(PoolStart.SERIAL)
    try:
        Assertion.eq(resolve_workers(4, 30.0, 500), 1, "serial start")
        Assertion.eq(resolve_workers(None, 30.0, 500), 1, "serial start, auto")
    finally:
        set_pool_start(PoolStart.FORK)
    Assertion.eq(resolve_workers(4, 30.0, 500), 4, "fork again")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/pool.py (plan 26, SPEED-03).
JTT_JCCS_ENGINE_Pool: JarTest = JarTest()
JTT_JCCS_ENGINE_Pool.fetch()
require(JTT_JCCS_ENGINE_Pool, "JT_pool_same_report_python", module_command("jccs_python"))
require(JTT_JCCS_ENGINE_Pool, "JT_pool_forkserver_same_report_python", module_command("jccs_python"))
require(JTT_JCCS_ENGINE_Pool, "JT_pool_same_report_cpp", module_command("jccs_cpp"))

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Pool.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Pool))
