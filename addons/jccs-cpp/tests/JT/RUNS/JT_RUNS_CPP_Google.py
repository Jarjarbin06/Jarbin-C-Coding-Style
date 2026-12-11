from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_cpp.addon import ADDON
from jccs_cpp.unit import CppUnit

from ..helpers import (TIMED_RUNS, TYPICAL_RUN_BUDGET, assert_safe_fix_run, best_time, corpus, findings, internal_errors,
                       preset_config, suite_exit_code, typical_project)


# A small C++ project close to the Google style, with the usual slips: `#pragma once`, `using namespace std`, an
# implicit constructor, a 4-space body, a snake_case function, a C-style cast and no comments.
PROJECT: dict[str, str] = {
    "include/shapes.h": "#pragma once\n#include <vector>\n\nnamespace geometry {\n\nclass Shape {\n public:\n"
                        "  virtual ~Shape() = default;\n  virtual double Area() const = 0;\n};\n\n"
                        "class Circle : public Shape {\n public:\n  Circle(double radius);\n"
                        "  double Area() const override;\n\n private:\n  double radius_;\n};\n\n}  // namespace geometry\n",
    "src/shapes.cc": "#include \"shapes.h\"\n\nusing namespace std;\n\nnamespace geometry {\n\n"
                     "Circle::Circle(double radius) : radius_(radius) {}\n\ndouble Circle::Area() const\n{\n"
                     "    return 3.14159 * radius_ * radius_;\n}\n\nint compute_total(int a,int b) {\n"
                     "  int result = (int)a + b;\n  return result;\n}\n\n}  // namespace geometry\n",
}

# Review item of the `google` set asked once per file (heuristic question, never counted by `fail_on`).
REVIEW_PER_FILE: tuple[str, ...] = ("CPPGOOGLE-D8",)

# Findings of PROJECT with the `cpp:google` preset, review items of REVIEW_PER_FILE excluded.
EXPECTED: list[tuple[str, int, str]] = sorted([
    ("include/shapes.h", 1, "CPPGOOGLE-D3"), ("include/shapes.h", 1, "CPPGOOGLE-H1"),
    ("include/shapes.h", 6, "CPPGOOGLE-D5"), ("include/shapes.h", 9, "CPPGOOGLE-D4"),
    ("include/shapes.h", 12, "CPPGOOGLE-C8"), ("include/shapes.h", 12, "CPPGOOGLE-D5"),
    ("include/shapes.h", 14, "CPPGOOGLE-C1"), ("include/shapes.h", 14, "CPPGOOGLE-D4"),
    ("src/shapes.cc", 1, "CPPGOOGLE-D3"), ("src/shapes.cc", 3, "CPPGOOGLE-S1"),
    ("src/shapes.cc", 10, "CPPGOOGLE-L5"), ("src/shapes.cc", 11, "CPPGOOGLE-L4"),
    ("src/shapes.cc", 14, "CPPGOOGLE-L12"), ("src/shapes.cc", 14, "CPPGOOGLE-N5"),
    ("src/shapes.cc", 15, "CPPGOOGLE-X3"),
])


def JT_google_project_findings() -> None:
    """
        The `cpp:google` preset on a realistic project reports the expected findings, every code is `CPPGOOGLE-`, and
        the minor findings and above fail the run (exit code 84).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(PROJECT, preset_config("google"), addons=(ADDON,))
    found: list[tuple[str, int, str]] = findings(result)
    Assertion.eq([item for item in found if item[2] not in REVIEW_PER_FILE], EXPECTED, "findings")
    Assertion.eq(sorted({item for item in found if item[2] in REVIEW_PER_FILE}),
                 sorted((path, 1, code) for path in PROJECT for code in REVIEW_PER_FILE), "review items, once per file")
    Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, "exit code")
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")


def JT_google_fix_run() -> None:
    """
        `jccs check --fix` with the `cpp:google` preset fixes the brace, the indentation and the comma spacing of
        PROJECT, keeps the program, is idempotent, and the fixed findings are gone.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: dict[str, str] = assert_safe_fix_run(PROJECT, preset_config("google"), "google")
    Assertion.eq(fixed["include/shapes.h"], PROJECT["include/shapes.h"], "header unchanged")
    Assertion.eq(fixed["src/shapes.cc"], PROJECT["src/shapes.cc"].replace("const\n{\n    return", "const {\n  return")
                 .replace("int a,int b", "int a, int b"), "source fixed")
    codes: set[str] = {item[2] for item in findings(run_check(fixed, preset_config("google"), addons=(ADDON,)))}
    Assertion.eq(codes & {"CPPGOOGLE-L4", "CPPGOOGLE-L5", "CPPGOOGLE-L12"}, set(), "fixed findings gone")


def JT_google_corpus_robustness() -> None:
    """
        The whole valid corpus checked with the `cpp:google` preset: every file is C++, no analysis, syntax or internal error (a check that crashed).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {f"src/{name}": content for name, content in corpus().items()}
    result: CheckResult = run_check(files, preset_config("google"), addons=(ADDON,))
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion(all(isinstance(result.report.project.language_unit(path), CppUnit) for path in files), "every file is C++")


def JT_google_performance() -> None:
    """
        A whole cold run of the `cpp:google` preset on the typical project (about 10k LOC) stays under its budget (best of
        TIMED_RUNS runs: a loaded machine retries, a real slowdown fails every run).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = typical_project()
    elapsed, result = best_time(lambda: run_check(files, preset_config("google"), addons=(ADDON,)), TYPICAL_RUN_BUDGET)
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion(elapsed < TYPICAL_RUN_BUDGET, f"google run of {len(files)} files in {elapsed:.2f} s, best of {TIMED_RUNS} runs (budget {TYPICAL_RUN_BUDGET} s)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Runs of the `google` ruleset (plan 24, section 13.1): expected findings, safe fixes, corpus, performance.
JTT_CPP_RUNS_Google: JarTest = JarTest()
JTT_CPP_RUNS_Google.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS_Google.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS_Google))
