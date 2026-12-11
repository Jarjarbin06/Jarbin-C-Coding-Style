from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.fixers import FIXERS
from jccs_cpp.fixers.tokens import guard_name
from jccs_cpp.verifier import CppVerifier

from ..helpers import analyse, source, suite_exit_code


def _fix(kind: str, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, path: str = "sample.cpp",
         data: Mapping[str, Any] | None = None) -> str:
    """
        Text after the edits one fixer proposes for a diagnostic at a position.

        Parameters
        ----------
        kind : str
            Kind of the fixer.
        text : str
            The C++ text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        parameters : Mapping[str, Any] | None
            Parameters of the check.
        path : str
            Relative path.
        data : Mapping[str, Any] | None
            Data of the diagnostic.

        Returns
        ----------
        str
            The fixed text (unchanged when the fixer proposes nothing).
    """
    fixer: Any = next(item for item in FIXERS if item.kind == kind)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType(dict(data or {})))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters or {})))
    edits: tuple[Edit, ...] = fixer.propose(context)
    for edit in sorted(edits, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _safe(before: str, after: str) -> bool:
    """
        Whether the verifier accepts a fix.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when accepted.
    """
    return CppVerifier().same_program(analyse(before), analyse(after)) is None


def JT_fixers_declared() -> None:
    """
        Every fixer of plan 24 section 8 (the vanilla `strip_trailing_whitespace` aside) exists, for `cpp` only.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(sorted(item.kind for item in FIXERS), sorted([
        "reindent", "place_braces", "fix_spacing", "blank_lines", "use_nullptr", "remove_void_parameter", "move_const", "add_include_guard",
        "namespace_comment", "use_preincrement", "add_braces", "sort_includes",
    ]), "kinds")
    Assertion(all(item.languages == ("cpp",) for item in FIXERS), "languages")


def JT_reindent() -> None:
    """
        Reindent from the indentation parameters, from the directive column, and tabs of a text check; idempotent and
        accepted by the verifier.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f() {\n   return 0;\n}\n"
    fixed: str = _fix("reindent", text, 2, 1, {"width": "2"})
    Assertion.eq(fixed, "int f() {\n  return 0;\n}\n", "indentation")
    Assertion.eq(_fix("reindent", fixed, 2, 1, {"width": "2"}), fixed, "idempotent")
    Assertion(_safe(text, fixed), "verifier")
    Assertion.eq(_fix("reindent", "void f() {\n  #if A\n#endif\n}\n", 2, 3, {"hash_column": 1}), "void f() {\n#if A\n#endif\n}\n", "directive")
    Assertion.eq(_fix("reindent", "int f() {\n\treturn\t0;\n}\n", 2, 1, {"pattern": "\t"}), "int f() {\n  return 0;\n}\n", "tabs")
    Assertion.eq(_fix("reindent", "int f() {\n  return 0;\n}\n", 2, 1, {"width": "2"}), "int f() {\n  return 0;\n}\n", "nothing to do")


def JT_place_braces_and_spacing() -> None:
    """
        Brace, spacing and declarator fixes return the edits of the issue at the diagnostic only.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f()\n{\n  return 0;\n}\n"
    fixed: str = _fix("place_braces", text, 2, 1, {"function": "same_line"})
    Assertion.eq(fixed, "int f() {\n  return 0;\n}\n", "join")
    Assertion(_safe(text, fixed), "verifier braces")
    spaced: str = "void f() {\n  if(a) g (x);\n}\n"
    Assertion.eq(_fix("fix_spacing", spaced, 2, 5, {"keyword_paren": "space"}), "void f() {\n  if (a) g (x);\n}\n", "keyword")
    Assertion.eq(_fix("fix_spacing", spaced, 2, 11, {"keyword_paren": "space"}), "void f() {\n  if(a) g(x);\n}\n", "call")
    Assertion.eq(_fix("fix_spacing", "int *p;\n", 1, 5, {"pointer_attach": "type"}), "int* p;\n", "declarator")
    Assertion.eq(_fix("fix_spacing", "int *p;\n", 1, 1, {"pointer_attach": "type"}), "int *p;\n", "wrong position")
    blank: str = "int f() {\n\n  return 0;\n}\n"
    Assertion.eq(_fix("blank_lines", blank, 2, 1, {"at_block_start": "forbid"}), "int f() {\n  return 0;\n}\n", "blank")


def JT_unsafe_token_fixers() -> None:
    """
        nullptr, void parameter, east const, preincrement, braces and namespace comment fixes.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("use_nullptr", "int* p = NULL;\n", 1, 10), "int* p = nullptr;\n", "nullptr")
    Assertion.eq(_fix("use_nullptr", "int p = 0;\n", 1, 9), "int p = 0;\n", "never 0")
    Assertion.eq(_fix("remove_void_parameter", "int f(void);\n", 1, 1), "int f();\n", "void")
    Assertion.eq(_fix("remove_void_parameter", "int f(int);\n", 1, 1), "int f(int);\n", "not void")
    Assertion.eq(_fix("move_const", "int const x = 1;\n", 1, 1), "const int x = 1;\n", "east const")
    Assertion.eq(_fix("move_const", "void f(std::string const& s);\n", 1, 8), "void f(const std::string& s);\n", "qualified")
    Assertion.eq(_fix("move_const", "int* const p = nullptr;\n", 1, 1), "int* const p = nullptr;\n", "const pointer kept")
    Assertion.eq(_fix("use_preincrement", "void f() {\n  i++;\n}\n", 2, 3), "void f() {\n  ++i;\n}\n", "statement")
    Assertion.eq(_fix("use_preincrement", "void f() {\n  for (;; it--) {}\n}\n", 2, 11), "void f() {\n  for (;; --it) {}\n}\n", "for")
    Assertion.eq(_fix("use_preincrement", "int f() {\n  return i++;\n}\n", 2, 10), "int f() {\n  return i++;\n}\n", "value used")
    Assertion.eq(_fix("add_braces", "void f() {\n  if (a) g(); else h();\n}\n", 2, 10), "void f() {\n  if (a) { g(); } else h();\n}\n", "one line")
    Assertion.eq(_fix("add_braces", "void f() {\n  while (a)\n    if (b)\n      g();  // c\n}\n", 3, 5),
                 "void f() {\n  while (a) {\n    if (b)\n      g();  // c\n  }\n}\n", "lines")
    Assertion.eq(_fix("namespace_comment", "namespace a {\nint x;\n}\n", 3, 1), "namespace a {\nint x;\n}  // namespace a\n", "namespace")


def JT_include_guard() -> None:
    """
        Guard names from the pattern and the path, from the diagnostic data; wrapping, renaming, replacing `#pragma once`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(guard_name("src/bar/baz.h", {"strip_dirs": ("src",)}, "foo"), "FOO_BAR_BAZ_H_", "google example")
    Assertion.eq(guard_name("include/a-b.hpp", {}), "INCLUDE_A_B_H_", "no project")
    wrapped: str = _fix("add_include_guard", "// Licence.\nint f();\n", 1, 1, {}, "a.hpp", {"expected": "A_HPP_"})
    Assertion.eq(wrapped, "// Licence.\n#ifndef A_HPP_\n#define A_HPP_\n\nint f();\n\n#endif  // A_HPP_\n", "wrap")
    renamed: str = _fix("add_include_guard", "#ifndef OLD\n#define OLD\nint f();\n#endif  // OLD\n", 1, 1, {}, "a.hpp", {"expected": "A_HPP_"})
    Assertion.eq(renamed, "#ifndef A_HPP_\n#define A_HPP_\nint f();\n#endif  // A_HPP_\n", "rename")
    pragma: str = _fix("add_include_guard", "#pragma once\nint f();\n", 1, 1, {}, "a.hpp", {"expected": "A_HPP_"})
    Assertion.eq(pragma, "#ifndef A_HPP_\n#define A_HPP_\nint f();\n\n#endif  // A_HPP_\n", "pragma")


def JT_sort_includes() -> None:
    """
        One block of includes sorted into the Google groups with blank lines between them.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '#include "foo/server/bar.h"\n#include <vector>\n#include "foo/server/fooserver.h"\n#include <sys/types.h>\n#include <absl/strings/str_cat.h>\n\nint x;\n'
    fixed: str = _fix("sort_includes", text, 2, 1, {}, "foo/server/fooserver.cc")
    Assertion.eq(fixed, '#include "foo/server/fooserver.h"\n\n#include <sys/types.h>\n\n#include <vector>\n\n#include <absl/strings/str_cat.h>\n\n'
                        '#include "foo/server/bar.h"\n\nint x;\n', "sorted")
    Assertion.eq(_fix("sort_includes", fixed, 1, 1, {}, "foo/server/fooserver.cc"), fixed, "idempotent")


def JT_safe_fix_run() -> None:
    """
        `jccs check --fix` applies the safe layout fixes of the Google rules and reaches a clean file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int Sum(int a,int b)\n{\n\n    if(a)  \n      return a+b;\n    return a;\n}\n"
    result = run_fix({"a.cc": text}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",), only=("CPPGOOGLE-L4", "CPPGOOGLE-L5", "CPPGOOGLE-L12", "CPPGOOGLE-L13", "CPPGOOGLE-L14"))
    Assertion.eq(result.files["a.cc"], "int Sum(int a, int b) {\n  if (a)\n    return a+b;\n  return a;\n}\n", "fixed (a+b: same spacing on both sides is fine)")
    Assertion(result.converged, "converged")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.fixers (plan 24, section 8).
JTT_CPP_UNITS_Fixers: JarTest = JarTest()
JTT_CPP_UNITS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Fixers))
