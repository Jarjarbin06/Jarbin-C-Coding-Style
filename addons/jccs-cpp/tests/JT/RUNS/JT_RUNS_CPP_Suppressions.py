import configparser
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import NativeScope, NextLine
from jccs_api.testing import CheckResult, run_check
from jccs_cpp.addon import ADDON, NATIVE_SUPPRESSIONS
from jccs_cpp.constants import CLANG_TIDY_NAMES, CLANG_TIDY_TOOL

from ..helpers import findings, internal_errors, preset_config, suite_exit_code


# Folder of the rule files of the addon.
RULESETS: Path = Path(__file__).resolve().parents[3] / "jccs_cpp" / "rulesets"

# Rule ID of the hygiene diagnostic of a directive recognised but never honoured (plan 25, section 9.1).
IGNORED: str = "jccs/ignored-suppression"

# A C++ file: a function whose body (from line 3) is given by each test, then the label `end` that its gotos
# (CPPCORE-ES76) jump to.
TEMPLATE: str = "void run()\n{{\n{body}end:\n    return;\n}}\n"


def _run(body: str, preset: str = "core", native: str = "all") -> CheckResult:
    """
        `jccs check` of one C++ file whose function body is `body` (lines 3 and after), with a preset of the addon.

        Parameters
        ----------
        body : str
            Lines of the body, each ending with a newline.
        preset : str
            Preset name without the addon (`core`).
        native : str
            Value of `[suppressions] native` (the presets say `all`).

        Returns
        ----------
        CheckResult
            The run.
    """
    return run_check({"src/run.cpp": TEMPLATE.format(body=body)}, preset_config(preset).replace("native = all", f"native = {native}"), addons=(ADDON,))


def _lines(result: CheckResult, code: str) -> list[int]:
    """
        Lines of the shown findings of one code.

        Parameters
        ----------
        result : CheckResult
            The run.
        code : str
            Code of the rule (`CPPCORE-ES76`) or rule ID of a JCCS diagnostic (`jccs/ignored-suppression`).

        Returns
        ----------
        list[int]
            The lines, sorted.
    """
    return sorted(diagnostic.location.line for diagnostic in result.diagnostics if code in (diagnostic.code, diagnostic.rule_id))


def _suppressed(result: CheckResult) -> list[tuple[int, str, str]]:
    """
        Line, code and form of every suppressed finding.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        list[tuple[int, str, str]]
            The items, sorted.
    """
    return sorted((item.location.line, item.code, item.suppressed.form) for item in result.report.result.suppressed if item.suppressed is not None)


# ---------------------------------------------------------------------------
# Declaration
# ---------------------------------------------------------------------------

def JT_native_forms_declared() -> None:
    """
        The manifest needs jccs_api 1.2 and declares the four clang-tidy forms on the C++ language, case sensitive,
        the longer words first; every check of the `names` table maps to a code of a rule file of the addon.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ADDON.api, (1, 2), "api")
    Assertion.eq(ADDON.languages[0].native_suppressions, NATIVE_SUPPRESSIONS, "forms of the language")
    Assertion.eq([(form.tool, form.marker, form.scope, form.case_sensitive) for form in NATIVE_SUPPRESSIONS], [
        (CLANG_TIDY_TOOL, "NOLINTNEXTLINE", NativeScope.NEXT_LINE, True), (CLANG_TIDY_TOOL, "NOLINTBEGIN", NativeScope.BEGIN, True),
        (CLANG_TIDY_TOOL, "NOLINTEND", NativeScope.END, True), (CLANG_TIDY_TOOL, "NOLINT", NativeScope.LINE, True),
    ], "forms")
    Assertion.eq(NATIVE_SUPPRESSIONS[0].next_line, NextLine.PHYSICAL, "next physical line")
    codes: set[str] = set()
    for path in RULESETS.rglob("*.ini"):
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        parser.read(path, encoding="utf-8")
        if parser.has_option("rule", "code"):
            codes.add(parser["rule"]["code"])
    mapped: set[str] = {code for value in CLANG_TIDY_NAMES.values() for code in ((value,) if isinstance(value, str) else value)}
    Assertion.eq(sorted(mapped - codes), [], "codes of the names table")
    Assertion(all(name == name.lower() and "*" not in name for name in CLANG_TIDY_NAMES), "names are check names, no glob")


def JT_nolint_word_boundaries() -> None:
    """
        `NOLINT` never reads `NOLINTNEXTLINE`, `NOLINTBEGIN` or `NOLINTEND`, nor a longer word; the check list is read
        right after the word.

        Returns
        ----------
        None
            Nothing.
    """
    next_line, begin, end, line = (form.compiled() for form in NATIVE_SUPPRESSIONS)
    for text in ("// NOLINTNEXTLINE(a)", "// NOLINTBEGIN(a)", "// NOLINTEND(a)", "// NOLINTS", "// NOLINT_X"):
        Assertion(line.search(text) is None, f"NOLINT reads {text!r}")
    Assertion.eq(line.search("// NOLINT(a, b)").group("names"), "a, b", "line names")
    Assertion.eq(line.search("//NOLINT").group("names"), None, "bare line")
    Assertion.eq(next_line.search("// NOLINTNEXTLINE(google-*)").group("names"), "google-*", "glob kept as a name")
    Assertion.eq((begin.search("/* NOLINTBEGIN(x) */").group("names"), end.search("// NOLINTEND(x)").group("names")), ("x", "x"), "block names")
    Assertion(begin.search("// NOLINTBEGINX(x)") is None and end.search("// NOLINTENDING") is None, "block words end")


# ---------------------------------------------------------------------------
# Native forms in a run
# ---------------------------------------------------------------------------

def JT_nolint_line() -> None:
    """
        `// NOLINT(<check>)` with a mapped check suppresses the finding of its line only; a code or an alias works too,
        and a list may mix foreign checks with mapped ones.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = _run("    goto end;  // NOLINT(cppcoreguidelines-avoid-goto)\n    goto end;\n"
                               "    goto end;  // NOLINT(bugprone-branch-clone, ES.76)\n    goto end;  // NOLINT(CPPCORE-ES76)\n")
    Assertion.eq(_lines(result, "CPPCORE-ES76"), [4], "shown")
    Assertion.eq(_suppressed(result), [(3, "CPPCORE-ES76", CLANG_TIDY_TOOL), (5, "CPPCORE-ES76", CLANG_TIDY_TOOL), (6, "CPPCORE-ES76", CLANG_TIDY_TOOL)], "suppressed")
    Assertion.eq(_lines(result, IGNORED), [], "no hygiene diagnostic")
    Assertion.eq(internal_errors(result), [], "no internal error")


def JT_nolint_google_check() -> None:
    """
        With the `cpp:google` preset, `// NOLINT(google-readability-casting)` suppresses the C-style cast of its line
        (CPPGOOGLE-X3).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"src/cast.cc": "int Twice(double value) {\n  int a = (int)value;  // NOLINT(google-readability-casting)\n"
                                            "  int b = (int)value;\n  return a + b;\n}\n"}
    result: CheckResult = run_check(files, preset_config("google"), addons=(ADDON,))
    Assertion.eq([item[1] for item in findings(result) if item[2] == "CPPGOOGLE-X3"], [3], "shown")
    Assertion.eq(_suppressed(result), [(2, "CPPGOOGLE-X3", CLANG_TIDY_TOOL)], "suppressed")


def JT_nolintnextline() -> None:
    """
        `// NOLINTNEXTLINE(<check>)` suppresses the very next physical line, not the line of the comment nor the one
        after; a blank next line takes the directive.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = _run("    // NOLINTNEXTLINE(cppcoreguidelines-avoid-goto)\n    goto end;\n    goto end;\n"
                               "    // NOLINTNEXTLINE(cppcoreguidelines-avoid-goto)\n\n    goto end;\n")
    Assertion.eq(_lines(result, "CPPCORE-ES76"), [5, 8], "shown")
    Assertion.eq(_suppressed(result), [(4, "CPPCORE-ES76", CLANG_TIDY_TOOL)], "suppressed")


def JT_nolint_block() -> None:
    """
        `// NOLINTBEGIN(<checks>)` ... `// NOLINTEND(<checks>)` suppresses the lines between them; an end with another
        list closes nothing, and an unpaired begin or end is reported as `jccs/ignored-suppression`.

        Returns
        ----------
        None
            Nothing.
    """
    paired: CheckResult = _run("    // NOLINTBEGIN(cppcoreguidelines-avoid-goto)\n    goto end;\n    goto end;\n"
                               "    // NOLINTEND(cppcoreguidelines-avoid-goto)\n    goto end;\n")
    Assertion.eq(_lines(paired, "CPPCORE-ES76"), [7], "paired: shown")
    Assertion.eq(_suppressed(paired), [(4, "CPPCORE-ES76", CLANG_TIDY_TOOL), (5, "CPPCORE-ES76", CLANG_TIDY_TOOL)], "paired: suppressed")
    Assertion.eq(_lines(paired, IGNORED), [], "paired: no hygiene diagnostic")
    unpaired: CheckResult = _run("    // NOLINTBEGIN(cppcoreguidelines-avoid-goto)\n    goto end;\n    // NOLINTEND(ES.76)\n"
                                 "    goto end;\n    // NOLINTEND(cppcoreguidelines-no-malloc)\n")
    Assertion.eq(_lines(unpaired, "CPPCORE-ES76"), [4, 6], "unpaired: shown")
    Assertion.eq(_suppressed(unpaired), [], "unpaired: nothing suppressed")
    Assertion.eq(_lines(unpaired, IGNORED), [3, 5, 7], "unpaired: begin never closed, two ends without a begin")


def JT_nolint_bare() -> None:
    """
        Bare `NOLINT`, `NOLINTNEXTLINE` and `NOLINTBEGIN` (no check list) are recognised and never honoured: each one
        gives `jccs/ignored-suppression` and the finding stays.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = _run("    goto end;  // NOLINT\n    // NOLINTNEXTLINE\n    goto end;\n    // NOLINTBEGIN\n    goto end;\n")
    Assertion.eq(_lines(result, "CPPCORE-ES76"), [3, 5, 7], "shown")
    Assertion.eq(_suppressed(result), [], "nothing suppressed")
    Assertion.eq(_lines(result, IGNORED), [3, 4, 6], "ignored")
    messages: list[str] = [diagnostic.message for diagnostic in result.diagnostics if diagnostic.rule_id == IGNORED]
    Assertion(all("blanket clang-tidy directive" in message for message in messages), f"messages: {messages}")


def JT_nolint_foreign_silent() -> None:
    """
        A check the `names` table does not map, a glob (`google-*`) and a check written with another case belong to
        clang-tidy: the directive does nothing and reports nothing. `nolint` in lower case is not a NOLINT form.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = _run("    goto end;  // NOLINT(cppcoreguidelines-owning-memory)\n    goto end;  // NOLINT(cppcoreguidelines-*)\n"
                               "    goto end;  // nolint(cppcoreguidelines-avoid-goto)\n    goto end;  // NOLINT(google-*)\n")
    Assertion.eq(_lines(result, "CPPCORE-ES76"), [3, 4, 5, 6], "shown")
    Assertion.eq(_suppressed(result), [], "nothing suppressed")
    Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics if diagnostic.rule_id.startswith("jccs/")], [], "no JCCS diagnostic")


def JT_jccs_form() -> None:
    """
        The JCCS form `// jccs: ignore[CPPCORE-ES47] -- legacy` suppresses the NULL of its line in a C++ file.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = _run("    int* a = NULL;  // jccs: ignore[CPPCORE-ES47] -- legacy\n    int* b = NULL;\n    if (a == b) goto end;\n")
    Assertion.eq(_lines(result, "CPPCORE-ES47"), [4], "shown")
    Assertion.eq([item for item in _suppressed(result) if item[1] == "CPPCORE-ES47"], [(3, "CPPCORE-ES47", "jccs")], "suppressed")


def JT_native_none() -> None:
    """
        `[suppressions] native = none` turns the NOLINT forms off: their findings are shown and the JCCS form still
        works; `native = clang-tidy` keeps them.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "    goto end;  // NOLINT(cppcoreguidelines-avoid-goto)\n    goto end;  // jccs: ignore[CPPCORE-ES76] -- legacy\n"
    off: CheckResult = _run(body, native="none")
    Assertion.eq(_lines(off, "CPPCORE-ES76"), [3], "none: shown")
    Assertion.eq(_suppressed(off), [(4, "CPPCORE-ES76", "jccs")], "none: suppressed")
    named: CheckResult = _run(body, native="clang-tidy")
    Assertion.eq(_suppressed(named), [(3, "CPPCORE-ES76", CLANG_TIDY_TOOL), (4, "CPPCORE-ES76", "jccs")], "clang-tidy: suppressed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Inline suppression in C++ files (plan 25, section 6.3): the clang-tidy NOLINT forms and the JCCS form.
JTT_CPP_RUNS_Suppressions: JarTest = JarTest()
JTT_CPP_RUNS_Suppressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS_Suppressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS_Suppressions))
