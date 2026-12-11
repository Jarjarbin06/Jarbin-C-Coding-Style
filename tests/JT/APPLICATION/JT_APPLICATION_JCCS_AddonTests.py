import io
import json
import re
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.discovery import AddonCandidate
from sources.addons.testing import fixture_addons
from sources.application import main
from sources.constants import CONFIG_FILE_NAME, GLOBAL_CONFIG_FILE_NAME
from sources.enums import ExitCode
from sources.services import Services
from tests.JT.ADDONS.sandbox import AddonSandbox, addon_sandbox
from tests.JT.helpers import suite_exit_code


# IDs of the tests `jccs addons --test` runs for the official sample addon, in order.
SAMPLE_TEST_IDS: list[str] = [
    "addons/sample/manifest",
    "addons/sample/rules/sample/layout/line_length/good_1",
    "addons/sample/rules/sample/layout/line_length/bad_1",
    "addons/sample/rules/sample/naming/file_names/good_1",
    "addons/sample/rules/sample/naming/file_names/bad_1",
    "addons/sample/rules/sample/style/keyword_case/good_1",
    "addons/sample/rules/sample/style/keyword_case/bad_1",
    "addons/sample/rules/sample/style/no_semicolon/good_1",
    "addons/sample/rules/sample/style/no_semicolon/bad_1",
    "addons/sample/rules/strict/layout/statement_count/good_1",
    "addons/sample/rules/strict/layout/statement_count/bad_1",
    "addons/sample/selftest/tokens-lossless",
    "addons/sample/selftest/settings-error",
]

# A sample file with two keywords in upper case and a line of 56 columns.
DIRTY_SAMPLE: str = "# Greets the world.\nLET name = \"world\"\nPrint name\nprint \"a line that is far too long for the sample style\"\n"

# Progress line of a test in the text report: `[i/N] STATUS  id  (time)`.
PROGRESS_PATTERN: re.Pattern[str] = re.compile(r"^\[\s*\d+/\d+\] (PASS|FAIL|ERROR)\s+(\S+)\s+\(", re.MULTILINE)


def _run(argv: list[str], cwd: Path, candidates: Sequence[AddonCandidate], env: dict[str, str] | None = None) -> tuple[ExitCode, str, str]:
    """
        Run the entry point with injected addon candidates and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.
        env : dict[str, str] | None
            Environment variables (default: none, so no global directory).

        Returns
        ----------
        tuple[ExitCode, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env or {}, cwd, addon_candidates=tuple(candidates)))
    return ExitCode(code), out.getvalue(), err.getvalue()


@contextmanager
def _project(enable: str = "") -> Iterator[tuple[Path, AddonSandbox]]:
    """
        A project (git marker, `.JCCS/.jccs.ini` enabling some addons) and an addon sandbox.

        Parameters
        ----------
        enable : str
            Value of `[addons] enable` ("" writes no configuration).

        Returns
        ----------
        Iterator[tuple[Path, AddonSandbox]]
            The project root and the sandbox.
    """
    with tempfile.TemporaryDirectory(prefix="jt-app-addon-tests-") as directory, addon_sandbox() as sandbox:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        if enable:
            (root / ".JCCS").mkdir()
            (root / ".JCCS" / CONFIG_FILE_NAME).write_text(f"[jccs]\nversion = 3\n\n[addons]\nenable = {enable}\n", encoding="utf-8")
        yield root, sandbox


def _progress(output: str) -> list[tuple[str, str]]:
    """
        (status, id) of every progress line of a text report.

        Parameters
        ----------
        output : str
            The report.

        Returns
        ----------
        list[tuple[str, str]]
            The lines, in order.
    """
    return [(match.group(1), match.group(2)) for match in PROGRESS_PATTERN.finditer(output)]


def JT_addons_test_pass() -> None:
    """
        `jccs addons --test` runs the manifest, every rule example and every self-test case of the sample addon, in
        that order, and exits 0; naming the addon gives the same run.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        for argv in (["addons", "--test"], ["addons", "--test", "sample"]):
            code, out, err = _run(argv, root, fixture_addons("sample"))
            Assertion.eq((code, err), (ExitCode.OK, ""), f"{argv}")
            Assertion.eq(_progress(out), [("PASS", test_id) for test_id in SAMPLE_TEST_IDS], f"{argv} progress")
            Assertion(re.search(rf"^Tests: {len(SAMPLE_TEST_IDS)} passed, 0 failed, 0 errors \({len(SAMPLE_TEST_IDS)} total\) in ", out, re.MULTILINE) is not None, f"summary: {out}")


def JT_addons_test_failing_example() -> None:
    """
        A rule example of the addon that expects the wrong position fails with the missing and unexpected findings;
        the other tests still run; exit 84.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        directory: Path = sandbox.sample_copy({"rulesets/sample/style/keyword_case.ini": (("main.smp:2:1:case", "main.smp:2:2:case"),)})
        code, out, _ = _run(["addons", "--test"], root, sandbox.candidates(directory))
        Assertion.eq(code, ExitCode.FINDINGS, "exit code")
        failed: str = "addons/sample/rules/sample/style/keyword_case/bad_1"
        Assertion.eq(_progress(out), [("FAIL" if test_id == failed else "PASS", test_id) for test_id in SAMPLE_TEST_IDS], "every test ran")
        Assertion(f"FAIL {failed}\n    missing main.smp:2:2:case; unexpected main.smp:2:1:case" in out, f"failure detail: {out}")
        Assertion(f"Tests: {len(SAMPLE_TEST_IDS) - 1} passed, 1 failed, 0 errors ({len(SAMPLE_TEST_IDS)} total)" in out, "summary")


def JT_addons_test_failing_selftest() -> None:
    """
        A self-test case that raises AssertionError fails with its message, one that raises another exception is an
        error; the other tests still run; exit 84.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        directory: Path = sandbox.sample_copy({"selftest.py": (
            ("    tokens = tokenize(SAMPLE_TEXT)\n", "    raise AssertionError(\"the tokenizer is broken on purpose\")\n"),
            ("    validate_settings({\"max_statements\": 3})\n", "    raise RuntimeError(\"boom\")\n"),
        )})
        code, out, _ = _run(["addons", "--test", "sample"], root, sandbox.candidates(directory))
        Assertion.eq(code, ExitCode.FINDINGS, "exit code")
        statuses: dict[str, str] = {test_id: status for status, test_id in _progress(out)}
        Assertion.eq((statuses["addons/sample/selftest/tokens-lossless"], statuses["addons/sample/selftest/settings-error"]), ("FAIL", "ERROR"), "statuses")
        Assertion.eq(sum(1 for status in statuses.values() if status == "PASS"), len(SAMPLE_TEST_IDS) - 2, "the other tests passed")
        Assertion("    the tokenizer is broken on purpose" in out and "    RuntimeError: boom" in out, f"messages: {out}")


def JT_addons_test_broken_manifest() -> None:
    """
        An addon whose manifest cannot be imported gives one failing manifest test, and the other addons are still
        tested.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        broken: Path = sandbox.minimal("broken", extra="title=1")
        candidates: tuple[AddonCandidate, ...] = (*sandbox.candidates(broken), *fixture_addons("sample"))
        code, out, _ = _run(["addons", "--test"], root, candidates)
        Assertion.eq(code, ExitCode.FINDINGS, "exit code")
        progress: list[tuple[str, str]] = _progress(out)
        Assertion.eq(progress[0], ("FAIL", "addons/broken/manifest"), "broken manifest")
        Assertion.eq(progress[1:], [("PASS", test_id) for test_id in SAMPLE_TEST_IDS], "sample still tested")


def JT_addons_test_filter() -> None:
    """
        `--filter` takes a glob or a group; a filter that matches nothing is a usage error (exit 2).

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
        code, out, _ = _run(["addons", "--test", "--filter", "addons/sample/selftest/*"], root, candidates)
        Assertion.eq((code, [test_id for _, test_id in _progress(out)]), (ExitCode.OK, SAMPLE_TEST_IDS[-2:]), "glob")
        code, out, _ = _run(["addons", "--test", "--filter", "addons/sample/rules/strict"], root, candidates)
        Assertion.eq((code, [test_id for _, test_id in _progress(out)]), (ExitCode.OK, SAMPLE_TEST_IDS[9:11]), "group")
        Assertion.eq(_run(["addons", "--test", "--filter", "nothing*"], root, candidates),
                     (ExitCode.USAGE, "", "jccs: error: No test matches 'nothing*'.\nhint: List the tests with: jccs addons --test --list\n"), "no match")


def JT_addons_test_list_and_json() -> None:
    """
        `--list` lists the test IDs without running them (text or JSON); `--json` and `-f json` give the JSON report;
        `-f junit -o <file>` writes JUnit and prints the summary on stderr.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
        Assertion.eq(_run(["addons", "--test", "--list"], root, candidates), (ExitCode.OK, "\n".join(SAMPLE_TEST_IDS) + "\n", ""), "text list")
        code, out, _ = _run(["addons", "--test", "--list", "--json"], root, candidates)
        listed: Any = json.loads(out)
        Assertion.eq((code, listed["tests"]), (ExitCode.OK, SAMPLE_TEST_IDS), "json list")
        for argv in (["addons", "--test", "--json"], ["addons", "--test", "-f", "json", "--seed", "3"]):
            code, out, err = _run(argv, root, candidates)
            report: Any = json.loads(out)
            Assertion.eq((code, err, report["summary"]["total"], report["summary"]["passed"]), (ExitCode.OK, "", len(SAMPLE_TEST_IDS), len(SAMPLE_TEST_IDS)), f"{argv}")
            Assertion.eq(sorted(item["id"] for item in report["tests"]), sorted(SAMPLE_TEST_IDS), f"{argv} ids")
            Assertion.eq({item["suite"] for item in report["tests"]}, {"addons"}, f"{argv} suite")
        code, out, err = _run(["addons", "--test", "-f", "junit", "-o", "report.xml"], root, candidates)
        Assertion.eq((code, out), (ExitCode.OK, ""), "junit run")
        Assertion(err.startswith(f"jccs: Tests: {len(SAMPLE_TEST_IDS)} passed, 0 failed, 0 errors ({len(SAMPLE_TEST_IDS)} total)"), f"summary on stderr: {err}")
        Assertion("<testcase" in (root / "report.xml").read_text(encoding="utf-8"), "junit file")


def JT_addons_test_refusals() -> None:
    """
        `--test` refuses disabled addons (`--no-addons`, JCCS_DISABLE_ADDONS), an addon that is not installed, test
        flags without `--test`, `--list` with `--seed` and `--json` with `-f` (exit 2); addons disabled on this machine
        are skipped with a notice; without addon there is nothing to test (exit 0).

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
        hint: str = "hint: Run it without --no-addons and with JCCS_DISABLE_ADDONS unset.\n"
        Assertion.eq(_run(["addons", "--test", "--no-addons"], root, candidates),
                     (ExitCode.USAGE, "", "jccs: error: --test imports addons, but addons are disabled for this run (--no-addons).\n" + hint), "--no-addons")
        Assertion.eq(_run(["addons", "--test"], root, candidates, {"JCCS_DISABLE_ADDONS": "1"}),
                     (ExitCode.USAGE, "", "jccs: error: --test imports addons, but addons are disabled for this run (JCCS_DISABLE_ADDONS).\n" + hint), "variable")
        code, _, err = _run(["addons", "--test", "nope"], root, candidates)
        Assertion.eq((code, err.splitlines()[0]), (ExitCode.USAGE, "jccs: error: The addon 'nope' is not installed (installed addons: sample)."), "unknown addon")
        for argv, message in ((["addons", "--filter", "x"], "jccs: error: Flag '--filter' requires '--test'."),
                              (["addons", "--test", "--list", "--seed", "1"], "jccs: error: Flags '--seed', '--list' cannot be used together."),
                              (["addons", "--test", "--json", "-f", "json"], "jccs: error: Flags '-f', '--json' cannot be used together."),
                              (["addons", "--show", "sample", "--test"], "jccs: error: Flags '--show', '--test' cannot be used together.")):
            code, _, err = _run(argv, root, candidates)
            Assertion.eq((code, err.splitlines()[0]), (ExitCode.USAGE, message), f"{argv}")
        home: Path = root / "global"
        home.mkdir()
        (home / GLOBAL_CONFIG_FILE_NAME).write_text("[addons]\ndisable = sample\n", encoding="utf-8")
        Assertion.eq(_run(["addons", "--test"], root, candidates, {"JCCS_GLOBAL_DIR": str(home)}),
                     (ExitCode.OK, "No addon to test: every installed addon is disabled on this machine ([addons] disable of the global config).\n",
                      "jccs: notice: addon sample skipped: disabled by [addons] disable of the global config\n"), "machine disable")
        Assertion.eq(_run(["addons", "--test"], root, ()), (ExitCode.OK, "Addons (jccs.addons entry points): none installed, nothing to test.\n", ""), "none installed")


def JT_check_sample_project() -> None:
    """
        `jccs check` on a project enabling the sample addon reports its rules on `*.smp` files (exit 84), and
        `check --fix` fixes the keywords with the addon fixer, leaving the long line.

        Returns
        ----------
        None
            Nothing.
    """
    with _project("sample") as (root, _):
        (root / "hello.smp").write_text(DIRTY_SAMPLE, encoding="utf-8")
        candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
        code, out, _ = _run(["check", "--no-cache", "--no-color"], root, candidates)
        Assertion.eq(code, ExitCode.FINDINGS, "exit code")
        for line in ("hello.smp:2:1: minor [SMP-S1] keyword 'LET' must be written 'let'", "hello.smp:3:1: minor [SMP-S1] keyword 'Print' must be written 'print'",
                     "hello.smp:4:41: minor [SMP-L1] line is 56 columns long (max 40)", "Addons: sample 0.1.0"):
            Assertion(line in out, f"{line!r} not in {out}")
        code, out, _ = _run(["check", "--no-cache", "--no-color", "--fix"], root, candidates)
        Assertion.eq((code, "Fixed: 2 fix(es) in 1 file(s)" in out), (ExitCode.FINDINGS, True), f"fix run: {out}")
        Assertion.eq((root / "hello.smp").read_text(encoding="utf-8"), DIRTY_SAMPLE.replace("LET", "let").replace("Print", "print"), "fixed file")



def JT_addons_show_project_files_and_validator() -> None:
    """
        `addons --show` prints the project files of the languages and whether the manifest names `validate_settings`
        (text and `--json`): the python addon reads `pyproject.toml`, the sample addon validates `[addon:sample]`.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        candidates: tuple[AddonCandidate, ...] = fixture_addons("python", "sample")
        code, out, err = _run(["addons", "--show", "python", "--no-color"], root, candidates)
        Assertion.eq((code, err), (ExitCode.OK, ""), "python exit code")
        Assertion("  project_files python: pyproject.toml" in out.splitlines(), f"python project files: {out}")
        code, out, _ = _run(["addons", "--show", "sample", "--no-color"], root, candidates)
        lines: list[str] = out.splitlines()
        Assertion("  project_files -" in lines and "  validation    validate_settings, unchecked (run jccs addons --check)" in lines, f"sample: {out}")
        python: dict[str, Any] = json.loads(_run(["addons", "--show", "python", "--json"], root, candidates)[1])["addons"][0]["details"]
        sample: dict[str, Any] = json.loads(_run(["addons", "--show", "sample", "--json"], root, candidates)[1])["addons"][0]["details"]
        Assertion.eq([language["project_files"] for language in python["languages"]], [["pyproject.toml"]], "python json project files")
        Assertion.eq((sample["languages"][0]["project_files"], sample["validate_settings"]), ([], True), "sample json")


def JT_check_unsafe_fixes() -> None:
    """
        An unsafe fix of the python addon (`python:split_imports`) is never applied by `--fix` alone; with
        `--unsafe-fixes` it is applied, verified, journaled and counted apart in the text and JSON reports.

        Returns
        ----------
        None
            Nothing.
    """
    with _project("python") as (root, _):
        source: str = '"""Module."""\nimport os, sys\n\nprint(os.sep, sys.argv)\n'
        (root / "mod.py").write_text(source, encoding="utf-8")
        candidates: tuple[AddonCandidate, ...] = fixture_addons("python")
        code, out, _ = _run(["check", "--no-cache", "--no-color", "--fix"], root, candidates)
        Assertion.eq((code, "Fixed: 0 fix(es) in 0 file(s)" in out), (ExitCode.FINDINGS, True), f"--fix alone: {out}")
        Assertion.eq((root / "mod.py").read_text(encoding="utf-8"), source, "--fix alone applied an unsafe fix")
        code, out, _ = _run(["check", "--no-cache", "--no-color", "--fix", "--unsafe-fixes", "--diff"], root, candidates)
        Assertion.eq((code, "+import os\n+import sys" in out), (ExitCode.FINDINGS, True), f"--diff: {out}")
        Assertion.eq((root / "mod.py").read_text(encoding="utf-8"), source, "--diff wrote the file")
        code, out, _ = _run(["check", "--no-cache", "--no-log", "-f", "json", "--fix", "--unsafe-fixes"], root, candidates)
        report: dict[str, Any] = json.loads(out)
        Assertion.eq((code, report["summary"]["fixed"], report["summary"]["fixed_unsafe"]), (ExitCode.OK, 1, 1), f"json: {report['summary']}")
        Assertion.eq([(fix["kind"], fix["applicability"]) for fix in report["fixes"]], [("split_imports", "unsafe")], "fix records")
        Assertion.eq((root / "mod.py").read_text(encoding="utf-8"), source.replace("import os, sys", "import os\nimport sys"), "fixed file")
        Assertion(any((root / ".JCCS" / "fix-journal").iterdir()), "no journal")
        code, out, _ = _run(["check", "--no-cache", "--no-color", "--rollback", "latest"], root, candidates)
        Assertion.eq((code, (root / "mod.py").read_text(encoding="utf-8")), (ExitCode.OK, source), f"rollback: {out}")


def JT_explain_addon_error() -> None:
    """
        `jccs explain sample:E0001` explains the error class of the sample addon (docstring and advice), enabled or
        only installed (plan 18, section 11.3); an unknown code of the addon and `--no-addons` give exit 2; an addon rule
        links to the `docs_url` template of the manifest.

        Returns
        ----------
        None
            Nothing.
    """
    candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
    for enable in ("sample", ""):
        with _project(enable) as (root, _):
            code, out, err = _run(["explain", "sample:E0001", "--no-color"], root, candidates)
            Assertion.eq((code, err), (ExitCode.OK, ""), f"exit code ({enable or 'installed only'})")
            Assertion(out.startswith("sample:E0001  The `[addon:sample]` section of `.jccs.ini` holds a value"), f"title: {out}")
            Assertion("Set max_statements in [addon:sample] to a whole number of 1 or more." in out and "(ConfigError)" not in out, f"advice: {out}")
            code, out, _ = _run(["explain", "sample:E0001", "--json"], root, candidates)
            Assertion.eq((code, json.loads(out)["matched_by"]), (ExitCode.OK, "addon_error"), "json")
    with _project("sample") as (root, _):
        Assertion.eq(_run(["explain", "sample:E9999"], root, candidates)[0], ExitCode.USAGE, "unknown code of the addon")
        Assertion.eq(_run(["--no-addons", "explain", "sample:E0001"], root, candidates)[0], ExitCode.USAGE, "--no-addons")
        code, out, _ = _run(["explain", "SMP-S1", "--no-color"], root, candidates)
        Assertion(code == ExitCode.OK and "addons/jccs-sample/README.md#style" in out, f"rule link from the docs_url of the manifest: {out}")


def JT_init_addon_preset_rulesets() -> None:
    """
        `jccs init --preset sample:strict` writes the `[rulesets]` key of the addon language the preset sets, and the
        next check uses that set.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        candidates: tuple[AddonCandidate, ...] = fixture_addons("sample")
        code, _, err = _run(["init", "--preset", "sample:strict", "--yes"], root, candidates)
        Assertion.eq((code, err), (ExitCode.OK, ""), "init")
        text: str = (root / ".JCCS" / CONFIG_FILE_NAME).read_text(encoding="utf-8")
        rulesets: str = text[text.index("[rulesets]"):text.index("[addons]")]
        Assertion("\nsample = strict\n" in rulesets, f"[rulesets]: {rulesets}")
        (root / "hello.smp").write_text("let x = 1\n", encoding="utf-8")
        code, out, _ = _run(["check", "--no-cache", "--no-color"], root, candidates)
        Assertion("Rulesets: sample=strict" in out, f"check: {out}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs addons --test` and of `check` with the official sample addon (plan 18, sections 12.1 and 12.3).
JTT_JCCS_APPLICATION_AddonTests: JarTest = JarTest()
JTT_JCCS_APPLICATION_AddonTests.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_AddonTests.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_AddonTests))
