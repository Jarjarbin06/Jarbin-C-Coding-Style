import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Benchmark, JarTest

from jccs_api.analysis import SourceFile, build_source_file
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit


# Exit code when every test passed (same value as JarTest.run).
EXIT_SUCCESS: int = 0

# Exit code when at least one assertion failed (same value as JarTest.run).
EXIT_FAILURE: int = 1

# Exit code when at least one test raised an unexpected error (same value as JarTest.run).
EXIT_CRITICAL: int = 84


def suite_exit_code(jartest: JarTest) -> int:
    """
        Exit code of a test group and of all its sub-groups (JarTest.run only looks at the tests of the group it is
        called on, so failures inside fetched sub-groups would otherwise exit with 0).

        Parameters
        ----------
        jartest : JarTest
            Test group, already run.

        Returns
        ----------
        int
            EXIT_CRITICAL if a test raised, else EXIT_FAILURE if an assertion failed, else EXIT_SUCCESS.
    """
    worst: int = EXIT_SUCCESS
    benchmark: Benchmark
    for benchmark in jartest.get_tests().values():
        if benchmark.skipped:
            continue
        if benchmark.error is not None:
            return EXIT_CRITICAL
        if any(not result.passed for result in benchmark.assertion or []):
            worst = EXIT_FAILURE
    for child in jartest.jartests.values():
        code: int = suite_exit_code(child)
        if code == EXIT_CRITICAL:
            return EXIT_CRITICAL
        worst = max(worst, code)
    return worst


# Folder of the committed corpus of valid C++ files (C++11 to C++23).
VALID_CORPUS: Path = Path(__file__).resolve().parent / "CORPUS" / "valid"


def source(text: str | bytes, path: str = "sample.cpp") -> SourceFile:
    """
        Source file of a text, with the kind the C++ addon gives its extension.

        Parameters
        ----------
        text : str | bytes
            Content.
        path : str
            Relative path (`*.cpp` is `cpp:source`, any other one `cpp:header`).

        Returns
        ----------
        SourceFile
            The file.
    """
    raw: bytes = text.encode("utf-8") if isinstance(text, str) else text
    kind: str = "cpp:source" if path.endswith((".cpp", ".cc", ".cxx", ".c++")) else "cpp:header"
    return build_source_file(path, raw, kind=kind, language="cpp")


def analyse(text: str | bytes, path: str = "sample.cpp", standard: int | None = None) -> CppUnit:
    """
        Analyse one text alone (its own names as hints).

        Parameters
        ----------
        text : str | bytes
            Content.
        path : str
            Relative path.
        standard : int | None
            `[addon:cpp] standard` (None: the default).

        Returns
        ----------
        CppUnit
            The unit.
    """
    frontend: CppFrontend = CppFrontend()
    if standard is not None:
        frontend = frontend.with_settings({"standard": str(standard)})
    file: SourceFile = source(text, path)
    return frontend.analyse(file, frontend.hints((file,), {}))


def corpus() -> dict[str, bytes]:
    """
        The committed corpus of valid C++ files.

        Returns
        ----------
        dict[str, bytes]
            Content by file name.
    """
    return {path.name: path.read_bytes() for path in sorted(VALID_CORPUS.iterdir()) if path.is_file()}


def kinds(unit: CppUnit, *wanted: str) -> list[CppNode]:
    """
        Nodes of some kinds of a unit, in source order.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        *wanted : str
            Kinds kept.

        Returns
        ----------
        list[CppNode]
            The nodes.
    """
    return [node for node in unit.tree.walk() if node.kind in wanted]


# Folder of the presets of the addon.
PRESETS: Path = Path(__file__).resolve().parents[2] / "jccs_cpp" / "presets"

# Lines of code of the typical project of plan 24 section 13.3 (about 50 files, about 10k LOC, cold).
TYPICAL_LINES: int = 10000

# Budget of a whole cold `jccs check` run of the typical project, rules included, in seconds (plan 24 section 13.3).
TYPICAL_RUN_BUDGET: float = 3.0


def preset_config(name: str) -> str:
    """
        Configuration sections of a preset of the addon (every section but `[preset]`), as `.jccs.ini` text.

        Parameters
        ----------
        name : str
            Preset name without the addon (`core`).

        Returns
        ----------
        str
            The configuration.
    """
    text: str = (PRESETS / f"{name}.ini").read_text(encoding="utf-8")
    return text[text.index("\n[", text.index("[preset]") + 1) + 1:]


def findings(result: Any) -> list[tuple[str, int, str]]:
    """
        Findings of a run that come from rules of the addon, sorted.

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[tuple[str, int, str]]
            Path, line and code of each finding.
    """
    return sorted((diagnostic.location.path, diagnostic.location.line, diagnostic.code) for diagnostic in result.diagnostics
                  if diagnostic.code and not diagnostic.rule_id.startswith("jccs/"))


# Rule ids of the error diagnostics of JCCS itself: a frontend that raised, an unparsed region, a check that crashed.
INTERNAL_ERROR_RULES: frozenset[str] = frozenset({"jccs/analysis-error", "jccs/syntax-error", "jccs/internal-error"})


def internal_errors(result: Any) -> list[str]:
    """
        Error diagnostics of JCCS itself in a run: a frontend that raised (`jccs/analysis-error`), unparsed regions
        (`jccs/syntax-error`) and checks that crashed (`jccs/internal-error`).

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[str]
            Rule id and path of each one.
    """
    return [f"{diagnostic.rule_id} {diagnostic.location.path}" for diagnostic in result.diagnostics if diagnostic.rule_id in INTERNAL_ERROR_RULES]


def typical_project(lines: int = TYPICAL_LINES) -> dict[str, bytes]:
    """
        Project made of copies of the valid corpus, about `lines` lines in about 50 files per 10k lines.

        Parameters
        ----------
        lines : int
            Lines wanted.

        Returns
        ----------
        dict[str, bytes]
            Content by relative path.
    """
    contents: list[tuple[str, bytes]] = sorted(corpus().items())
    files: dict[str, bytes] = {}
    total: int = 0
    while total < lines:
        name, content = contents[len(files) % len(contents)]
        files[f"module{len(files) // 50}/{len(files)}_{name}"] = content
        total += content.count(b"\n")
    return files


def assert_safe_fix_run(files: dict[str, str], config: str, label: str) -> dict[str, str]:
    """
        Run `jccs check --fix` on a project and assert the safe-fix contract of plan 24 section 5.8: the run converges,
        every changed file is the same program for the verifier, and a second run applies nothing (idempotence).

        Parameters
        ----------
        files : dict[str, str]
            Content by relative path.
        config : str
            Content of `.JCCS/.jccs.ini`.
        label : str
            Prefix of the assertion messages.

        Returns
        ----------
        dict[str, str]
            The fixed files.
    """
    from jarbin_toolkit_jartest import Assertion
    from jccs_api.testing import run_fix
    from jccs_cpp.addon import ADDON
    from jccs_cpp.verifier import CppVerifier
    first = run_fix(files, config, addons=(ADDON,))
    fixed: dict[str, str] = dict(first.files)
    Assertion(first.converged, f"{label}: converged")
    for path, before in files.items():
        if fixed[path] != before:
            reason: str | None = CppVerifier().same_program(analyse(before, path), analyse(fixed[path], path))
            Assertion.eq(reason, None, f"{label}: {path} is the same program")
    second = run_fix(fixed, config, addons=(ADDON,))
    Assertion.eq((len(second.applied), dict(second.files)), (0, fixed), f"{label}: a second run changes nothing")
    return fixed


# Runs of a timed test at most: a run over its budget is measured again, so that one slow run of a loaded machine
# does not fail it while a real slowdown, slow on every run, still does.
TIMED_RUNS: int = 3


def best_time(call: Callable[[], Any], budget: float, runs: int = TIMED_RUNS) -> tuple[float, Any]:
    """
        Shortest wall time of a call over up to `runs` runs, stopping at the first run under the budget.

        Parameters
        ----------
        call : Callable[[], Any]
            The work to time (each run must start cold: build every object inside the call).
        budget : float
            Budget in seconds.
        runs : int
            Runs at most.

        Returns
        ----------
        tuple[float, Any]
            The shortest time, in seconds, and the result of the last run.
    """
    best: float = float("inf")
    result: Any = None
    for _ in range(runs):
        start: float = time.perf_counter()
        result = call()
        best = min(best, time.perf_counter() - start)
        if best < budget:
            break
    return best, result
