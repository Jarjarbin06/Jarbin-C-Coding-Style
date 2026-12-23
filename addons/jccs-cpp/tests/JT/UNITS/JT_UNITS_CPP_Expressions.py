from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check
from jccs_cpp.addon import ADDON
from jccs_cpp.primitives.expressions import (Allocation, CastStyle, ConditionForm, FileSuffix, IncludeGraph, IncludeGuard, IncludeOrder, IncludePosition,
                                             IncrementForm, LoopVariable, MacroUsage, MagicNumber, NullPointer, OwnHeader, RangeFor, SwitchForm)

from ..helpers import suite_exit_code
from .JT_UNITS_CPP_Classes import details, findings, places


def JT_cast_style() -> None:
    """
        cpp:cast_style: C-style casts ((void) included unless allowed), functional casts to built-in types only, named
        casts selected by `forbid`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("void f(int* p, double d) {\n  int a = (int)d;\n  long b = long(a);\n  (void)a;\n  auto s = std::string(\"x\");\n"
                 "  auto c = const_cast<int*>(p);\n  auto r = reinterpret_cast<char*>(p);\n  auto k = static_cast<int>(d);\n}\n")
    Assertion.eq(places(findings(CastStyle(), text)), [(2, 11), (3, 12), (4, 3)], "defaults")
    Assertion.eq(places(findings(CastStyle(), text, allow_void_cast=True)), [(2, 11), (3, 12)], "void allowed")
    Assertion.eq(details(findings(CastStyle(), text, forbid=("const_cast", "reinterpret_cast"))), ["const_cast<int*>", "reinterpret_cast<char*>"], "named")


def JT_null_pointer() -> None:
    """
        cpp:null_pointer: NULL everywhere outside directives; 0 only with pointers of the file (initialiser,
        comparison, assignment, return of a pointer function); `off` and `forbid_null` turn each part off.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("#define NOTHING NULL\nint* f(int* p, int n) {\n  int* q = 0;\n  int m = 0;\n  if (p == 0 || n == 0) { return 0; }\n"
                 "  q = NULL;\n  return q;\n}\n")
    Assertion.eq(places(findings(NullPointer(), text)), [(6, 7), (3, 12), (5, 12), (5, 34)], "defaults")
    Assertion.eq(places(findings(NullPointer(), text, forbid_zero="off")), [(6, 7)], "NULL only")
    Assertion.eq(places(findings(NullPointer(), text, forbid_null=False)), [(3, 12), (5, 12), (5, 34)], "0 only")


def JT_allocation() -> None:
    """
        cpp:allocation: new (not placement new), delete, C allocators (std:: too), smart pointers from new; unique_ptr
        is not reported below C++14.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("void f(void* buffer) {\n  int* a = new int;\n  new (buffer) int;\n  delete a;\n  void* m = std::malloc(4);\n  free(m);\n"
                 "  std::unique_ptr<int> u(new int(1));\n  auto s = std::shared_ptr<int>(new int(2));\n}\n")
    Assertion.eq(places(findings(Allocation(), text, forbid=("new", "delete"))), [(2, 12), (4, 3), (7, 26), (8, 33)], "new and delete")
    Assertion.eq(details(findings(Allocation(), text, forbid=("malloc", "free"))), ["call to std::malloc", "call to free"], "C allocators")
    Assertion.eq(details(findings(Allocation(), text, forbid=("smart_pointer_new",))),
                 ["unique_ptr built from new: use std::make_unique", "shared_ptr built from new: use std::make_shared"], "smart pointers")
    Assertion.eq(len(findings(Allocation(), text, {"standard": "11"}, forbid=("smart_pointer_new",))), 1, "no make_unique in C++11")


def JT_macro_usage() -> None:
    """
        cpp:macro_usage: values and function-like macros; empty macros and the guard never; integer_only; allow;
        header macros; #undef required; exported macros without the project prefix; an unknown placeholder refused.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = ("#ifndef A_HPP\n#define A_HPP\n#define FLAG\n#define LIMIT 10\n#define NAME \"x\"\n#define SQ(x) ((x) * (x))\n"
                   "#define PROJ_OK 1\n#define TMP 2\n#undef TMP\n#endif\n")
    files: dict[str, str] = {"a.hpp": header}
    Assertion.eq([item.name for item in findings(MacroUsage(), files)], ["LIMIT", "NAME", "SQ", "PROJ_OK", "TMP"], "values and functions")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False, integer_only=True)], ["LIMIT", "PROJ_OK", "TMP"],
                 "integers")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, allow=frozenset({"sq", "name"}), forbid_object_like_values=False)], [], "allow")
    off: dict[str, bool] = {"forbid_function_like": False, "forbid_object_like_values": False}
    Assertion.eq(len(findings(MacroUsage(), files, in_headers="forbid_except_guard", **off)), 6, "header macros")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, require_undef=True, **off)], ["FLAG", "LIMIT", "NAME", "SQ", "PROJ_OK"], "undef")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, {"project_name": "proj"}, prefix="{PROJECT}_", **off)],
                 ["FLAG", "LIMIT", "NAME", "SQ"], "prefix")
    try:
        MacroUsage().validate({"prefix": "{NOPE}_"}, None)
        refused: bool = False
    except ValueError:
        refused = True
    Assertion(refused, "unknown placeholder refused")



def JT_macro_usage_one_finding() -> None:
    """
        One CPPCORE-ES31 finding per macro (plan 37, HARDEN-23): `skip_integers` leaves the integer values to the
        `integer_only` check, and an object-like macro a conditional directive of its file tests (`#if X`, `#elif`,
        `#ifdef`, `defined(X)`) is a configuration switch, not a constant (fmt chrono.h:29). Through jccs, the rule
        gives one finding for `#define MAX_USERS 10`.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.cpp": "#define LIMIT 10\n#define NAME \"x\"\n#define SAFE_CAST 1\n#define LEVEL 2\n#define TRACE \"t\"\n"
                                      "#if SAFE_CAST\n#elif LEVEL > 1\n#endif\n#if defined(TRACE)\n#endif\n"}
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False)], ["LIMIT", "NAME"], "tested macros left out")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False, skip_integers=True)], ["NAME"], "integers skipped")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False, integer_only=True)], ["LIMIT"], "integers only")
    chrono: dict[str, str] = {"chrono.h": "#ifndef FMT_SAFE_DURATION_CAST\n#  define FMT_SAFE_DURATION_CAST 1\n#endif\n#if FMT_SAFE_DURATION_CAST\n#endif\n"}
    Assertion.eq(findings(MacroUsage(), chrono, forbid_function_like=False), [], "fmt chrono.h")
    result: Any = run_check({"a.cpp": "#define MAX_USERS 10\n#define GREETING \"hello\"\n"}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",),
                            only=("CPPCORE-ES31",))
    Assertion.eq(sorted((item.location.line, item.check_id) for item in result.diagnostics), [(1, "integer_values"), (2, "object_like_values")],
                 "one finding per macro")


def JT_magic_number() -> None:
    """
        cpp:magic_number: allowed values (as numbers: 1.0 is 1), skipped contexts, and the parameters.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("enum E { kA = 5 };\nconstexpr int kMax = 7;\nstruct S { int v = 8; };\nstd::array<int, 9> table;\n"
                 "int f(int x) {\n  switch (x) { case 3: return 1.0; }\n  return x * 60 + 0 - 1;\n}\n")
    Assertion.eq([item.name for item in findings(MagicNumber(), text)], ["3", "60"], "defaults")
    Assertion.eq([item.name for item in findings(MagicNumber(), text, skip_contexts=("case_label",), allow=("0", "1", "60"))], ["5", "7", "8", "9"],
                 "parameters")


def JT_range_for() -> None:
    """
        cpp:range_for: only a full index loop whose index is used as container[index]; std::size; gated by the
        standard.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "int f(std::vector<int>& v, int* w) {\n  int t = 0;\n  for (int i = 0; i < v.size(); ++i) { t += v[i]; }\n"
        "  for (int i = 0; i < std::size(v); ++i) { t += v[i] + w[i]; }\n  for (int i = 1; i < v.size(); ++i) { t += v[i]; }\n"
        "  for (int i = 0; i < v.size(); ++i) { v[i] = i; }\n  for (int i = 0; i < v.size(); ++i) { if (v[i]) { ++i; } }\n  return t;\n}\n"
    )
    Assertion.eq(places(findings(RangeFor(), text)), [(3, 3)], "one loop")
    Assertion.eq(findings(RangeFor(), text, {"standard": "11"}, min_standard=14), [], "standard below the minimum")


def JT_switch_form() -> None:
    """
        cpp:switch_form: fallthrough terminators (jumps, attribute, no-return calls, blocks, if/else), stacked labels;
        default required unless every label names a project enumerator.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "enum class Color { kRed, kBlue };\nenum Plain { kOne, kTwo };\n"
        "int f(int x, Color c, Plain p) {\n  switch (x) {\n  case 1: { ++x; break; }\n  case 2: if (x) { return 1; } else { throw 2; }\n"
        "  case 3: std::abort();\n  case 4: ++x;\n  case 5:\n  case 6: ++x; [[fallthrough]];\n  default: ++x;\n  }\n"
        "  switch (c) { case Color::kRed: break; case Color::kBlue: break; }\n  switch (p) { case kOne: break; case kTwo: break; }\n"
        "  switch (x) { case 1: break; }\n  return x;\n}\n"
    )
    Assertion.eq(places(findings(SwitchForm(), text)), [(9, 3)], "fallthrough into case 5")
    Assertion.eq(places(findings(SwitchForm(), text, fallthrough="ignore", require_default=True)), [(15, 3)], "missing default")


def JT_loop_condition_increment() -> None:
    """
        cpp:loop_variable, cpp:condition_form, cpp:increment_form.

        Returns
        ----------
        None
            Nothing.
    """
    loops: str = "void f(int n) {\n  for (int i = 0; i < n; ++i) { i += 2; n = 1; }\n  for (int j = 0; j < n; j++) { int k = j; }\n}\n"
    Assertion.eq(places(findings(LoopVariable(), loops)), [(2, 33)], "loop variable")
    conditions: str = "void f(bool b, int* p) {\n  if (b == true && !(p != nullptr)) {}\n  while (false != b) {}\n  int x = (b == false) ? 1 : 0;\n  bool y = b == true;\n}\n"
    Assertion.eq(places(findings(ConditionForm(), conditions)), [(2, 7), (2, 22), (3, 10), (4, 12)], "conditions only, ternary included")
    Assertion.eq(places(findings(ConditionForm(), conditions, forbid_compare_to=("nullptr",))), [(2, 22)], "nullptr only")
    increments: str = "int f(int i, int j) {\n  i++;\n  for (; i < 3; i++, j--) {}\n  int k = i++;\n  f(j++, 0);\n  ++i;\n  return k;\n}\n"
    Assertion.eq(places(findings(IncrementForm(), increments)), [(2, 3), (3, 17), (3, 22)], "unused postfix")


def JT_include_guard() -> None:
    """
        cpp:include_guard: styles, the expected name with {PROJECT}, {PATH}, {FILE} and strip_dirs, source files
        skipped, unknown placeholder refused.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "src/bar/baz.hpp": "#ifndef PROJ_BAR_BAZ_H_\n#define PROJ_BAR_BAZ_H_\n#endif\n",
        "src/bar/bad.hpp": "#ifndef BAD_H\n#define BAD_H\n#endif\n",
        "once.hpp": "#pragma once\n",
        "none.hpp": "int x;\n",
        "main.cpp": "int main() {}\n",
    }
    Assertion.eq([item.path for item in findings(IncludeGuard(), files)], ["none.hpp", "once.hpp"], "guard")
    Assertion.eq([item.path for item in findings(IncludeGuard(), files, style="either")], ["none.hpp"], "either")
    Assertion.eq([item.path for item in findings(IncludeGuard(), files, style="pragma_once")], ["none.hpp", "src/bar/bad.hpp", "src/bar/baz.hpp"],
                 "pragma once")
    named = findings(IncludeGuard(), files, pattern="{PROJECT}_{PATH}_{FILE}_H_", strip_dirs=("src",))
    Assertion.eq([(item.path, item.data["expected"]) for item in named],
                 [("none.hpp", "PROJ_NONE_H_"), ("once.hpp", "PROJ_ONCE_H_"), ("src/bar/bad.hpp", "PROJ_BAR_BAD_H_")], "named with the root name")
    Assertion.eq(IncludeGuard.expected_guard("include/my-lib/x.y.hpp", "{PROJECT}_{PATH}_{FILE}_H_", "", ()), "INCLUDE_MY_LIB_X_Y_H_", "no project")
    try:
        IncludeGuard().validate({"pattern": "{NAME}_H"}, None)
        refused: bool = False
    except ValueError:
        refused = True
    Assertion(refused, "unknown placeholder refused")



def JT_macro_usage_one_finding() -> None:
    """
        One CPPCORE-ES31 finding per macro (plan 37, HARDEN-23): `skip_integers` leaves the integer values to the
        `integer_only` check, and an object-like macro a conditional directive of its file tests (`#if X`, `#elif`,
        `#ifdef`, `defined(X)`) is a configuration switch, not a constant (fmt chrono.h:29). Through jccs, the rule
        gives one finding for `#define MAX_USERS 10`.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.cpp": "#define LIMIT 10\n#define NAME \"x\"\n#define SAFE_CAST 1\n#define LEVEL 2\n#define TRACE \"t\"\n"
                                      "#if SAFE_CAST\n#elif LEVEL > 1\n#endif\n#if defined(TRACE)\n#endif\n"}
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False)], ["LIMIT", "NAME"], "tested macros left out")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False, skip_integers=True)], ["NAME"], "integers skipped")
    Assertion.eq([item.name for item in findings(MacroUsage(), files, forbid_function_like=False, integer_only=True)], ["LIMIT"], "integers only")
    chrono: dict[str, str] = {"chrono.h": "#ifndef FMT_SAFE_DURATION_CAST\n#  define FMT_SAFE_DURATION_CAST 1\n#endif\n#if FMT_SAFE_DURATION_CAST\n#endif\n"}
    Assertion.eq(findings(MacroUsage(), chrono, forbid_function_like=False), [], "fmt chrono.h")
    result: Any = run_check({"a.cpp": "#define MAX_USERS 10\n#define GREETING \"hello\"\n"}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",),
                            only=("CPPCORE-ES31",))
    Assertion.eq(sorted((item.location.line, item.check_id) for item in result.diagnostics), [(1, "integer_values"), (2, "object_like_values")],
                 "one finding per macro")


def JT_include_position_and_order() -> None:
    """
        cpp:include_position and cpp:include_order (groups, blank lines, alphabetical order, related header, project
        headers by resolution, conditional includes ignored).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(findings(IncludePosition(), "#pragma once\n#include <a>\nint x;\n#include <b>\n")), [(4, 1)], "late include")
    files: dict[str, str] = {
        "foo/bar.hpp": "#pragma once\n",
        "foo/util.hpp": "#pragma once\n",
        "foo/bar.cpp": ("#include \"foo/bar.hpp\"\n\n#include <unistd.h>\n#include <string>\n\n#include <vector>\n#include <algorithm>\n\n"
                        "#include \"absl/x.h\"\n#include \"foo/util.hpp\"\n#ifdef WIN\n#include <windows.h>\n#endif\n"),
    }
    Assertion.eq(details(findings(IncludeOrder(), files)), [
        "no blank line between the C system headers and the C++ standard library headers",
        "<algorithm> is not in alphabetical order",
        "no blank line between the other library headers and the project headers",
    ], "order")
    Assertion.eq(details(findings(IncludeOrder(), files, blank_line_between=False, alphabetical=False)), [], "parameters off")
    wrong: dict[str, str] = {"a.cpp": "#include <vector>\n#include <stdio.h>\n"}
    Assertion.eq(details(findings(IncludeOrder(), wrong)), ["C system header <stdio.h> after a C++ standard library header"], "group order")


def JT_include_graph_and_own_header() -> None:
    """
        cpp:include_graph (each check) and cpp:own_header.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "a.hpp": "#pragma once\n#include \"b.hpp\"\n",
        "b.hpp": "#pragma once\n#include \"a.hpp\"\n#include <filesystem>\n",
        "src/main.cpp": "#include \"../a.hpp\"\n#include <b.hpp>\n#include \"lib/ext.h\"\n#include <shape.hpp>\n#include \"b.hpp\"\n",
        "src/shape.hpp": "#pragma once\n",
        "src/shape.cpp": "#include <vector>\n",
        "src/other.cpp": "#include \"shape.hpp\"\n",
    }
    Assertion.eq([item.path for item in findings(IncludeGraph(), files)], ["a.hpp", "b.hpp"], "cycles")
    Assertion.eq([(item.path, item.line) for item in findings(IncludeGraph(), files, check=("form",))], [("src/main.cpp", 4), ("src/main.cpp", 5)], "form")
    Assertion.eq([(item.path, item.line) for item in findings(IncludeGraph(), files, check=("relative_paths",))], [("src/main.cpp", 1)], "relative")
    Assertion.eq([(item.path, item.line) for item in findings(IncludeGraph(), files, check=("quoted_project",))], [("src/main.cpp", 2), ("src/main.cpp", 4)], "angled project")
    Assertion.eq([(item.path, item.line) for item in findings(IncludeGraph(), files, check=("forbidden_headers",), forbidden_headers=frozenset({"filesystem"}))],
                 [("b.hpp", 3)], "forbidden headers")
    Assertion.eq([item.path for item in findings(OwnHeader(), files)], ["src/shape.cpp"], "own header")


def JT_file_suffix() -> None:
    """
        cpp:file_suffix: the most frequent suffix of each kind, ties broken by the parameters; fixed mode.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.cc": "", "b.cc": "", "c.cpp": "", "a.hpp": "", "b.h": ""}
    Assertion.eq([item.path for item in findings(FileSuffix(), files)], ["a.hpp", "c.cpp"], "consistent")
    Assertion.eq([item.path for item in findings(FileSuffix(), files, mode="fixed")], ["a.cc", "a.hpp", "b.cc"], "fixed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.primitives.expressions: the expression and project primitives of plan 24 section 7.5.
JTT_CPP_UNITS_Expressions: JarTest = JarTest()
JTT_CPP_UNITS_Expressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Expressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Expressions))
