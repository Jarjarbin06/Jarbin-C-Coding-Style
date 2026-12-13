from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.fixers import FIXERS
from jccs_cpp.fixers.common import whitespace_edits
from jccs_cpp.fixers.tokens import guard_name
from jccs_cpp.verifier import CppVerifier

from ..helpers import analyse, source, suite_exit_code


def _fix(kind: str, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, path: str = "sample.cpp",
         data: Mapping[str, Any] | None = None) -> str:
    """
        Text after the edits one fixer proposes for a diagnostic at a position, when the per-fix proof of the fixer
        holds (`Fixer.proof`, run by JCCS before it proposes a fix of a fixer that names its proofs).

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
    fixed: str = text
    for edit in sorted(edits, reverse=True):
        fixed = fixed[:edit.start] + edit.replacement + fixed[edit.end:]
    if edits and fixer.declared_proofs() and not fixer.proof(context, fixed):
        return text
    return fixed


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
        Every fixer of plan 24 section 8 (the vanilla `strip_trailing_whitespace` aside) and of plan 28 section 8 exists,
        for `cpp` only.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(sorted(item.kind for item in FIXERS), sorted([
        "reindent", "place_braces", "fix_spacing", "blank_lines", "use_nullptr", "remove_void_parameter", "move_const", "add_include_guard",
        "namespace_comment", "use_preincrement", "add_braces", "sort_includes", "comment_template", "convert_comment_style", "split_statements",
        "punctuation_operator", "float_literal", "virtual_specifiers", "add_explicit", "named_cast", "typedef_to_using", "split_declaration",
        "simplify_condition", "return_parentheses", "rename", "digit_separators", "drop_enum_values", "order_initializers", "default_member_initializer",
        "struct_to_class", "vexing_parse", "value_initialize", "leading_return_type", "make_smart_pointer", "make_inline", "add_default_case",
        "include_form", "include_own_header", "add_undef", "wrap_comment", "const_reference_parameter", "mark_fallthrough", "virtual_destructor",
        "add_constinit", "member_initializer_list", "default_member_initializers", "unnamed_namespace", "range_for", "move_include",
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


def JT_split_statements() -> None:
    """
        `cpp:split_statements` moves a statement to a line of its own at the indentation of the first statement of the
        line (tabs and CRLF kept, after a `/* */` comment too); it refuses the first statement, a one-line block, a
        line that starts with a label or a comment spanning lines, and a position with no statement; idempotent and
        accepted by the verifier.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "void f()\n{\n    int x = 7; char* p = nullptr;\n}\n"
    fixed: str = _fix("split_statements", text, 3, 16)
    Assertion.eq(fixed, "void f()\n{\n    int x = 7;\n    char* p = nullptr;\n}\n", "split")
    Assertion(_safe(text, fixed), "verifier")
    Assertion.eq(_fix("split_statements", fixed, 4, 5), fixed, "idempotent")
    Assertion.eq(_fix("split_statements", "void f()\r\n{\r\n\tf();f();\r\n}\r\n", 3, 6), "void f()\r\n{\r\n\tf();\r\n\tf();\r\n}\r\n", "tab, CRLF, no gap")
    Assertion.eq(_fix("split_statements", "void f()\n{\n  f(); /* c */ g();\n}\n", 3, 16), "void f()\n{\n  f(); /* c */\n  g();\n}\n", "after a comment")
    Assertion.eq(_fix("split_statements", "void f()\n{\n  /* c */ f(); g();\n}\n", 3, 16), "void f()\n{\n  /* c */ f();\n  g();\n}\n", "leading comment")
    refused: dict[str, tuple[str, int, int]] = {
        "first statement": ("void f()\n{\n  f(); g();\n}\n", 3, 3),
        "one-line block": ("void f()\n{\n  if (a) { f(); g(); }\n}\n", 3, 17),
        "one-line function body": ("void f() { f(); g(); }\n", 1, 17),
        "closing brace on the line": ("void f()\n{\n  f(); g(); }\n", 3, 8),
        "label first": ("void f(int x)\n{\n  switch (x) {\n  case 0: f(); g(); break;\n  }\n}\n", 4, 16),
        "comment spanning lines": ("void f()\n{\n  /* a\n  */ f(); g();\n}\n", 4, 11),
        "no statement there": ("void f()\n{\n  f(); g();\n}\n", 3, 6),
        "macro body": ("#define M() do { f(); g(); } while (0)\n", 1, 23),
    }
    for name, (before, line, column) in refused.items():
        Assertion.eq(_fix("split_statements", before, line, column), before, name)


def JT_whitespace_edits_keep_words_apart() -> None:
    """
        A safe whitespace edit that leaves no whitespace between two word tokens (identifier, keyword, number,
        alternative operator token) is refused: `a and b` never becomes `aand b`, `int bitand r` never `intbitand r`.
        Gaps next to a punctuator, a gap kept as whitespace and adjacent removals are judged on the edited text.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if (a and b) b = 2;"
    Assertion.eq(whitespace_edits(text, ((5, 6, ""),)), (), "a and b refused")
    Assertion.eq(whitespace_edits(text, ((9, 10, ""),)), (), "and b refused")
    Assertion.eq(whitespace_edits("x = 1 or 2;", ((5, 6, ""),)), (), "number and keyword refused")
    Assertion.eq(whitespace_edits("int  x;", ((3, 4, ""), (4, 5, ""))), (), "adjacent removals refused")
    Assertion.eq(whitespace_edits("a  and b", ((1, 2, ""), (2, 3, " "))), (Edit(1, 2, ""),), "one space kept")
    Assertion.eq(whitespace_edits("int *p;", ((3, 4, ""), (4, 4, " "))), (Edit(3, 4, ""), Edit(4, 4, " ")), "punctuator gap")
    Assertion.eq(whitespace_edits("f (x);", ((1, 2, ""),)), (Edit(1, 2, ""),), "call gap")
    Assertion.eq(_fix("fix_spacing", "int bitand r = a;\n", 1, 5, {"pointer_attach": "type"}), "int bitand r = a;\n", "bitand declarator kept")
    fixed: str = _fix("fix_spacing", "int & r = a;\n", 1, 5, {"pointer_attach": "type"})
    Assertion.eq(fixed, "int& r = a;\n", "& declarator attached")
    Assertion.eq(_fix("fix_spacing", fixed, 1, 4, {"pointer_attach": "type"}), fixed, "idempotent")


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
        One block of includes sorted into the Google groups with blank lines between them; the groups are those of
        `cpp:include_order` (an angled `.h` header is a C system header, plan 28 C-49).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '#include "foo/server/bar.h"\n#include <vector>\n#include "foo/server/fooserver.h"\n#include <sys/types.h>\n#include <absl/strings/str_cat.h>\n\nint x;\n'
    fixed: str = _fix("sort_includes", text, 2, 1, {}, "foo/server/fooserver.cc")
    Assertion.eq(fixed, '#include "foo/server/fooserver.h"\n\n#include <absl/strings/str_cat.h>\n#include <sys/types.h>\n\n#include <vector>\n\n'
                        '#include "foo/server/bar.h"\n\nint x;\n', "sorted in the groups of cpp:include_order")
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


def JT_split_statements_run() -> None:
    """
        `jccs check --fix` splits the statements of CPPCORE-NL20 with the core ruleset and reaches a file without
        NL20 findings; the one-line block is left as it is.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "void g(int x)\n{\n    int y = 7; char* p = nullptr;\n    g(y); ++y; g(x);\n    if (x) { g(1); g(2); }\n}\n"
    result = run_fix({"a.cpp": text}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-NL20",))
    Assertion.eq(result.files["a.cpp"], "void g(int x)\n{\n    int y = 7;\n    char* p = nullptr;\n    g(y);\n    ++y;\n    g(x);\n"
                 "    if (x) { g(1); g(2); }\n}\n", "fixed")
    Assertion(result.converged, "converged")


def JT_comment_whitespace_run() -> None:
    """
        `jccs check --fix` strips the trailing whitespace of `//` and `/* */` comments for CPPGOOGLE-L13 (C-43).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int Answer() {\n  // hello \t\n  /* a  \n   * b\t\n   */\n  return 42;\n}\n"
    result = run_fix({"a.cc": text}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",), only=("CPPGOOGLE-L13",))
    Assertion.eq(result.files["a.cc"], "int Answer() {\n  // hello\n  /* a\n   * b\n   */\n  return 42;\n}\n", "fixed")
    Assertion(result.converged, "converged")



def _fallback(kind: str, text: str, line: int, column: int, data: Mapping[str, Any] | None = None) -> str:
    """
        Text after the unsafe fallback of a fixer of a safe check (plan 28, C4), when its proof holds.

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
        data : Mapping[str, Any] | None
            Data of the diagnostic.

        Returns
        ----------
        str
            The fixed text (unchanged when the fixer proposes no fallback).
    """
    fixer: Any = next(item for item in FIXERS if item.kind == kind)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType(dict(data or {})))
    context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType({}))
    edits: tuple[Edit, ...] = fixer.fallback(context)
    fixed: str = text
    for edit in sorted(edits, reverse=True):
        fixed = fixed[:edit.start] + edit.replacement + fixed[edit.end:]
    return fixed if edits and fixer.fallback_proof(context, fixed) else text


def JT_layout_fallbacks() -> None:
    """
        C-44 and C-50: a tab in a comment becomes a space and a tab in a string `\\t` (raw strings kept), and a brace
        after a `//` comment joins its header; each only as the unsafe fallback of its safe check.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fallback("reindent", "  // a\tb\n", 1, 7), "  // a b\n", "comment")
    Assertion.eq(_fallback("reindent", 'const char* s = "x\ty";\n', 1, 19), 'const char* s = "x\\ty";\n', "string")
    Assertion.eq(_fallback("reindent", "char c = '\t';\n", 1, 11), "char c = '\\t';\n", "character")
    Assertion.eq(_fallback("reindent", 'auto r = R"(x\ty)";\n', 1, 14), 'auto r = R"(x\ty)";\n', "raw string")
    Assertion.eq(_fallback("reindent", "\tint x;\n", 1, 1), "\tint x;\n", "whitespace has a safe fix")
    Assertion.eq(_fix("reindent", "  // a\tb\n", 1, 7), "  // a\tb\n", "no safe edit")
    brace: dict[str, str] = {"value": "same_line"}
    text: str = "void f()  // note\n{\n}\n"
    Assertion.eq(_fix("place_braces", text, 2, 1, data=brace), text, "no safe edit for the brace")
    Assertion.eq(_fallback("place_braces", text, 2, 1, brace), "void f() {  // note\n}\n", "brace before the comment")
    shared: str = "void f()  // note\n{ g(); }\n"
    Assertion.eq(_fallback("place_braces", shared, 2, 1, brace), shared, "code after the brace")
    run: Any = run_fix({"a.cc": "namespace n {\n\nvoid f()  // note\n{\n  // a\tb\n}\n\n}  // namespace n\n"}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",),
                       only=("CPPGOOGLE-L3", "CPPGOOGLE-L5"), unsafe=True)
    Assertion.eq(run.files["a.cc"], "namespace n {\n\nvoid f() {  // note\n  // a b\n}\n\n}  // namespace n\n", "end to end")
    Assertion(all(fix.applicability.value == "unsafe" for fix in run.applied), "unsafe fallbacks")

# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.fixers (plan 24, section 8).
JTT_CPP_UNITS_Fixers: JarTest = JarTest()
JTT_CPP_UNITS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Fixers))
