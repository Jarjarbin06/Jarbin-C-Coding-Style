from collections.abc import Iterator
from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.outcome import Outcome, counts_toward_failure, describe_outcome, evaluate_outcome
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, build_plan
from sources.engine.runner import render_message, run_plan
from sources.enums import Detection, ExitCode, FileKind, Layer, SeverityLevel
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from tests.JT.helpers import suite_exit_code


class CrashingPrimitive(Primitive):
    """
        Primitive that always raises, to test failure isolation.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "crash".
    """

    kind = "crash"
    layer = Layer.TEXT

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Raise.

            Parameters
            ----------
            run : CheckRun
                Ignored.

            Returns
            ----------
            Iterator[Finding]
                Never returns.
        """
        raise RuntimeError("boom")


class DuplicatingPrimitive(Primitive):
    """
        Primitive that reports the same finding twice at the start of every file, to test the merge of identical
        diagnostics.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "twice".
    """

    kind = "twice"
    layer = Layer.TEXT

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Yield two identical findings per file.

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
            yield Finding(source.path, 1, 1)


# Rule whose first check finds "TODO" in C files only.
RULE_TEXT: str = "[rule]\nschema = 2\nid = demo/todo\nseverity = minor\napplies_to = c\n[check:todo]\nkind = text_regex\npattern = TODO\n"


def _diagnostic(severity: SeverityLevel, detection: Detection = Detection.AUTOMATIC, review: bool = False, rule: str = "demo/x") -> Diagnostic:
    """
        Build a diagnostic for outcome tests.

        Parameters
        ----------
        severity : SeverityLevel
            Severity.
        detection : Detection
            Detection level.
        review : bool
            Review flag.
        rule : str
            Rule ID.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    return Diagnostic(rule, None, rule, severity, "m", Location("a.c", 1, 1), detection, review)


def JT_runner_targets_and_kinds() -> None:
    """
        Checks only see the targets of their file kinds, while the context holds every file.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    project = build_project_context({"a.c": b"// TODO\n", "b.c": b"// TODO\n", "a.h": b"// TODO\n"})
    everything = run_plan(plan, project)
    Assertion.eq([item.location.path for item in everything.diagnostics], ["a.c", "b.c"], "file kinds ignored")
    targeted = run_plan(plan, project, ["b.c"])
    Assertion.eq([item.location.path for item in targeted.diagnostics], ["b.c"], "targets ignored")
    Assertion.eq(targeted.files_analyzed, ("b.c",), "invalid analysed files")


def JT_runner_crash_isolation() -> None:
    """
        A crashing check becomes one jccs/internal-error diagnostic; other checks still run.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    good = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",)).rules[0]
    crashing = BoundCheck(rule, rule.checks[0], CrashingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    plan = ActivePlan((BoundRule(rule, MappingProxyType({}), (crashing,)), good), layer=Layer.TEXT)
    result = run_plan(plan, build_project_context({"a.c": b"TODO\n"}))
    Assertion.eq(result.internal_errors, 1, "crash not counted")
    Assertion.eq(sorted(item.rule_id for item in result.diagnostics), ["jccs/internal-error", "project:demo/todo"], "crash not isolated")
    Assertion(evaluate_outcome(result.diagnostics, fail_on=SeverityLevel.FATAL, max_errors=99, strict_heuristics=False) is ExitCode.INTERNAL, "crash masked")


def JT_runner_crash_on_several_files() -> None:
    """
        Files are checked one by one: a check that crashes on the first file gives one jccs/internal-error naming that
        file and the files it still had to check, and is not run again; the other checks run on every file, and
        `on_file` gets each file once, in order.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    good = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",)).rules[0]
    crashing = BoundCheck(rule, rule.checks[0], CrashingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    plan = ActivePlan((BoundRule(rule, MappingProxyType({}), (crashing,)), good), layer=Layer.TEXT)
    done: list[str] = []
    result = run_plan(plan, build_project_context({"a.c": b"TODO\n", "b.c": b"TODO\n", "c.c": b"TODO\n"}), on_file=done.extend)
    crashes: list[Diagnostic] = [item for item in result.diagnostics if item.rule_id == "jccs/internal-error"]
    Assertion.eq((result.internal_errors, len(crashes)), (1, 1), "one crash per check")
    Assertion.eq((crashes[0].location.path, crashes[0].data["files"]), ("a.c", ("a.c", "b.c", "c.c")), "crash files")
    Assertion.eq([item.location.path for item in result.diagnostics if item.rule_id == "project:demo/todo"], ["a.c", "b.c", "c.c"], "other check")
    Assertion.eq((done, result.checks_run), (["a.c", "b.c", "c.c"], 2), "files done and checks run")


def JT_runner_file_diagnostics() -> None:
    """
        Skipped, invalid UTF-8 and partially parsed files get internal diagnostics.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT.replace("text_regex\npattern = TODO", "node_metric\nmeasure = body_lines\nmax = 99"), "demo", "todo")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    project = build_project_context({"bad.c": b"int f(void)\n{\n    x = ;\n}\n", "latin.c": b"int x; // \xe9\n", "big.c": b""}, skipped={"big.c": "too large"})
    codes = sorted((item.location.path, item.rule_id) for item in run_plan(plan, project).diagnostics)
    Assertion.eq(codes, [("bad.c", "jccs/syntax-error"), ("big.c", "jccs/file-skipped"), ("latin.c", "jccs/encoding")], "invalid file diagnostics")


def JT_runner_sorted_and_unique() -> None:
    """
        Diagnostics are sorted by location; identical ones are merged.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT + "[check:again]\nkind = text_regex\npattern = TODO\n", "demo", "todo")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    result = run_plan(plan, build_project_context({"b.c": b"x TODO\n", "a.c": b"TODO\nTODO\n"}))
    keys = [(item.location.path, item.location.line, item.check_id) for item in result.diagnostics]
    Assertion.eq(keys, sorted(keys), "diagnostics not sorted")
    Assertion.eq(len(keys), 6, "invalid diagnostic count")
    twice = BoundCheck(rule, rule.checks[0], DuplicatingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    duplicated = run_plan(ActivePlan((BoundRule(rule, MappingProxyType({}), (twice,)),), layer=Layer.TEXT), build_project_context({"b.c": b"x\n", "a.c": b"x\n"}))
    Assertion.eq([(item.location.path, item.location.line, item.check_id) for item in duplicated.diagnostics], [("a.c", 1, "todo"), ("b.c", 1, "todo")], "identical diagnostics not merged")


def JT_render_message() -> None:
    """
        Unknown placeholders stay as written.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(render_message("{a} {b}", {"a": 1}), "1 {b}", "invalid rendering")


def JT_outcome_threshold() -> None:
    """
        Severity threshold, error budget, heuristics and manual items decide the exit code.

        Returns
        ----------
        None
            Nothing.
    """
    minor = _diagnostic(SeverityLevel.MINOR)
    info = _diagnostic(SeverityLevel.INFO)
    heuristic = _diagnostic(SeverityLevel.MAJOR, Detection.HEURISTIC, True)
    manual = _diagnostic(SeverityLevel.FATAL, Detection.MANUAL, True)
    Assertion(evaluate_outcome([minor], fail_on=SeverityLevel.MINOR, max_errors=0, strict_heuristics=False) is ExitCode.FINDINGS, "minor not failing")
    Assertion(evaluate_outcome([info], fail_on=SeverityLevel.MINOR, max_errors=0, strict_heuristics=False) is ExitCode.OK, "info failing")
    Assertion(evaluate_outcome([minor], fail_on=SeverityLevel.MINOR, max_errors=1, strict_heuristics=False) is ExitCode.OK, "budget ignored")
    Assertion(not counts_toward_failure(heuristic, SeverityLevel.INFO, False), "heuristic counted")
    Assertion(counts_toward_failure(heuristic, SeverityLevel.INFO, True), "strict heuristics ignored")
    Assertion(not counts_toward_failure(manual, SeverityLevel.INFO, True), "manual item counted")


def JT_outcome_analysis_errors() -> None:
    """
        `jccs/analysis-error` makes the run INTERNAL like `jccs/internal-error`, whatever the threshold, and the
        reason counts both kinds.

        Returns
        ----------
        None
            Nothing.
    """
    analysis: Diagnostic = Diagnostic("jccs/analysis-error", None, "jccs/analysis-error", SeverityLevel.FATAL, "m", Location("a.demo", 1, 1))
    internal: Diagnostic = Diagnostic("jccs/internal-error", None, "jccs/internal-error", SeverityLevel.FATAL, "m", Location("a.c", 1, 1))
    Assertion(evaluate_outcome([analysis], fail_on=SeverityLevel.FATAL, max_errors=10, strict_heuristics=False) is ExitCode.INTERNAL, "analysis error not internal")
    alone: Outcome = describe_outcome([analysis], fail_on=SeverityLevel.MINOR, max_errors=10, strict_heuristics=False)
    Assertion.eq((alone.exit_code, alone.reason), (ExitCode.INTERNAL, "1 file(s) could not be analysed"), "analysis error alone")
    both: Outcome = describe_outcome([analysis, internal], fail_on=SeverityLevel.MINOR, max_errors=10, strict_heuristics=False)
    Assertion.eq(both.reason, "1 check(s) crashed; 1 file(s) could not be analysed", "both reasons")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/runner.py and sources/engine/outcome.py.
JTT_JCCS_ENGINE_Runner: JarTest = JarTest()
JTT_JCCS_ENGINE_Runner.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Runner.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Runner))
