from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_cpp.addon import ADDON
from jccs_cpp.unit import CppUnit

from ..helpers import corpus, suite_exit_code


# A mixed C and C++ project.
FILES: dict[str, str | bytes] = {
    "src/main.cpp": "#include \"api.h\"\nint main() { return api(); }\n",
    "src/api.h": "#ifndef API_H\n#define API_H\nint api(void);\n#endif\n",
    "src/shape.hpp": "#pragma once\nclass Shape { public: virtual ~Shape() = default; };\n",
    "src/legacy.c": "int api(void)\n{\n    return 0;\n}\n",
}


def _kinds(result: CheckResult) -> dict[str, str]:
    """
        File kind of every file of a run.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        dict[str, str]
            Kind by path.
    """
    return {path: file.kind for path, file in result.report.project.files.items()}


def JT_h_files_stay_c() -> None:
    """
        `*.h` stays C by default (vanilla C wins the equal claim); `*.cpp` and `*.hpp` are C++ and analysed without
        error.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(FILES, addons=(ADDON,))
    Assertion.eq(_kinds(result), {"src/main.cpp": "cpp:source", "src/api.h": "h", "src/shape.hpp": "cpp:header", "src/legacy.c": "c"}, "kinds")
    unit = result.report.project.language_unit("src/shape.hpp")
    Assertion(isinstance(unit, CppUnit) and not unit.errors, "C++ unit")
    Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics if diagnostic.rule_id.startswith("jccs/analysis")], [], "no analysis error")


def JT_h_files_mapped_to_cpp() -> None:
    """
        `[files] *.h = cpp:header` gives `*.h` to C++. (`languages = cpp`, which drops C, needs an active C++ rule: it is
        tested with the rules of phase 2.)

        Returns
        ----------
        None
            Nothing.
    """
    mapped: CheckResult = run_check(FILES, "[files]\n*.h = cpp:header\n", addons=(ADDON,))
    Assertion.eq(_kinds(mapped)["src/api.h"], "cpp:header", "[files]")
    unit = mapped.report.project.language_unit("src/api.h")
    Assertion(isinstance(unit, CppUnit) and not unit.errors, "header analysed as C++")


def JT_standard_setting() -> None:
    """
        `[addon:cpp] standard` reaches the frontend of a run: `<=>` is one operator in C++20 and two below.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str | bytes] = {"a.cpp": "bool b = x <=> y;\n"}
    for standard, expected in (("20", ["<=>"]), ("17", ["<=", ">"])):
        result: CheckResult = run_check(files, f"[addon:cpp]\nstandard = {standard}\n", addons=(ADDON,))
        unit = result.report.project.language_unit("a.cpp")
        Assertion.eq((unit.standard, [token.text for token in unit.tokens if token.text in ("<=>", "<=", ">")]), (int(standard), expected), standard)


def JT_corpus_project() -> None:
    """
        A project of the whole valid corpus runs without analysis error (no rule yet: no C++ finding).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str | bytes] = {f"src/{name}": content for name, content in corpus().items()}
    result: CheckResult = run_check(files, "[files]\n*.h = cpp:header\n", addons=(ADDON,))
    Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics if "analysis" in diagnostic.rule_id or "syntax" in diagnostic.rule_id],
                 [], "no analysis or syntax error")
    Assertion(all(isinstance(result.report.project.language_unit(path), CppUnit) for path in files), "every file is C++")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# C and C++ in one project (plan 24, section 13.1): `*.h` to C by default, to C++ with `[files]` or `languages`.
JTT_CPP_RUNS_Mixed: JarTest = JarTest()
JTT_CPP_RUNS_Mixed.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS_Mixed.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS_Mixed))
