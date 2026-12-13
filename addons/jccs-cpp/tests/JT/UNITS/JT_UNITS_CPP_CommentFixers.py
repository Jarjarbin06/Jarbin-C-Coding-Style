import os
import subprocess
import tempfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check, run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.verifier import same_code

from ..helpers import analyse, preset_config, suite_exit_code
from .JT_UNITS_CPP_Fixers import _fix


# Root of the JCCS repository (the addon lives in addons/jccs-cpp).
REPOSITORY: Path = Path(__file__).resolve().parents[5]

# Source directory of the addon, given to JCCS_ADDON_PATH by the end-to-end run.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Google codes whose findings a comment fix may remove but never add.
COMMENT_CODES: frozenset[str] = frozenset({"CPPGOOGLE-D1", "CPPGOOGLE-D2", "CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6", "CPPGOOGLE-D7", "CPPGOOGLE-L1"})

# A Google header with every kind of uncommented item: class template, constructor, destructor, attributes, default
# values, a member template, unnamed parameters, a parameter pack, an accessor, an override, extern "C", a macro
# specifier and a global.
HEADER: str = (
    "// Copyright 2026 Example Inc.\n\n#ifndef APP_WIDGET_H_\n#define APP_WIDGET_H_\n\n#include <string>\n\n#define APP_EXPORT\n\n"
    "namespace app {\n\nextern const int kMaxWidgets;\n\ntemplate <typename T>\nclass Widget : public Base {\n public:\n"
    "  explicit Widget(int capacity);\n  ~Widget();\n\n  [[nodiscard]] static int Click(int x, const std::string& label = \"a\");\n"
    "  template <class U>\n  U Convert(U&& value) const;\n  void Run(int, int);\n  template <typename... Args>\n"
    "  auto Make(Args&&... args) -> int;\n  int clicks() const { return clicks_; }\n  void Draw() override;\n\n private:\n"
    "  int clicks_;\n};\n\nextern \"C\" int CompressBufferWithAVeryLongName(const char* input_buffer, int input_length);\n\n"
    "APP_EXPORT void Shutdown();\n\n}  // namespace app\n\n#endif  // APP_WIDGET_H_\n"
)

# The custom rules of the end-to-end run: the Google comment checks with an automatic detection (JCCS never fixes a
# heuristic review item), by file name.
CUSTOM_RULES: Mapping[str, str] = {
    name: (f"[rule]\nschema = 4\nid = docs/{name}\ncode = PRJ-{code}\ntitle = {name}\nsummary = Comment.\nrationale =\n    Comment.\n"
           f"advice =\n    Comment.\napplies_to = cpp\nseverity = minor\ndetection = automatic\nstatus = preview\n\n[check:comment]\n"
           f"kind = cpp:preceding_comment\ntarget = {target}\nmessage = {{code}}: no comment\nfix = unsafe\nfix.kind = cpp:comment_template\n")
    for name, code, target in (("functions", "D4", "function_declaration"), ("classes", "D5", "class_definition"),
                               ("globals", "D6", "variable_declaration"))
}


def _template(text: str, line: int, column: int, item: str = "function", path: str = "a.h", parameters: Mapping[str, Any] | None = None) -> str:
    """
        Text after the `comment_template` fix of a diagnostic.

        Parameters
        ----------
        text : str
            The C++ text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        item : str
            `item` data of the diagnostic (`function`, `class`, `global variable`).
        path : str
            Relative path.
        parameters : Mapping[str, Any] | None
            Parameters of the check.

        Returns
        ----------
        str
            The fixed text.
    """
    return _fix("comment_template", text, line, column, parameters or {}, path, {"item": item})


def _convert(text: str, line: int, column: int, expected: str) -> str:
    """
        Text after the `convert_comment_style` fix of a diagnostic.

        Parameters
        ----------
        text : str
            The C++ text.
        line : int
            Line of the comment.
        column : int
            Column of the comment.
        expected : str
            `//` or `/* */`.

        Returns
        ----------
        str
            The fixed text.
    """
    return _fix("convert_comment_style", text, line, column, {"style": "consistent"}, "a.cc", {"expected": expected})


def _google(files: Mapping[str, str]) -> CheckResult:
    """
        A `cpp:google` run.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.

        Returns
        ----------
        CheckResult
            The run.
    """
    return run_check(files, preset_config("google"), addons=(ADDON,))


def _messages(result: CheckResult, path: str) -> Counter[tuple[str, str]]:
    """
        Code and message of the comment findings of one file (no line: a template moves the lines below it).

        Parameters
        ----------
        result : CheckResult
            The run.
        path : str
            The file.

        Returns
        ----------
        Counter[tuple[str, str]]
            The findings.
    """
    return Counter((item.code, item.message) for item in result.diagnostics if item.location.path == path and item.code in COMMENT_CODES)


def _jccs(directory: Path, *arguments: str) -> str:
    """
        Output of `bin/jccs check` run in a scratch project with the addon of this source tree.

        Parameters
        ----------
        directory : Path
            The project.
        *arguments : str
            Arguments after `check`.

        Returns
        ----------
        str
            Standard output and error.
    """
    environment: dict[str, str] = {**os.environ, "JCCS_ADDON_PATH": str(ADDON_DIRECTORY), "NO_COLOR": "1"}
    completed: subprocess.CompletedProcess[str] = subprocess.run([str(REPOSITORY / "bin" / "jccs"), "check", *arguments], cwd=directory,
                                                                 env=environment, capture_output=True, text=True, check=False)
    return completed.stdout + completed.stderr


def JT_function_template() -> None:
    """
        A function template names the function and its named parameters (defaults, packs, member templates) and asks
        for the returned value only when there is one; constructors and destructors return nothing.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_template(HEADER, 17, 12), HEADER.replace("  explicit Widget(int capacity);\n",
                 "  // Describe what `Widget` does with `capacity`.\n  explicit Widget(int capacity);\n"), "constructor")
    Assertion.eq(_template(HEADER, 18, 4), HEADER.replace("  ~Widget();\n", "  // Describe what `~Widget` does.\n  ~Widget();\n"), "destructor")
    Assertion.eq(_template(HEADER, 20, 28), HEADER.replace("  [[nodiscard]]", "  // Describe what `Click` does with `x` and `label`.\n"
                 "  // Describe the value it returns.\n  [[nodiscard]]"), "attribute, default value, result")
    Assertion.eq(_template(HEADER, 22, 5), HEADER.replace("  template <class U>\n", "  // Describe what `Convert` does with `value`.\n"
                 "  // Describe the value it returns.\n  template <class U>\n"), "member template: above its template line")
    Assertion.eq(_template(HEADER, 23, 8), HEADER.replace("  void Run(int, int);\n", "  // Describe what `Run` does.\n  void Run(int, int);\n"),
                 "unnamed parameters, void")
    Assertion.eq(_template(HEADER, 25, 8), HEADER.replace("  template <typename... Args>\n", "  // Describe what `Make` does with `args`.\n"
                 "  // Describe the value it returns.\n  template <typename... Args>\n"), "parameter pack, trailing return type")
    Assertion.eq(_template(HEADER, 35, 17), HEADER.replace("APP_EXPORT void", "// Describe what `Shutdown` does.\nAPP_EXPORT void"), "macro specifier")


def JT_template_placement() -> None:
    """
        Class templates, `extern "C"` and globals get their template above the whole declaration; a long template wraps
        within 80 columns; nested scopes keep their indentation.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_template(HEADER, 15, 7, "class"), HEADER.replace("template <typename T>\nclass Widget",
                 "// Describe what `Widget` is for and how to use it.\ntemplate <typename T>\nclass Widget"), "class template")
    Assertion.eq(_template(HEADER, 12, 18, "global variable"), HEADER.replace("extern const int kMaxWidgets;",
                 "// Describe what `kMaxWidgets` holds and why it is global.\nextern const int kMaxWidgets;"), "global")
    fixed: str = _template(HEADER, 33, 16)
    Assertion.eq(fixed, HEADER.replace("extern \"C\" int", "// Describe what `CompressBufferWithAVeryLongName` does with `input_buffer` and\n"
                 "// `input_length`.\n// Describe the value it returns.\nextern \"C\" int"), "extern \"C\", wrapped")
    Assertion(all(len(line) <= 80 for line in fixed.splitlines() if line.startswith("//")), "80 columns")
    nested: str = "namespace a {\nnamespace b {\n\nstruct Point {\n  struct Inner {\n    int Size() const;\n  };\n};\n\n}  // namespace b\n}  // namespace a\n"
    Assertion.eq(_template(nested, 5, 10, "class"), nested.replace("  struct Inner", "  // Describe what `Inner` is for and how to use it.\n  struct Inner"),
                 "nested class")
    Assertion.eq(_template(nested, 6, 9), nested.replace("    int Size", "    // Describe what `Size` does.\n    // Describe the value it returns.\n    int Size"),
                 "nested method")
    pair: str = "const int kWidth = 3, kHeight = 4;\n"
    Assertion.eq(_template(pair, 1, 11, "global variable", "a.cc"),
                 "// Describe what `kWidth` and `kHeight` hold and why they are global.\n" + pair, "two declarators")
    crlf: str = "class Shape {};\r\n"
    Assertion.eq(_template(crlf, 1, 7, "class", "a.cc"), "// Describe what `Shape` is for and how to use it.\r\n" + crlf, "file line ends")


def JT_template_comment_style() -> None:
    """
        In a file whose comments are mostly `/* */`, the template is a block comment (`CPPGOOGLE-D1`).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "/* Copyright 2026 Example Inc. */\n\n/* Logs. */\nvoid Log();\nint Parse(const char* text, int limit);\n"
    Assertion.eq(_template(text, 5, 5), text.replace("int Parse", "/* Describe what `Parse` does with `text` and `limit`.\n"
                 "   Describe the value it returns. */\nint Parse"), "block template")


def JT_template_refusals() -> None:
    """
        No template where a comment exists, for a skipped override or accessor, for a declaration that does not start
        its line, at a position that names no item, or when a name cannot fit in 80 columns.

        Returns
        ----------
        None
            Nothing.
    """
    commented: str = "// Runs.\nvoid Run();\n"
    Assertion.eq(_template(commented, 2, 6), commented, "already commented")
    Assertion.eq(_template(HEADER, 26, 7), HEADER, "accessor skipped")
    Assertion.eq(_template(HEADER, 27, 8), HEADER, "override skipped")
    Assertion.eq(_template(HEADER, 27, 8, parameters={"skip_overrides": False}), HEADER.replace("  void Draw() override;\n",
                 "  // Describe what `Draw` does.\n  void Draw() override;\n"), "override asked for")
    shared: str = "int a = 1; int Run();\n"
    Assertion.eq(_template(shared, 1, 16, path="a.cc"), shared, "not at the start of its line")
    Assertion.eq(_template(HEADER, 2, 1), HEADER, "no item")
    long_name: str = "void " + "A" * 80 + "();\n"
    Assertion.eq(_template(long_name, 1, 6, path="a.cc"), long_name, "too long")


def JT_template_idempotent_and_proven() -> None:
    """
        A fixed header keeps its code tokens; a second fix of the same diagnostic proposes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _template(HEADER, 20, 28)
    Assertion.eq(same_code(analyse(HEADER, "a.h"), analyse(fixed, "a.h")), None, "same code")
    Assertion.eq(_template(fixed, 22, 28), fixed, "idempotent")


def JT_convert_comment_style() -> None:
    """
        `//` comments become `/* */` comments and `/* */` comments become `//` lines (decorations removed, column
        kept); comments that cannot change without changing the code are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_convert("// Logs.\nvoid Log();\n", 1, 1, "/* */"), "/* Logs. */\nvoid Log();\n", "to block")
    Assertion.eq(_convert("/// Logs.\nvoid Log();\n", 1, 1, "/* */"), "/* Logs. */\nvoid Log();\n", "triple slash")
    Assertion.eq(_convert("int x;  // Width.\n", 1, 9, "/* */"), "int x;  /* Width. */\n", "trailing")
    Assertion.eq(_convert("/* Logs the answer\n * on two lines.\n */\nvoid Log();\n", 1, 1, "//"),
                 "// Logs the answer\n// on two lines.\nvoid Log();\n", "decorated block")
    Assertion.eq(_convert("void f() {\n  /* Waits\n     here. */\n  g();\n}\n", 2, 3, "//"), "void f() {\n  // Waits\n  // here.\n  g();\n}\n",
                 "indented block")
    Assertion.eq(_convert("#endif /* A_H_ */\n", 1, 8, "//"), "#endif // A_H_\n", "directive")
    for text, line, column, expected, label in (
        ("// See */ here.\nint x;\n", 1, 1, "/* */", "'*/' inside"),
        ("int x; /* a */ int y;\n", 1, 8, "//", "code after"),
        ("#define A(x) /* a */ \\\n  (x)\n", 1, 14, "//", "line splice after"),
        ("/* ends with \\\n */\nint x;\n", 1, 1, "//", "backslash"),
        ("int x;\n", 1, 1, "//", "no comment"),
    ):
        Assertion.eq(_convert(text, line, column, expected), text, label)


def JT_google_recheck() -> None:
    """
        `cpp:google` on the header after every comment template: no finding of D4, D5 or D6 is left, the templates
        add no finding (comment style, TODO format, inclusive language, line length).

        Returns
        ----------
        None
            Nothing.
    """
    before: CheckResult = _google({"app/widget.h": HEADER})
    Assertion.eq(sorted({item.code for item in before.diagnostics if item.code in ("CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6")}),
                 ["CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6"], "findings before")
    text: str = HEADER
    for _ in range(20):
        pending: list[Any] = [item for item in _google({"app/widget.h": text}).diagnostics if item.code in ("CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6")]
        if not pending:
            break
        item: Any = pending[0]
        changed: str = _template(text, item.location.line, item.location.column, str(item.data.get("item", "")), "app/widget.h")
        Assertion(changed != text, f"{item.code} at {item.location.line} fixed")
        if changed == text:
            break
        text = changed
    after: CheckResult = _google({"app/widget.h": text})
    remaining: Counter[tuple[str, str]] = _messages(after, "app/widget.h")
    Assertion.eq([key for key in remaining if key[0] in ("CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6")], [], "no comment finding left")
    Assertion.eq(sorted((remaining - _messages(before, "app/widget.h")).elements()), [], "no new finding")
    Assertion.eq(same_code(analyse(HEADER, "a.h"), analyse(text, "a.h")), None, "same code")


def JT_unsafe_fix_run() -> None:
    """
        `jccs check --fix --unsafe-fixes` in a scratch project: the templates (custom automatic copies of D4, D5, D6)
        and the D1 conversions are applied, the re-check has none of their findings and no new comment finding, and a
        second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    styled: str = "/* Copyright 2026 Example Inc. */\n\n/* Counts. */\nint Count();\n// Logs.\nvoid Log();\n"
    with tempfile.TemporaryDirectory(prefix="jccs-cpp-comments-") as directory:
        root: Path = Path(directory)
        (root / ".JCCS" / "rules" / "docs").mkdir(parents=True)
        (root / "app").mkdir()
        (root / ".JCCS" / "jccs.ini").write_text("[addons]\nenable = cpp\n\n[jccs]\nlanguages = cpp\n\n[rulesets]\ncpp = google\n\n"
                                                 "[rules]\nenable = PRJ-D4, PRJ-D5, PRJ-D6\n", encoding="utf-8")
        for name, rule in CUSTOM_RULES.items():
            (root / ".JCCS" / "rules" / "docs" / f"{name}.ini").write_text(rule, encoding="utf-8")
        (root / "app" / "widget.hpp").write_text(HEADER, encoding="utf-8")
        (root / "app" / "styled.cc").write_text(styled, encoding="utf-8")
        before: str = _jccs(root, "--min-severity", "info", "--no-cache")
        output: str = _jccs(root, "--fix", "--unsafe-fixes", "--min-severity", "info", "--no-cache")
        Assertion("unsafe" in output and "Fixed:" in output, f"fixes applied: {output[-400:]}")
        Assertion.eq((root / "app" / "styled.cc").read_text(encoding="utf-8"), styled.replace("// Logs.", "/* Logs. */"), "D1 converted")
        widget: str = (root / "app" / "widget.hpp").read_text(encoding="utf-8")
        Assertion("  // Describe what `Click` does with `x` and `label`.\n  // Describe the value it returns.\n  [[nodiscard]]" in widget, "D4 template")
        after: str = _jccs(root, "--min-severity", "info", "--no-cache")
        for code in ("PRJ-D4", "PRJ-D5", "PRJ-D6", "CPPGOOGLE-D1", "CPPGOOGLE-D4", "CPPGOOGLE-D5", "CPPGOOGLE-D6"):
            Assertion(f"[{code}" not in after, f"{code} left: {after}")
        for code in ("CPPGOOGLE-D2", "CPPGOOGLE-D7", "CPPGOOGLE-L1"):
            Assertion.eq(after.count(f"[{code}"), before.count(f"[{code}"), f"no new {code}")
        again: str = _jccs(root, "--fix", "--unsafe-fixes", "--diff", "--min-severity", "info", "--no-cache")
        Assertion("0 file(s) would change" in again, f"second run: {again[:400]}")



def JT_wrap_comment() -> None:
    """
        C-37: a `//` comment line past the limit becomes several lines at its indentation; a comment after code, a URL,
        a code span, code and a word too long are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    limit: dict[str, int] = {"max": 40}
    text: str = "int f() {\n  // A comment line that goes on and on past the limit.\n  return 0;\n}\n"
    fixed: str = _fix("wrap_comment", text, 2, 41, limit)
    Assertion.eq(fixed, "int f() {\n  // A comment line that goes on and on\n  // past the limit.\n  return 0;\n}\n", "wrapped")
    Assertion.eq(_fix("wrap_comment", fixed, 2, 41, limit), fixed, "idempotent")
    Assertion.eq(_fix("wrap_comment", "/// Doc comment that is a little too long for it.\n", 1, 41, limit), "/// Doc comment that is a little too\n/// long for it.\n",
                 "marker kept")
    for refused, label in (
        ("int x = 1;  // A trailing comment that is far too long.\n", "trailing comment"),
        ("// See https://example.com/a/very/long/path/page.html\n", "URL"),
        ("// Call `Compute(alpha, beta, gamma, delta)` first.\n", "code span"),
        ("// for (int i = 0; i < count; ++i) { total += i; }\n", "code"),
        ("// Aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.\n", "word too long"),
    ):
        Assertion.eq(_fix("wrap_comment", refused, 1, 41, limit), refused, label)
    result: Any = run_fix({"a.cc": text.replace("  // A", "  // Some words here to pass the eighty columns: a")}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",),
                          only=("CPPGOOGLE-L1",), unsafe=True)
    Assertion(all(len(line) <= 80 for line in result.files["a.cc"].splitlines()), "end to end")

# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the comment fixers of jccs_cpp.fixers.comments (CPPGOOGLE-D1, D4, D5, D6).
JTT_CPP_UNITS_CommentFixers: JarTest = JarTest()
JTT_CPP_UNITS_CommentFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_CommentFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_CommentFixers))
