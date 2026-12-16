import io
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from jccs_api.testing import _run_config, _write_project
from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.constants import INTERNAL_ERROR_CODE, TIMEOUT_CODE
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.api import CheckOptions, CheckReport, check_project
import sources.engine.pool as pool_module
from sources.engine.budget import RunBudget
from sources.engine.outcome import describe_outcome
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, build_plan
from sources.engine.runner import RunResult, run_plan
from sources.enums import Detection, ExitCode, FileKind, Layer, SeverityLevel
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.services import Services
from tests.JT.ENGINE.JT_ENGINE_JCCS_Pool import RULE_TEXT, _c_files
from tests.JT.helpers import suite_exit_code


# Seconds a worker sleeps on each file of the slow check (the pool test needs batches still pending at the deadline).
SLOW_FILE_SECONDS: float = 0.05

# Batches per worker of the pool test: one file per batch, so that most batches are still pending at the deadline.
ONE_FILE_BATCHES: int = 20

# Qualified ID of the TODO rule of the plans of this group.
TODO_RULE: str = "project:demo/todo"


class SlowPrimitive(Primitive):
    """
        Primitive that sleeps on each file and reports nothing (keeps the pool busy).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "slow".
    """

    kind = "slow"
    layer = Layer.TEXT

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Sleep `SLOW_FILE_SECONDS` per file.

            Parameters
            ----------
            run : CheckRun
                Files to analyse.

            Returns
            ----------
            Iterator[Finding]
                Nothing.
        """
        for _ in run.files:
            time.sleep(SLOW_FILE_SECONDS)
        return iter(())


class SpanningPrimitive(Primitive):
    """
        Primitive that spans the file set (`naming` on `path_component`, `runner.FILE_SET_CHECKS`) and reports line 1
        of every file it receives.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "naming".
    """

    kind = "naming"
    layer = Layer.TEXT
    targets = ("path_component",)

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report line 1 of each file.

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
            yield Finding(source.path, 1, 1)


def _ticks(start: float = 0.0, step: float = 1.0) -> Callable[[], float]:
    """
        Fake clock that moves `step` seconds at each reading.

        Parameters
        ----------
        start : float
            First reading.
        step : float
            Seconds between two readings.

        Returns
        ----------
        Callable[[], float]
            The clock.
    """
    now: list[float] = [start - step]

    def clock() -> float:
        now[0] += step
        return now[0]

    return clock


def _plan(*extra: Primitive) -> ActivePlan:
    """
        Plan of the TODO rule, plus one check of each extra primitive.

        Parameters
        ----------
        *extra : Primitive
            Primitives to bind as checks of the same rule text.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    todo: BoundRule = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",)).rules[0]
    checks: tuple[BoundCheck, ...] = tuple(BoundCheck(rule, rule.checks[0], primitive, MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC,
                                                      frozenset({FileKind.C})) for primitive in extra)
    rules: tuple[BoundRule, ...] = (BoundRule(rule, MappingProxyType({}), checks), todo) if checks else (todo,)
    return ActivePlan(rules, layer=Layer.TEXT)


def _todo_files(count: int) -> dict[str, bytes]:
    """
        C files with one TODO each.

        Parameters
        ----------
        count : int
            Number of files.

        Returns
        ----------
        dict[str, bytes]
            Content by path.
    """
    return {f"f{index:02d}.c": b"// TODO\n" for index in range(count)}


def JT_budget_clock() -> None:
    """
        `RunBudget`: not expired before its deadline, expired from it on (and then for good), `leave` records files
        and cuts the run; the reason counts the files, or names the spanning checks when no file was left; one
        `jccs/timeout` info diagnostic per file left, in path order.

        Returns
        ----------
        None
            Nothing.
    """
    budget: RunBudget = RunBudget(2.5, _ticks())
    Assertion.eq([budget.expired(), budget.expired(), budget.cut], [False, False, False], "before the deadline")
    Assertion.eq([budget.expired(), budget.cut], [True, True], "at the deadline")
    Assertion.eq(budget.reason(), "time budget of 2.5 s exceeded: the checks spanning the file set did not run", "reason without files")
    budget.leave(["b.c", "a.c"])
    Assertion.eq(budget.reason(), "time budget of 2.5 s exceeded: 2 file(s) not analysed", "reason with files")
    items: list[Diagnostic] = budget.diagnostics()
    Assertion.eq([(item.rule_id, item.severity, item.location) for item in items],
                 [(TIMEOUT_CODE, SeverityLevel.INFO, Location("a.c", 1, 1)), (TIMEOUT_CODE, SeverityLevel.INFO, Location("b.c", 1, 1))], "diagnostics")
    Assertion("time budget of 2.5 s (--timeout)" in items[0].message, f"message: {items[0].message}")


def JT_budget_serial_cut() -> None:
    """
        Serial run: the budget is asked before each file; from the first file it refuses, the files left get one
        `jccs/timeout` diagnostic each and no finding, and they are not in `files_analyzed`.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = _todo_files(6)
    budget: RunBudget = RunBudget(2.5, _ticks())
    result: RunResult = run_plan(_plan(), build_project_context(contents), budget=budget)
    Assertion.eq(result.files_analyzed, ("f00.c", "f01.c"), "files analysed")
    Assertion.eq(sorted(budget.not_analysed), ["f02.c", "f03.c", "f04.c", "f05.c"], "files left")
    by_file: dict[str, list[str]] = {}
    for item in result.diagnostics:
        by_file.setdefault(item.location.path, []).append(item.rule_id)
    Assertion.eq(by_file, {"f00.c": [TODO_RULE], "f01.c": [TODO_RULE], **{path: [TIMEOUT_CODE] for path in ("f02.c", "f03.c", "f04.c", "f05.c")}}, "diagnostics")
    Assertion.eq(run_plan(_plan(), build_project_context(contents), budget=RunBudget(1000.0)).files_analyzed, tuple(sorted(contents)), "a budget not spent")


def JT_budget_pool_cut() -> None:
    """
        Pool run: once the first batch is done the budget is spent, the batches no worker started are cancelled and
        their files left; the batches already running finish. Every file is either analysed or left, never both,
        and each file left has exactly one diagnostic, its `jccs/timeout`.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = _todo_files(40)
    readings: list[int] = []

    def clock() -> float:
        readings.append(1)
        return 0.0 if len(readings) == 1 else 100.0

    budget: RunBudget = RunBudget(1.0, clock)
    batches: int = pool_module.POOL_BATCHES_PER_WORKER
    pool_module.POOL_BATCHES_PER_WORKER = ONE_FILE_BATCHES
    try:
        result: RunResult = run_plan(_plan(SlowPrimitive()), build_project_context(contents), workers=2, budget=budget)
    finally:
        pool_module.POOL_BATCHES_PER_WORKER = batches
    analysed: set[str] = set(result.files_analyzed)
    Assertion(budget.cut and budget.not_analysed, f"no batch was cancelled ({len(analysed)} analysed)")
    Assertion.eq((analysed & budget.not_analysed, analysed | budget.not_analysed), (set(), set(contents)), "analysed or left")
    left: list[Diagnostic] = [item for item in result.diagnostics if item.location.path in budget.not_analysed]
    Assertion.eq(sorted((item.location.path, item.rule_id) for item in left), [(path, TIMEOUT_CODE) for path in sorted(budget.not_analysed)], "files left")
    Assertion.eq({item.location.path for item in result.diagnostics if item.rule_id == TODO_RULE}, analysed, "findings of the files analysed")


def JT_budget_spanning_checks() -> None:
    """
        A budget spent after the last file keeps every file analysed but skips the checks that span the file set:
        the run is cut with no file left.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = _todo_files(4)
    plan: ActivePlan = _plan(SpanningPrimitive())
    full: RunResult = run_plan(plan, build_project_context(contents))
    Assertion.eq(sum(1 for item in full.diagnostics if item.rule_id == TODO_RULE), 8, "without a budget: TODO and spanning findings")
    done: list[str] = []
    budget: RunBudget = RunBudget(1.0, lambda: 100.0 if len(done) == len(contents) else 0.0)
    result: RunResult = run_plan(plan, build_project_context(contents), on_file=done.extend, budget=budget)
    Assertion.eq((result.files_analyzed, budget.cut, budget.not_analysed), (tuple(sorted(contents)), True, set()), "every file analysed, run cut")
    Assertion.eq(len(result.diagnostics), 4, f"spanning findings left out: {[item.rule_id for item in result.diagnostics]}")


def JT_budget_parse_phase() -> None:
    """
        `build_project_context(stop=)`: once `stop` answers True, the C files left are neither lexed nor parsed and
        have no facts.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {f"f{index}.c": b"int f(void)\n{\n    return 0;\n}\n" for index in range(4)}
    Assertion.eq(len(build_project_context(contents).facts), 4, "without stop")
    Assertion.eq(len(build_project_context(contents, stop=lambda: True).facts), 0, "stopped at once")
    asked: list[int] = []

    def stop() -> bool:
        asked.append(1)
        return len(asked) > 5

    project: ProjectContext = build_project_context(contents, stop=stop)
    Assertion.eq(sorted(project.facts), ["f0.c"], "stopped while parsing")


def JT_budget_outcome() -> None:
    """
        A cut run exits TIMEOUT whatever its findings (with their count in the reason); a crash still exits INTERNAL.

        Returns
        ----------
        None
            Nothing.
    """
    finding: Diagnostic = Diagnostic("demo/todo", "todo", "todo", SeverityLevel.MAJOR, "todo", Location("a.c", 1, 1))
    crash: Diagnostic = Diagnostic(INTERNAL_ERROR_CODE, None, INTERNAL_ERROR_CODE, SeverityLevel.FATAL, "boom", Location("a.c", 1, 1))
    reason: str = "time budget of 1 s exceeded: 2 file(s) not analysed"
    cut = describe_outcome([finding], fail_on=SeverityLevel.MINOR, max_errors=0, strict_heuristics=False, timeout=reason)
    Assertion.eq((cut.exit_code, cut.reason), (ExitCode.TIMEOUT, f"{reason}; 1 finding(s) >= minor in the files analysed"), "timeout")
    crashed = describe_outcome([finding, crash], fail_on=SeverityLevel.MINOR, max_errors=0, strict_heuristics=False, timeout=reason)
    Assertion.eq((crashed.exit_code, crashed.reason.endswith(reason)), (ExitCode.INTERNAL, True), "a crash wins")
    Assertion.eq(describe_outcome([finding], fail_on=SeverityLevel.MINOR, max_errors=0, strict_heuristics=False).exit_code, ExitCode.FINDINGS, "no budget")


def JT_budget_check_project_cache() -> None:
    """
        `check_project` with a budget spent at once: every file is left (exit TIMEOUT), and none is stored in the
        result cache: the next run without a budget checks them all, the one after serves them all from the cache.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-budget-") as directory:
        root: Path = Path(directory).resolve()
        files: dict[str, str] = _c_files(6)
        _write_project(root, files, _run_config("", (), None))
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=())

        def check(timeout: float | None) -> CheckReport:
            return check_project(root, CheckOptions(use_cache=True, cache_directory=root / "cache", create_project_directory=False, services=services,
                                                    parallel=1, timeout=timeout))

        cut: CheckReport = check(1e-9)
        left: set[str] = {item.location.path for item in cut.result.diagnostics if item.rule_id == TIMEOUT_CODE}
        Assertion.eq((cut.exit_code, cut.result.files_analyzed), (ExitCode.TIMEOUT, ()), f"cut run: {cut.outcome.reason}")
        Assertion(left and all(item.rule_id == TIMEOUT_CODE for item in cut.result.diagnostics), "only jccs/timeout diagnostics")
        cold: CheckReport = check(None)
        Assertion.eq((cold.cache.hits, cold.exit_code is not ExitCode.TIMEOUT), (0, True), "nothing stored by the cut run")
        warm: CheckReport = check(None)
        Assertion.eq(warm.cache.hits, len(warm.result.files_analyzed), "stored by the full run")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/budget.py and the time budget of a run (`check --timeout`, IDEAS 1.2).
JTT_JCCS_ENGINE_Budget: JarTest = JarTest()
JTT_JCCS_ENGINE_Budget.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Budget.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Budget))
