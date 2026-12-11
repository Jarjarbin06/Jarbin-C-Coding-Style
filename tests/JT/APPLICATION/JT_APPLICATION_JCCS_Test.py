import io
import json
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, Benchmark, Context, JarTest

from sources.constants import STATUS_ERROR, STATUS_FAILED, STATUS_PASSED, STATUS_SKIPPED
from sources.enums import ExitCode, SelfTestFormat
from sources.services import Services
from sources.subcommands.test.handler import TestOptions, run_test_cases
from sources.subcommands.test.render import render_json, render_junit, render_text
from sources.subcommands.test.runner import TestCase, jartest_call, jartest_cases, matches, plain_call, run_cases, timeout_supported
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Root of the repository.
REPOSITORY: Path = Path(__file__).resolve().parents[3]


def _fails() -> None:
    """
        A failing self-test.

        Returns
        ----------
        None
            Nothing.
    """
    print("diagnostic output")
    raise AssertionError("expected 1, got 2")


def _crashes() -> None:
    """
        A self-test that raises.

        Returns
        ----------
        None
            Nothing.
    """
    raise KeyError("missing")


def _sleeps() -> None:
    """
        A self-test slower than its budget.

        Returns
        ----------
        None
            Nothing.
    """
    time.sleep(2)


def JT_test_list_and_filter() -> None:
    """
        --list shows the IDs of both suites; --filter takes a glob or a group prefix.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["test", "--list"], REPOSITORY)
    ids: list[str] = out.splitlines()
    Assertion(code == 0 and ids[0].startswith("selftest/environment/") and any(item.startswith("jartest/CLI/Parser/") for item in ids), "--list wrong")
    Assertion.eq(run_main(["test", "--list", "--filter", "selftest/golden"], REPOSITORY)[1].count("\n"), 5, "group prefix filter")
    listed = json.loads(run_main(["test", "--list", "-f", "json", "--filter", "*/golden/*"], REPOSITORY)[1])
    Assertion(listed["schema_version"] == 2 and len(listed["tests"]) == 5, "--list json")
    Assertion.eq(run_main(["test", "--list", "-f", "junit"], REPOSITORY)[0], 2, "--list as junit accepted")
    Assertion.eq(run_main(["test", "--list", "--seed", "1"], REPOSITORY)[0], 2, "--list with --seed accepted")
    code, _, err = run_main(["test", "--filter", "selftest/nothing"], REPOSITORY)
    Assertion(code == 2 and "jccs test --list" in err, "empty selection not refused")
    case: TestCase = TestCase("jartest/CLI/Parser/is_flag_token", "jartest", plain_call(lambda: None))
    Assertion(matches(case, "jartest/CLI") and matches(case, "*flag*") and not matches(case, "jartest/CL"), "matches()")


def JT_test_runs_and_formats() -> None:
    """
        Self-tests and JarTests run through `jccs test`, in text, JSON and JUnit, to stdout or a file.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--no-color", "test", "--filter", "selftest/golden"], REPOSITORY)
    Assertion(code == 0 and "PASS  selftest/golden/project_run" in out and "Tests: 5 passed, 0 failed, 0 errors" in out, "text run wrong")
    document = json.loads(run_main(["test", "--filter", "jartest/Enums", "-f", "json"], REPOSITORY)[1])
    Assertion(document["summary"]["failed"] == 0 and document["summary"]["total"] > 3 and document["tests"][0]["suite"] == "jartest", "JarTest run wrong")
    with tempfile.TemporaryDirectory() as directory:
        target: Path = Path(directory) / "junit.xml"
        code, out, err = run_main(["test", "--filter", "selftest/environment", "-f", "junit", "-o", str(target)], REPOSITORY)
        suites = ElementTree.parse(target).getroot()
        Assertion(code == 0 and out == "" and "Tests:" in err and int(suites.get("tests")) >= 7, "junit file wrong")


def JT_test_progress() -> None:
    """
        In text to stdout, each test prints `[i/N] STATUS id (ms)` as soon as it has run, in execution order, before
        the summary; JSON on stdout and a report file keep stdout clean (no progress when stderr is not a terminal),
        and a text report file numbers its lines the same way.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--no-color", "test", "--filter", "selftest/golden"], REPOSITORY)
    lines: list[str] = out.splitlines()
    Assertion(code == 0 and lines[0].startswith("[1/5] PASS  selftest/golden/"), f"first line: {lines[:1]!r}")
    Assertion.eq([line.split("]")[0] for line in lines[:5]], [f"[{index}/5" for index in range(1, 6)], "positions")
    Assertion.eq((lines[5], lines[6].startswith("Tests: 5 passed")), ("", True), "summary after the lines")
    code, out, err = run_main(["test", "--filter", "selftest/golden", "-f", "json"], REPOSITORY)
    Assertion(code == 0 and json.loads(out)["summary"]["total"] == 5 and "[1/5]" not in err, "JSON with progress")
    with tempfile.TemporaryDirectory() as directory:
        target: Path = Path(directory) / "report.txt"
        code, out, _ = run_main(["--no-color", "test", "--filter", "selftest/golden", "-o", str(target)], REPOSITORY)
        Assertion(code == 0 and out == "" and target.read_text(encoding="utf-8").startswith("[1/5] PASS"), "text report file")


def JT_test_seed() -> None:
    """
        A seed shuffles the order reproducibly; without one the declared order is kept.

        Returns
        ----------
        None
            Nothing.
    """
    argv: list[str] = ["test", "--filter", "selftest/rules/jccs:epitech/layout_inside_a_function_scope", "-f", "json"]
    declared: list[str] = [item["id"] for item in json.loads(run_main(argv, REPOSITORY)[1])["tests"]]
    first = json.loads(run_main([*argv, "--seed", "7"], REPOSITORY)[1])
    second: list[str] = [item["id"] for item in json.loads(run_main([*argv, "--seed", "7"], REPOSITORY)[1])["tests"]]
    shuffled: list[str] = [item["id"] for item in first["tests"]]
    Assertion(first["seed"] == 7 and shuffled == second and shuffled != declared and sorted(shuffled) == sorted(declared), "seed not reproducible")


def JT_test_failures_and_timeout() -> None:
    """
        Failures, errors and timeouts are reported with their message and output.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[TestCase] = [
        TestCase("selftest/demo/passes", "selftest", plain_call(lambda: None)),
        TestCase("selftest/demo/fails", "selftest", plain_call(_fails)),
        TestCase("selftest/demo/crashes", "selftest", plain_call(_crashes)),
    ]
    if timeout_supported():
        cases.append(TestCase("selftest/demo/sleeps", "selftest", plain_call(_sleeps)))
    results = run_cases(cases, timeout=0.2, working_directory=REPOSITORY)
    statuses: list[str] = [result.status for result in results]
    Assertion(statuses[:3] == [STATUS_PASSED, STATUS_FAILED, STATUS_ERROR], f"statuses {statuses}")
    Assertion(results[1].message == "expected 1, got 2" and "diagnostic output" in results[1].output, "failure details lost")
    Assertion(results[2].message.startswith("KeyError"), "error message lost")
    if timeout_supported():
        Assertion(results[3].status == STATUS_FAILED and "time budget" in results[3].message and results[3].duration < 1.5, "timeout not enforced")
    else:
        Assertion(True, "timeout case skipped: timeouts are not supported on this platform")
    text: str = render_text(results, None, lambda kind, value: value)
    Assertion("FAIL  selftest/demo/fails" in text and "    expected 1, got 2" in text and "      diagnostic output" in text, "text details missing")
    junit = ElementTree.fromstring(render_junit(results).split("\n", 1)[1])
    Assertion(junit.find(".//testcase[@name='fails']/failure") is not None and junit.find(".//testcase[@name='crashes']/error") is not None, "junit statuses wrong")


def _skipped_body() -> None:
    """
        Body of a JarTest test that must never run (its context setup fails).

        Returns
        ----------
        None
            Nothing.
    """
    raise AssertionError("a skipped test ran")


def JT_test_skipped_tests() -> None:
    """
        A JarTest test whose context setup command fails, or that its group marked skipped, is SKIP (not run, not a
        failure): its reason in the text report, `skipped` in the summary, JSON and JUnit, exit 0, and the variables its
        context set are restored.

        Returns
        ----------
        None
            Nothing.
    """
    guarded: Benchmark = Benchmark(_skipped_body)
    guarded.context = Context(env={"JT_SKIP_LEAK": "set"}, command=[("sh -c 'exit 3'", None)])
    marked: Benchmark = Benchmark(_skipped_body)
    marked.skip()
    cases: list[TestCase] = [
        TestCase("jartest/Demo/passes", "jartest", plain_call(lambda: None)),
        TestCase("jartest/Demo/needs_tool", "jartest", jartest_call(guarded)),
        TestCase("jartest/Demo/marked", "jartest", jartest_call(marked)),
    ]
    results = run_cases(cases, working_directory=REPOSITORY)
    Assertion.eq([result.status for result in results], [STATUS_PASSED, STATUS_SKIPPED, STATUS_SKIPPED], "statuses")
    Assertion.eq(results[1].message, "skipped: a setup command of its context failed (sh -c 'exit 3')", "reason")
    Assertion("JT_SKIP_LEAK" not in __import__("os").environ, "context variables leaked after a failed setup")
    text: str = render_text(results, None, lambda kind, value: value)
    Assertion("SKIP  jartest/Demo/needs_tool" in text and "SKIP jartest/Demo/marked\n    skipped by its group" in text, f"text: {text}")
    Assertion("Tests: 1 passed, 0 failed, 0 errors, 2 skipped (3 total)" in text, "summary line")
    document = json.loads(render_json(results, None))
    Assertion.eq((document["schema_version"], document["summary"]["skipped"], document["tests"][1]["status"]), (2, 2, "skipped"), "json")
    junit = ElementTree.fromstring(render_junit(results).split("\n", 1)[1])
    Assertion(junit.get("skipped") == "2" and junit.find(".//testcase[@name='needs_tool']/skipped") is not None, "junit skipped")
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, REPOSITORY)
    options: TestOptions = TestOptions(None, SelfTestFormat.TEXT, None, None, None, False)
    Assertion.eq(run_test_cases(cases[1:], options, services, no_color=True), ExitCode.OK, "skipped tests fail the run")


def JT_test_unavailable_suite() -> None:
    """
        Without tests/ (a release install), the JarTest suite is reported unavailable.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cases, reason = jartest_cases(Path(directory))
        Assertion(cases == [] and reason is not None and "not part of this installation" in reason, "missing suite not detected")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `test` subcommand.
JTT_JCCS_APPLICATION_Test: JarTest = JarTest()
JTT_JCCS_APPLICATION_Test.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Test.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Test))
