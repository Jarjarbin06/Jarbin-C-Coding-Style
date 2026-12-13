from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, FixResult, run_check, run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.unit import CppUnit

from ..helpers import (TIMED_RUNS, TYPICAL_RUN_BUDGET, assert_safe_fix_run, best_time, corpus, findings, internal_errors,
                       preset_config, suite_exit_code, typical_project)


# A small C++ project written without the Core Guidelines: raw memory, naked new, C-style casts, magic numbers.
PROJECT: dict[str, str] = {
    "include/shapes.hpp": "#pragma once\n#include <vector>\n\nclass Shape {\npublic:\n    virtual ~Shape() = default;\n"
                          "    virtual double area() const = 0;\n};\n\nclass Circle : public Shape {\npublic:\n"
                          "    Circle(double radius);\n    double area() const;\nprivate:\n    double radius_;\n};\n\n"
                          "void draw_all(std::vector<Shape*> shapes);\n",
    "src/shapes.cpp": "#include \"shapes.hpp\"\n#include <cstdlib>\n\nCircle::Circle(double radius) : radius_(radius) {}\n\n"
                      "double Circle::area() const\n{\n    return 3.14159 * radius_ * radius_;\n}\n\n"
                      "void draw_all(std::vector<Shape*> shapes)\n{\n    int* buffer = (int*)malloc(sizeof(int) * 16);\n"
                      "    for (int i = 0; i < 16; ++i)\n        buffer[i] = 0;\n    free(buffer);\n"
                      "    Shape* s = new Circle(2.0);\n    delete s;\n    if (shapes.size() == 0) return;\n}\n",
    "src/main.cpp": "#include \"shapes.hpp\"\n\nint main()\n{\n    std::vector<Shape*> shapes;\n    draw_all(shapes);\n"
                    "    return 0;\n}\n",
}

# Review items of the `core` set asked once per file (heuristic questions, never counted by `fail_on`).
REVIEW_PER_FILE: tuple[str, ...] = ("CPPCORE-NL1", "CPPCORE-NL2", "CPPCORE-NL3", "CPPCORE-NL7")

# Findings of PROJECT with the `cpp:core` preset, review items of REVIEW_PER_FILE excluded.
EXPECTED: list[tuple[str, int, str]] = sorted([
    ("include/shapes.hpp", 1, "CPPCORE-SF8"),
    ("include/shapes.hpp", 4, "CPPCORE-C2"), ("include/shapes.hpp", 4, "CPPCORE-C4"),
    ("include/shapes.hpp", 4, "CPPCORE-C9"), ("include/shapes.hpp", 4, "CPPCORE-C21"),
    ("include/shapes.hpp", 10, "CPPCORE-C2"), ("include/shapes.hpp", 10, "CPPCORE-C4"),
    ("include/shapes.hpp", 10, "CPPCORE-C9"),
    ("include/shapes.hpp", 12, "CPPCORE-C46"), ("include/shapes.hpp", 13, "CPPCORE-C128"),
    ("src/main.cpp", 1, "CPPCORE-SF12"), ("src/shapes.cpp", 1, "CPPCORE-SF12"),
    ("src/shapes.cpp", 8, "CPPCORE-ES45"), ("src/shapes.cpp", 11, "CPPCORE-F16"),
    ("src/shapes.cpp", 13, "CPPCORE-ES45"), ("src/shapes.cpp", 13, "CPPCORE-ES49"), ("src/shapes.cpp", 13, "CPPCORE-R10"),
    ("src/shapes.cpp", 14, "CPPCORE-ES45"), ("src/shapes.cpp", 16, "CPPCORE-R10"),
    ("src/shapes.cpp", 17, "CPPCORE-ES45"), ("src/shapes.cpp", 17, "CPPCORE-ES60"), ("src/shapes.cpp", 18, "CPPCORE-ES60"),
])

# A file the safe fixers of the `core` set rewrite: inconsistent indentation, `(void)` and `NULL`.
FIXABLE: dict[str, str] = {
    "src/util.cpp": "int twice(int value)\n{\n  return value * 2;\n}\n\nint* none(void)\n{\n    int* p = NULL;\n"
                    "      return p;\n}\n",
}


def JT_core_project_findings() -> None:
    """
        The `cpp:core` preset on a realistic project reports the expected findings, every code is `CPPCORE-`, and the
        major findings fail the run (exit code 84).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(PROJECT, preset_config("core"), addons=(ADDON,))
    found: list[tuple[str, int, str]] = findings(result)
    Assertion.eq([item for item in found if item[2] not in REVIEW_PER_FILE], EXPECTED, "findings")
    Assertion.eq(sorted({item for item in found if item[2] in REVIEW_PER_FILE}),
                 sorted((path, 1, code) for path in PROJECT for code in REVIEW_PER_FILE), "review items, once per file")
    Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, "exit code")
    Assertion.eq(result.outcome.counted, 4, "counted: the major findings only (SF8, R10 twice, C21)")
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")


def JT_core_aliases_and_codes() -> None:
    """
        A guideline ID selects the rule it is an alias of, and the new code selects the same rule.

        Returns
        ----------
        None
            Nothing.
    """
    for selector in ("R.10", "CPPCORE-R10"):
        result: CheckResult = run_check(PROJECT, preset_config("core"), addons=(ADDON,), only=(selector,))
        Assertion.eq(findings(result), [("src/shapes.cpp", 13, "CPPCORE-R10"), ("src/shapes.cpp", 16, "CPPCORE-R10")], selector)


def JT_core_fix_run() -> None:
    """
        `jccs check --fix` with the `cpp:core` preset applies the safe fixes, keeps the program, and is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: dict[str, str] = assert_safe_fix_run(FIXABLE, preset_config("core"), "core")
    Assertion(fixed["src/util.cpp"] != FIXABLE["src/util.cpp"], "something was fixed")
    Assertion.eq(assert_safe_fix_run(PROJECT, preset_config("core"), "core project"), PROJECT, "PROJECT has no safe fix")

# Alternative operator tokens in conditions next to an unsafe fix (`(void)`): a batch of safe and unsafe fixes.
ALTERNATIVE_TOKENS: dict[str, str] = {
    "src/alt.cpp": "int g(int a, int b)\n{\n    if (a and b) b = 2;\n    while (a not_eq b and a bitand b) b = a xor b;\n"
                   "    return b;\n}\n\nint h(void)\n{\n    return 0;\n}\n",
}


def JT_core_alternative_tokens_unsafe_fix() -> None:
    """
        `jccs check --fix --unsafe-fixes` with the `cpp:core` preset on conditions written with alternative tokens:
        no false NL18 or ES12 finding, the `(void)` fix applies, `a and b` is never glued into `aand b`, and a second
        run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    check: CheckResult = run_check(ALTERNATIVE_TOKENS, preset_config("core"), addons=(ADDON,))
    Assertion.eq([item for item in findings(check) if item[2] in ("CPPCORE-NL18", "CPPCORE-ES12")], [], "no declarator or shadowing finding")
    result: FixResult = run_fix(ALTERNATIVE_TOKENS, preset_config("core"), (ADDON,), unsafe=True)
    expected: str = ALTERNATIVE_TOKENS["src/alt.cpp"].replace("h(void)", "h()")
    Assertion.eq(result.files["src/alt.cpp"], expected, "only (void) is fixed")
    again: FixResult = run_fix({"src/alt.cpp": expected}, preset_config("core"), (ADDON,), unsafe=True)
    Assertion.eq(again.files["src/alt.cpp"], expected, "idempotent")


def JT_core_corpus_robustness() -> None:
    """
        The whole valid corpus checked with the `cpp:core` preset: every file is C++, no analysis, syntax or internal error (a check that crashed).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {f"src/{name}": content for name, content in corpus().items()}
    result: CheckResult = run_check(files, preset_config("core"), addons=(ADDON,))
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion(all(isinstance(result.report.project.language_unit(path), CppUnit) for path in files), "every file is C++")


def JT_core_performance() -> None:
    """
        A whole cold run of the `cpp:core` preset on the typical project (about 10k LOC) stays under its budget (best of
        TIMED_RUNS runs: a loaded machine retries, a real slowdown fails every run).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = typical_project()
    elapsed, result = best_time(lambda: run_check(files, preset_config("core"), addons=(ADDON,)), TYPICAL_RUN_BUDGET)
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion(elapsed < TYPICAL_RUN_BUDGET, f"core run of {len(files)} files in {elapsed:.2f} s, best of {TIMED_RUNS} runs (budget {TYPICAL_RUN_BUDGET} s)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Runs of the `core` ruleset (plan 24, section 13.1): expected findings, aliases, safe fixes, corpus, performance.
JTT_CPP_RUNS_Core: JarTest = JarTest()
JTT_CPP_RUNS_Core.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS_Core.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS_Core))
