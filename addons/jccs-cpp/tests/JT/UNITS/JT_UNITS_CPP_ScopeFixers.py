from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON

from ..helpers import suite_exit_code
from .JT_UNITS_CPP_CodeFixers import _check
from .JT_UNITS_CPP_Fixers import _fix


# A switch whose first case falls into the second (CPPCORE-ES78 at 5:3).
SWITCH: str = "int F(int k) {\n  int t = 0;\n  switch (k) {\n  case 1:\n    t += 2;\n  case 2:\n    t += 1;\n    break;\n  }\n  return t;\n}\n"

# An index loop a range-for writes (CPPCORE-ES71 at 3:3).
LOOP: str = ("#include <vector>\n\nint Sum(const std::vector<int>& values) {\n  int total = 0;\n  for (int i = 0; i < values.size(); ++i) {\n"
             "    total += values[i];\n  }\n  return total;\n}\n")


def JT_mark_fallthrough() -> None:
    """
        C-24: `[[fallthrough]];` after the last statement of the case that falls into the next label, at its
        indentation, after a trailing comment; a case ending in a jump, a last statement sharing its line with the next
        label, a directive in the case and a project below C++17 are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("mark_fallthrough", SWITCH, 6, 3, SWITCH.replace("    t += 2;\n", "    t += 2;\n    [[fallthrough]];\n"), "fallthrough")
    commented: str = SWITCH.replace("t += 2;", "t += 2;  // and more")
    _check("mark_fallthrough", commented, 6, 3, commented.replace("// and more\n", "// and more\n    [[fallthrough]];\n"), "trailing comment")
    jump: str = SWITCH.replace("    t += 2;\n", "    t += 2;\n    break;\n")
    _check("mark_fallthrough", jump, 7, 3, jump, "case ends with a jump")
    shared: str = SWITCH.replace("    t += 2;\n  case 2:", "    t += 2; case 2:")
    _check("mark_fallthrough", shared, 5, 13, shared, "label on the same line")
    directive: str = SWITCH.replace("    t += 2;\n", "#ifdef X\n    t += 2;\n#endif\n")
    _check("mark_fallthrough", directive, 8, 3, directive, "directive in the case")
    old: Any = run_fix({"a.cpp": SWITCH}, "[rulesets]\ncpp = core\n[addon:cpp]\nstandard = 14\n", (ADDON,), ("cpp",), only=("CPPCORE-ES78",), unsafe=True)
    Assertion.eq(old.files["a.cpp"], SWITCH, "below C++17")
    run: Any = run_fix({"a.cpp": SWITCH}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-ES78",), unsafe=True)
    Assertion.eq(run.files["a.cpp"], SWITCH.replace("    t += 2;\n", "    t += 2;\n    [[fallthrough]];\n"), "run")


def JT_add_constinit() -> None:
    """
        C-26: `constinit ` before a namespace-scope `thread_local` variable (after its attributes) and an `inline` one of
        class scope; `extern`, a class-scope declaration that is not `inline`, a project that spells a
        `constinit_macros` macro and a project below C++20 are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("add_constinit", "thread_local int count = 0;\n", 1, 18, "constinit thread_local int count = 0;\n", "namespace scope")
    _check("add_constinit", "[[maybe_unused]] static thread_local int c;\n", 1, 42, "[[maybe_unused]] static constinit thread_local int c;\n", "attribute")
    inline: str = "struct S {\n  static inline thread_local int c = 0;\n};\n"
    _check("add_constinit", inline, 2, 34, inline.replace("static inline", "constinit static inline"), "inline member")
    member: str = "struct S {\n  static thread_local int c;\n};\n"
    _check("add_constinit", member, 2, 27, member, "member defined elsewhere")
    _check("add_constinit", "extern thread_local int c;\n", 1, 25, "extern thread_local int c;\n", "extern")
    macro: str = "#define ABSL_CONST_INIT\nthread_local int c = 0;\n"
    _check("add_constinit", macro, 2, 18, macro, "constinit macro in use")
    google: str = "[rulesets]\ncpp = google\n"
    old: Any = run_fix({"a.cc": "thread_local int c = 0;\n"}, google + "[addon:cpp]\nstandard = 17\n", (ADDON,), ("cpp",), only=("CPPGOOGLE-S8",), unsafe=True)
    Assertion.eq(old.files["a.cc"], "thread_local int c = 0;\n", "below C++20")
    elsewhere: Any = run_fix({"a.cc": "thread_local int c = 0;\n", "b.cc": "ABSL_CONST_INIT thread_local int d = 0;\n"}, google, (ADDON,), ("cpp",),
                             only=("CPPGOOGLE-S8",), unsafe=True)
    Assertion.eq(elsewhere.files["a.cc"], "thread_local int c = 0;\n", "macro in another file")
    run: Any = run_fix({"a.cc": "thread_local int c = 0;\n"}, google, (ADDON,), ("cpp",), only=("CPPGOOGLE-S8",), unsafe=True)
    Assertion.eq(run.files["a.cc"], "constinit thread_local int c = 0;\n", "run")


def JT_unnamed_namespace() -> None:
    """
        C-29: the run of `static` namespace-scope declarations around the diagnostic in one unnamed namespace, `static`
        dropped; a header, a declaration in a conditional block, a name declared again without `static`, a declaration
        sharing its line with code and `extern "C"` are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "static int counter = 0;\n// Next value.\nstatic int Next() { return ++counter; }\n\nint Use() { return Next(); }\n"
    expected: str = "namespace {\nint counter = 0;\n// Next value.\nint Next() { return ++counter; }\n}\n\nint Use() { return Next(); }\n"
    _check("unnamed_namespace", text, 3, 1, expected, "run of declarations")
    nested: str = "namespace app {\n\nstatic int counter = 0;\n\n}  // namespace app\n"
    _check("unnamed_namespace", nested, 3, 1, nested.replace("static int counter = 0;", "namespace {\nint counter = 0;\n}"), "named namespace")
    Assertion.eq(_fix("unnamed_namespace", "static int counter = 0;\n", 1, 1, path="a.h"), "static int counter = 0;\n", "header")
    conditional: str = "#ifdef X\nstatic int counter = 0;\n#endif\n"
    _check("unnamed_namespace", conditional, 2, 1, conditional, "conditional block")
    declared: str = "static int Next();\nint Next() { return 1; }\n"
    _check("unnamed_namespace", declared, 1, 1, declared, "declared again")
    shared: str = "int a = 0; static int b = 0;\n"
    _check("unnamed_namespace", shared, 1, 12, shared, "shares its line")
    linkage: str = 'extern "C" {\nstatic int counter = 0;\n}\n'
    _check("unnamed_namespace", linkage, 2, 1, linkage, "extern C")
    run: Any = run_fix({"a.cpp": text}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-SF22",), unsafe=True)
    Assertion.eq(run.files["a.cpp"], expected, "run")


def JT_range_for() -> None:
    """
        C-30: the index loop becomes a range-for over the container, the element named after it (`const auto&`, or
        `auto&` when an element is written); the index used otherwise, the container used in the body, a proxy element
        type and a clashing name fall back or are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = LOOP.replace("for (int i = 0; i < values.size(); ++i)", "for (const auto& value : values)").replace("values[i]", "value")
    _check("range_for", LOOP, 5, 3, fixed, "read only")
    written: str = LOOP.replace("const std::vector<int>&", "std::vector<int>&").replace("total += values[i];", "values[i] = 0;")
    _check("range_for", written, 5, 3, written.replace("for (int i = 0; i < values.size(); ++i)", "for (auto& value : values)")
           .replace("values[i] = 0;", "value = 0;"), "written")
    clash: str = LOOP.replace("int total = 0;", "int value = 0, total = 0;")
    _check("range_for", clash, 5, 3, clash.replace("for (int i = 0; i < values.size(); ++i)", "for (const auto& item : values)").replace("values[i]", "item"),
           "name taken")
    index: str = LOOP.replace("total += values[i];", "total += values[i] * i;")
    _check("range_for", index, 5, 3, index, "index used")
    container: str = LOOP.replace("total += values[i];", "total += values[i] + values.size();")
    _check("range_for", container, 5, 3, container, "container used")
    proxy: str = LOOP.replace("std::vector<int>", "std::vector<bool>")
    _check("range_for", proxy, 5, 3, proxy, "proxy elements")
    run: Any = run_fix({"a.cpp": LOOP}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-ES71",), unsafe=True)
    Assertion.eq(run.files["a.cpp"], fixed, "run")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the statement and linkage fixers of plan 28 M6 (jccs_cpp.fixers.scoping).
JTT_CPP_UNITS_ScopeFixers: JarTest = JarTest()
JTT_CPP_UNITS_ScopeFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_ScopeFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_ScopeFixers))
