import dataclasses
import string
from collections.abc import Callable, Iterator
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.outcome import Outcome, counts_toward_failure, describe_outcome, evaluate_outcome
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, CheckSelection, build_plan
from sources.engine import runner
from sources.engine.runner import _MessageValues, _to_diagnostic, compile_message, execute_plan, render_message, run_plan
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


def JT_diagnostic_printable_text() -> None:
    """
        A diagnostic writes the bytes a non-UTF-8 file quotes (lone surrogates of `surrogateescape`) as `\\xNN` in its
        message and in every string of its data, nested ones included; a clean diagnostic keeps its own objects.

        Returns
        ----------
        None
            Nothing.
    """
    location: Location = Location("a.c", 1, 1)
    data: dict[str, Any] = {"value": "caf\udce9", "edits": [[0, 1, "\udcff"]], "limit": 3}
    item: Diagnostic = Diagnostic("demo/x", None, "X", SeverityLevel.MINOR, "name 'caf\udce9'", location, data=MappingProxyType(data))
    Assertion.eq((item.message, dict(item.data)), ("name 'caf\\xe9'", {"value": "caf\\xe9", "edits": [[0, 1, "\\xff"]], "limit": 3}), "escaped bytes")
    clean_data: MappingProxyType[str, Any] = MappingProxyType({"value": "café"})
    clean: Diagnostic = Diagnostic("demo/x", None, "X", SeverityLevel.MINOR, "café", location, data=clean_data)
    Assertion(clean.data is clean_data and clean.message == "café", "a clean diagnostic was copied")


def JT_runner_releases_units() -> None:
    """
        Once a file is done, its analysis is dropped (plan 26, SPEED-04); a second run on the same context builds the
        units again and gives the same diagnostics. A check spanning the file set that needs tokens keeps the units
        of its files (`FileLoop.kept`).

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT.replace("text_regex\npattern = TODO", "node_metric\nmeasure = body_lines\nmax = 1"), "demo", "todo")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    contents: dict[str, bytes] = {"a.c": b"int f(void)\n{\n    int x = 1;\n\n    return x;\n}\n", "b.c": b"int g(void)\n{\n    x = ;\n}\n", "Makefile": b"all:\n"}
    project = build_project_context(contents)
    Assertion.eq(project.units.built, ("a.c", "b.c"), "units not built by the context")
    first = run_plan(plan, project)
    Assertion.eq((project.units.built, project.units.released), ((), frozenset({"a.c", "b.c"})), "units kept after their file")
    Assertion.eq(sorted({item.location.path for item in first.diagnostics}), ["a.c", "b.c"], "invalid diagnostics")
    Assertion.eq(run_plan(plan, project), first, "rebuilt units changed the result")
    Assertion.eq(run_plan(plan, build_project_context(contents)), first, "fresh context differs")
    bound: BoundCheck = plan.rules[0].checks[0]
    spanning = frozenset({(bound.primitive.kind, bound.check.selection.target or bound.primitive.targets[0])})
    saved = runner.FILE_SET_CHECKS
    runner.FILE_SET_CHECKS = spanning
    try:
        project = build_project_context(contents)
        loop = runner.build_file_loop(plan, project, list(project.files.values()), CheckSelection(plan), [True], True)
        Assertion.eq((loop.kept, loop.per_file), (frozenset({"a.c", "b.c"}), {}), "spanning check files not kept")
        spanned = run_plan(plan, project)
        Assertion.eq(project.units.built, ("a.c", "b.c"), "units of a spanning check dropped")
        Assertion.eq(spanned.diagnostics, first.diagnostics, "spanning run differs")
    finally:
        runner.FILE_SET_CHECKS = saved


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


def _formatter_message(template: str, values: dict[str, Any]) -> str:
    """
        Reference rendering of a message: `string.Formatter` with unknown placeholders kept as written (the
        rendering before plan 26).

        Parameters
        ----------
        template : str
            The template.
        values : dict[str, Any]
            Placeholder values.

        Returns
        ----------
        str
            The message.
    """
    return string.Formatter().vformat(template, (), _MessageValues(values))


def _outcome(function: Callable[[], str]) -> tuple[str, str]:
    """
        Text or error of a rendering, to compare two renderings including their failures.

        Parameters
        ----------
        function : Callable[[], str]
            The rendering.

        Returns
        ----------
        tuple[str, str]
            ("ok", text) or (error class name, error message).
    """
    try:
        return "ok", function()
    except Exception as error:
        return type(error).__name__, str(error)


def JT_compile_message_plain_fields() -> None:
    """
        `compile_message` parses templates of plain names (with spec and !s/!r/!a conversions) once and memoises
        them; any other placeholder or a malformed template gives None.

        Returns
        ----------
        None
            Nothing.
    """
    compiled = compile_message("{code}: '{name}' is {value:>4} > {limit!r}")
    Assertion(compiled is not None, "plain template not compiled")
    Assertion(compile_message("{code}: '{name}' is {value:>4} > {limit!r}") is compiled, "template not memoised")
    Assertion.eq(compile_message("no placeholder"), (("no placeholder", None, "", compiled[0][3]),), "literal template")
    Assertion.eq(compile_message(""), (), "empty template")
    Assertion(compile_message("{{code}} {a!s} {b!a}") is not None, "escaped braces or conversions refused")
    for template in ("{a.real}", "{a[0]}", "{0}", "{}", "{a:{width}}", "{a!x}", "{a", "a}", "{ a}"):
        Assertion(compile_message(template) is None, f"{template!r} compiled")


def JT_render_message_same_as_formatter() -> None:
    """
        `render_message` gives the text of `string.Formatter` for plain fields, keeps unknown placeholders as written
        (with their spec and conversion applied), and falls back for attribute, index and positional fields.

        Returns
        ----------
        None
            Nothing.
    """
    values: dict[str, Any] = {"code": "C-F3", "name": "main", "value": 92, "limit": 80, "ratio": 0.256, "items": ("x", "y"), "text": "abc"}
    templates: tuple[str, ...] = (
        "{code}: '{name}' is {value} columns (max {limit})", "{value:>6}|{value:<6}|{value:06d}|{ratio:.1%}", "{name!r} {name!s} {name!a} {code!r:>10}",
        "{{code}} {{{code}}}", "{missing} {missing:>12} {missing!r} {code}{missing}", "", "plain", "{items[1]} {text.upper} {ratio.real}",
    )
    for template in templates:
        Assertion.eq(render_message(template, values), _formatter_message(template, values), f"{template!r} differs")
    Assertion.eq(render_message("{a} {b}", {"a": 1}), "1 {b}", "unknown placeholder")


def JT_render_message_same_errors() -> None:
    """
        Invalid templates or specs raise the same error, with the same message, as `string.Formatter`.

        Returns
        ----------
        None
            Nothing.
    """
    values: dict[str, Any] = {"name": "main", "value": 3}
    for template in ("{0}", "{}", "{name", "name}", "{name!x}", "{name:d}", "{missing:d}", "{value:q}", "{name[5]}", "{name.nothing}"):
        expected: tuple[str, str] = _outcome(lambda: _formatter_message(template, values))
        Assertion(expected[0] != "ok", f"{template!r} did not fail")
        Assertion.eq(_outcome(lambda: render_message(template, values)), expected, f"{template!r} error differs")


def JT_runner_diagnostic_message() -> None:
    """
        The message of a diagnostic gives the finding fields precedence over its data, and its data over the rule
        arguments, as `string.Formatter` on the merged values; a finding message wins; complex templates fall back.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT, "demo", "todo")
    arguments: dict[str, Any] = {"width": 80, "name": "argument", "extra": "from-arguments", "shared": "argument"}
    finding: Finding = Finding("a.c", 4, 2, name="f", value=92, data=MappingProxyType({"shared": "data", "code": "data-code", "only": [1, 2]}))
    bare: Finding = Finding("a.c", 1, 1)
    templates: tuple[str, ...] = (
        "{code} {check} {path}:{line}:{column} {name} {value:>5} {limit} {width} {extra} {shared} {only} {unknown}",
        "{only[1]} {shared.__class__.__name__} {code!r}", "{name}|{value}|{limit}",
    )
    for template in templates:
        check = dataclasses.replace(rule.checks[0], message=template)
        bound = BoundCheck(rule, check, CrashingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
        for item in (finding, bare):
            values: dict[str, Any] = dict(arguments)
            values.update(item.data)
            values.update({
                "code": rule.code, "check": "todo", "path": item.path, "line": item.line, "column": item.column, "name": item.name if item.name is not None else "",
                "value": item.value if item.value is not None else "", "limit": item.limit if item.limit is not None else "",
            })
            Assertion.eq(_to_diagnostic(bound, arguments, item).message, _formatter_message(template, values), f"{template!r} message differs")
    check = dataclasses.replace(rule.checks[0], message="")
    bound = BoundCheck(rule, check, CrashingPrimitive(), MappingProxyType({}), SeverityLevel.MINOR, Detection.AUTOMATIC, frozenset({FileKind.C}))
    Assertion.eq(_to_diagnostic(bound, arguments, bare).message, f"{rule.code}: style violation", "default message")
    Assertion.eq(_to_diagnostic(bound, arguments, dataclasses.replace(bare, message="own text {code}")).message, "own text {code}", "finding message")


def JT_runner_selection_same_result() -> None:
    """
        `execute_plan` gives the same diagnostics with a shared `CheckSelection`, with one of another plan (rebuilt),
        and without one, also with an `include` filter.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(RULE_TEXT + "[check:again]\nkind = text_regex\npattern = FIXME\n", "demo", "todo")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    other = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/todo",))
    project = build_project_context({"a.c": b"TODO FIXME\n", "b.c": b"FIXME\n", "a.h": b"TODO\n", "Makefile": b"all:\n"})
    shared: CheckSelection = CheckSelection(plan)
    plain = execute_plan(plan, project)
    Assertion(len(plain[0]) == 3, "invalid diagnostic count")
    Assertion.eq(execute_plan(plan, project, selection=shared), plain, "shared selection differs")
    Assertion.eq(execute_plan(plan, project, selection=shared), plain, "memoised selection differs")
    Assertion.eq(execute_plan(plan, project, selection=CheckSelection(other)), plain, "selection of another plan used")
    only_again: Callable[[BoundCheck], bool] = lambda bound: bound.check.id == "again"
    filtered = execute_plan(plan, project, ["b.c", "a.c"], include=only_again)
    Assertion.eq([item.check_id for item in filtered[0]], ["again", "again"], "include ignored")
    Assertion.eq(execute_plan(plan, project, ["b.c", "a.c"], include=only_again, selection=shared), filtered, "filtered run differs")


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
