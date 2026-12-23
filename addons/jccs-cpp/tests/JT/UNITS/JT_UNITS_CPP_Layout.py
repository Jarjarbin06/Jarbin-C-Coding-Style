from collections.abc import Mapping
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check
from jccs_cpp.addon import ADDON
from jccs_cpp.primitives import layout as L

from ..helpers import analyse, suite_exit_code


def _issues(function: Any, primitive: Any, text: str, path: str = "sample.cpp", /, **parameters: Any) -> list[tuple[int, int, str]]:
    """
        (line, column, value) of the issues of a layout function on a text.

        Parameters
        ----------
        function : Any
            An `*_issues` function of `jccs_cpp.primitives.layout`.
        primitive : Any
            Its primitive class (for the parameter defaults).
        text : str
            The C++ text.
        path : str
            Relative path.
        **parameters : Any
            Parameters that differ from the defaults.

        Returns
        ----------
        list[tuple[int, int, str]]
            The issues.
    """
    return [(issue.line, issue.column, issue.value) for issue in function(analyse(text, path), L.merged(primitive.parameters, parameters))]


def _apply(text: str, issues: list[L.Issue]) -> str:
    """
        Text after the edits of some issues (applied from the end).

        Parameters
        ----------
        text : str
            The text.
        issues : list[L.Issue]
            The issues.

        Returns
        ----------
        str
            The edited text.
    """
    edits: list[tuple[int, int, str]] = sorted((edit for issue in issues for edit in issue.edits), reverse=True)
    for start, end, replacement in edits:
        text = text[:start] + replacement + text[end:]
    return text


def _codes(files: Mapping[str, str], config: str, rule: str) -> list[str]:
    """
        `<line>:<column>` of the diagnostics of one rule on a project held in memory.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        config : str
            Configuration file text.
        rule : str
            Rule selector.

        Returns
        ----------
        list[str]
            The positions.
    """
    result = run_check(files, config, (ADDON,), ("cpp",), only=(rule,))
    return [f"{item.location.line}:{item.location.column}" for item in result.diagnostics if item.code == rule]


# A Google-style file: 2 spaces, namespace not indented, access specifiers at 1 space, case labels at 2.
GOOGLE: str = (
    "namespace n {\n\nclass A {\n public:\n  A()\n      : x_(0) {}\n  int f(int v) {\n    switch (v) {\n      case 0:\n        return 1;\n"
    "      default:\n        break;\n    }\n    return 0;\n  }\n\n private:\n  int x_;\n};\n\n}  // namespace n\n"
)

# Parameters of the Google indentation.
GOOGLE_INDENT: dict[str, Any] = {"width": "2", "namespace_indent": "0", "access_specifier_offset": "1", "case_indent": "1"}


def JT_indentation_google() -> None:
    """
        The Google parameters accept a Google file and report each misplaced line once, with a fix to the expected
        indentation; the default (auto) step accepts it too.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, GOOGLE, **GOOGLE_INDENT), [], "google file")
    bad: str = GOOGLE.replace("  int x_;", "   int x_;").replace(" public:", "public:")
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, bad, **GOOGLE_INDENT), [(4, 1, "indentation"), (18, 1, "indentation")], "two lines")
    unit = analyse(bad)
    fixed: str = _apply(bad, L.indentation_issues(unit, L.merged(L.Indentation.parameters, GOOGLE_INDENT)))
    Assertion.eq(fixed, GOOGLE, "fixed")
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, GOOGLE, namespace_indent="any", access_specifier_offset="any", case_indent="any"), [], "auto")


def JT_indentation_auto_and_tabs() -> None:
    """
        `width = auto` measures the step of the file and reports deviations and tabs among spaces; a file indented
        with tabs is checked with tabs; a file without nesting gives nothing.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f() {\n    if (a) {\n        g();\n    }\n      h();\n\treturn 0;\n}\n"
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, text), [(5, 1, "indentation"), (6, 1, "indentation")], "spaces file")
    tabs: str = "int f() {\n\tif (a) {\n\t\tg();\n\t}\n    return 0;\n}\n"
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, tabs), [(5, 1, "indentation")], "tabs file")
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, "int a;\nint b;\n"), [], "flat file")
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, "int f() {\n  return 1;\n}\n", width="4", use_tabs=True),
                 [(2, 1, "indentation")], "use_tabs")


def JT_indentation_refusals() -> None:
    """
        `width` must be `auto` or a number of spaces from 1 to 16.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: L.Indentation = L.Indentation()
    for value in ("0", "x", "17"):
        try:
            primitive.validate({"width": value}, None)
            Assertion(False, f"width {value} accepted")
        except ValueError as error:
            Assertion("width" in str(error), f"width {value}")
    primitive.validate({"width": "auto"}, None)
    primitive.validate({"width": "8"}, None)


def JT_indentation_skips_errors_and_directives() -> None:
    """
        Lines inside error nodes and directive lines are not checked.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f() {\n       int x = ;\n        #define A 1\n  return 0;\n}\n"
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, text, width="2"), [], "error and directive")
    valid: str = "int f() {\n       int x = 1;\n  int y = 2;\n  return 0;\n}\n"
    Assertion.eq(_issues(L.indentation_issues, L.Indentation, valid, width="2"), [(2, 1, "indentation")], "the same line without the error is reported")


def JT_brace_placement() -> None:
    """
        K&R (function on its own line) and Google (same line) placements, single-line bodies, closing braces and code
        after an opening brace; the edits give the expected layout.

        Returns
        ----------
        None
            Nothing.
    """
    knr: str = "struct S {\n    int x;\n};\nint f()\n{\n    if (x) {\n        return 1;\n    }\n    return 0;\n}\nint g() { return 1; }\n"
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, knr), [], "k&r good")
    same: dict[str, str] = {"function": "same_line"}
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, knr, **same), [(5, 1, "same_line")], "google function")
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, knr, allow_single_line=False), [(11, 9, "next_line")], "single line refused")
    bad: str = "int f() {\n  if (x)\n  {\n    return 1; }\n  return 0;\n}\n"
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, bad, **same), [(3, 3, "same_line"), (4, 15, "close_not_first")], "google bad")
    unit = analyse(bad)
    fixed: str = _apply(bad, L.brace_placement_issues(unit, L.merged(L.BracePlacement.parameters, same)))
    Assertion.eq(fixed, "int f() {\n  if (x) {\n    return 1;\n  }\n  return 0;\n}\n", "fixed")
    after: str = "int f() {\n  if (x) { g();\n    h();\n  }\n  return 0;\n}\n"
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, after, **same), [(2, 10, "code_after_open")], "code after brace")
    comment: str = "int f() {\n  if (x)  // why\n  {\n    g();\n  }\n}\n"
    issues = L.brace_placement_issues(analyse(comment), L.merged(L.BracePlacement.parameters, same))
    Assertion.eq([(issue.line, issue.edits) for issue in issues], [(3, ())], "no edit across a comment")
    Assertion.eq(_issues(L.brace_placement_issues, L.BracePlacement, knr, function="any", **{"class": "next_line"}), [(1, 10, "next_line")], "any and class")


def JT_brace_usage() -> None:
    """
        Unbraced bodies are accepted on one line and on two lines, refused when longer or when the short forms are off.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "void f() {\n  if (a) g();\n  if (b)\n    g();\n  while (c)\n    if (d)\n      g();\n  for (;;) {\n    g();\n  }\n}\n"
    Assertion.eq(_issues(L.brace_usage_issues, L.BraceUsage, text), [(6, 5, "braces")], "default")
    Assertion.eq(_issues(L.brace_usage_issues, L.BraceUsage, text, allow_two_line_body=False), [(4, 5, "braces"), (6, 5, "braces"), (7, 7, "braces")],
                 "no two-line form")
    Assertion.eq(_issues(L.brace_usage_issues, L.BraceUsage, text, require_braces=False), [], "off")
    chain: str = "void f() {\n  if (a) {\n    g();\n  } else if (b) {\n    h();\n  }\n}\n"
    Assertion.eq(_issues(L.brace_usage_issues, L.BraceUsage, chain), [], "else if")


def JT_spacing() -> None:
    """
        Every spacing class, its default and its `any` value; the edits fix the reported spacing.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = "int f(int a, int b) {\n  for (int i = 0; i < a; ++i) {\n    g(a, b);\n  }\n  std::vector<int> v;\n  auto l = [&a](int x) { return x; };\n  return a + b;\n}\n"
    Assertion.eq(_issues(L.spacing_issues, L.Spacing, good), [], "good")
    bad: str = "int f (int a ,int b) {\n  for(int i = 0 ;i<a; ++i) {\n    g( a, b );\n  }\n  std::vector< int > v;\n  auto l = [& a](int x) { return x; };\n  return a+b;\n}\n"
    found: list[str] = [value for _, _, value in _issues(L.spacing_issues, L.Spacing, bad)]
    for value in ("call_paren", "comma_before", "comma_after", "keyword_paren", "for_semicolon_before", "for_semicolon_after", "inside_open", "inside_close",
                  "template_open", "template_close", "capture_ref", "operator"):
        Assertion(value in found, value)
    unit = analyse(bad)
    fixed: str = _apply(bad, L.spacing_issues(unit, L.merged(L.Spacing.parameters, {})))
    Assertion.eq(_issues(L.spacing_issues, L.Spacing, fixed), [], "fixed text is clean")
    Assertion.eq(_issues(L.spacing_issues, L.Spacing, bad, keyword_paren="any", call_paren="any", inside_parens="any", binary_operators="any",
                         template_brackets="any", comma="any", semicolon_in_for="any", lambda_capture_ref="any"), [], "all any")
    Assertion.eq(_issues(L.spacing_issues, L.Spacing, "void f() {\n  if (a) g();\n}\n", keyword_paren="none"), [(2, 6, "keyword_paren")], "none")


def JT_spacing_assignment_mode() -> None:
    """
        `binary_operators = assignment`: assignments need spaces; other operators may drop them on both sides.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "void f() {\n  x = v*w + y/z;\n  x=1;\n  x = a +b;\n}\n"
    Assertion.eq(_issues(L.spacing_issues, L.Spacing, text, binary_operators="assignment"), [(3, 4, "operator"), (4, 9, "operator")], "assignment")
    Assertion.eq(len(_issues(L.spacing_issues, L.Spacing, text)), 4, "space everywhere")


def JT_declarator_layout() -> None:
    """
        Pointer and reference operators attached to the type or to the name; const pointers; `any`.

        Returns
        ----------
        None
            Nothing.
    """
    type_style: str = "int* p;\nconst std::string& s(int& count, char** argv);\nint* const q = nullptr;\nT& operator[](size_t i);\n"
    Assertion.eq(_issues(L.declarator_issues, L.DeclaratorLayout, type_style), [], "type good")
    name_style: str = "int *p;\nconst std::string &s(int &count, char **argv);\n"
    Assertion.eq(len(_issues(L.declarator_issues, L.DeclaratorLayout, name_style)), 4, "type bad")
    Assertion.eq(_issues(L.declarator_issues, L.DeclaratorLayout, name_style, pointer_attach="name"), [], "name good")
    Assertion.eq(_issues(L.declarator_issues, L.DeclaratorLayout, name_style, pointer_attach="any"), [], "any")
    unit = analyse(name_style)
    fixed: str = _apply(name_style, L.declarator_issues(unit, L.merged(L.DeclaratorLayout.parameters, {})))
    Assertion.eq(fixed, "int* p;\nconst std::string& s(int& count, char** argv);\n", "fixed")


def JT_blank_lines() -> None:
    """
        Blank lines at block edges (every block or function bodies only) and around access specifiers.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f() {\n\n  if (a) {\n\n    g();\n  }\n\n}\n"
    Assertion.eq(_issues(L.blank_line_issues, L.BlankLines, text), [(2, 1, "block_start"), (4, 1, "block_start"), (7, 1, "block_end")], "any block")
    Assertion.eq(_issues(L.blank_line_issues, L.BlankLines, text, blocks="function"), [(2, 1, "block_start"), (7, 1, "block_end")], "function")
    Assertion.eq(_issues(L.blank_line_issues, L.BlankLines, text, at_block_start="ignore", at_block_end="ignore"), [], "ignore")
    unit = analyse(text)
    Assertion.eq(_apply(text, L.blank_line_issues(unit, L.merged(L.BlankLines.parameters, {}))), "int f() {\n  if (a) {\n    g();\n  }\n}\n", "fixed")
    cls: str = "class A {\n public:\n\n  A();\n  // Data.\n private:\n  int x_;\n};\n"
    found = _issues(L.blank_line_issues, L.BlankLines, cls, before_access_specifier="require", after_access_specifier="forbid")
    Assertion.eq(found, [(3, 1, "after_access"), (6, 2, "before_access")], "access specifiers")
    unit = analyse(cls)
    fixed: str = _apply(cls, L.blank_line_issues(unit, L.merged(L.BlankLines.parameters, {"before_access_specifier": "require", "after_access_specifier": "forbid"})))
    Assertion.eq(fixed, "class A {\n public:\n  A();\n\n  // Data.\n private:\n  int x_;\n};\n", "fixed access")


def JT_directive_and_namespace() -> None:
    """
        Directive `#` column, namespace closing comments (missing, wrong, unnamed, short namespaces).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_issues(L.directive_issues, L.DirectiveLayout, "void f() {\n  #if A\n#endif\n}\n"), [(2, 3, "hash_column")], "hash")
    Assertion.eq(_issues(L.directive_issues, L.DirectiveLayout, "#if A\n  #endif\n", hash_column=3), [(1, 1, "hash_column")], "column 3")
    text: str = "namespace a {\nint x;\n}\nnamespace {\nint y;\n}  // namespace\nnamespace b {\nint z;\n}  // b\nnamespace c { int w; }\n"
    Assertion.eq(_issues(L.namespace_comment_issues, L.NamespaceComment, text), [(3, 1, "missing_comment"), (9, 1, "wrong_comment")], "comments")
    unit = analyse(text)
    fixed: str = _apply(text, L.namespace_comment_issues(unit, L.merged(L.NamespaceComment.parameters, {})))
    Assertion("}  // namespace a\n" in fixed and "}  // namespace b\n" in fixed, "fixed")
    Assertion.eq(_issues(L.namespace_comment_issues, L.NamespaceComment, text, min_lines=4), [], "min_lines")


def JT_literal_helpers() -> None:
    """
        Digit runs of number literals (prefixes, separators, exponents, suffixes) and decimal floating-point literals.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(L.longest_digit_run("1000000000"), 10, "decimal")
    Assertion.eq(L.longest_digit_run("1'000'000"), 3, "separators")
    Assertion.eq(L.longest_digit_run("0xFFFFFFFFul"), 8, "hex and suffix")
    Assertion.eq(L.longest_digit_run("0.0000001e10"), 7, "fraction and exponent")
    Assertion.eq([L._is_decimal_float(text) for text in ("1.0", "1e5", ".5", "2.f", "10", "0x1.8p3", "1_km")], [True, True, True, True, False, False, False], "floats")


def JT_rules_through_jccs() -> None:
    """
        TOKENS primitives through `jccs check`: digit separators only from C++14, line length exemptions, comment style
        and comment regex.

        Returns
        ----------
        None
            Nothing.
    """
    core: str = "[rulesets]\ncpp = core\n"
    Assertion.eq(_codes({"a.cpp": "long x = 100000000;\n"}, core, "CPPCORE-NL11"), ["1:10"], "c++20")
    Assertion.eq(_codes({"a.cpp": "long x = 100000000;\n"}, core + "[addon:cpp]\nstandard = 11\n", "CPPCORE-NL11"), [], "c++11")
    google: str = "[rulesets]\ncpp = google\n"
    long_line: str = "int " + "x" * 80 + ";\n"
    include: str = '#include "' + "d/" * 40 + 'h.h"\n'
    url: str = "// https://example.com/" + "p" * 80 + "\n"
    string: str = 'const char* s = "' + "s" * 80 + '";\n'
    using: str = "using " + "n::" * 30 + "name;\n"
    Assertion.eq(_codes({"a.cc": long_line + include + url + string + using}, google, "CPPGOOGLE-L1"), ["1:81"], "exemptions")
    Assertion.eq(_codes({"a.cc": "// a\nint x;  /* b */\nvoid f(/*v=*/int);\n"}, google, "CPPGOOGLE-D1"), ["2:9"], "comment style")
    Assertion.eq(_codes({"a.cc": "// TODO(me): a\n// TODO: b\n"}, google, "CPPGOOGLE-D2"), ["2:4"], "todo")



def JT_directive_comments() -> None:
    """
        Directive comments are not prose (plan 37, HARDEN-16): a `jccs:` directive and a NOLINT form are neither counted
        nor reported by `CPPGOOGLE-D1` (comment style) and are not searched by `CPPGOOGLE-D2` (TODO format); a plain
        block comment still is.

        Returns
        ----------
        None
            Nothing.
    """
    google: str = "[rulesets]\ncpp = google\n"
    text: str = ("// One.\n// Two.\nint x;  /* jccs: ignore[CPPGOOGLE-X1] -- TODO later */\nint y;  // NOLINT(google-runtime-int) TODO fix\n"
                 "/* NOLINTNEXTLINE(cppcoreguidelines-init-variables) */\nint z;\n/* jccs ignore[CPPGOOGLE-X1] */\n/* plain */\n")
    Assertion.eq(_codes({"a.cc": text}, google, "CPPGOOGLE-D1"), ["8:1"], "comment style: directives skipped")
    Assertion.eq(_codes({"a.cc": text}, google, "CPPGOOGLE-D2"), [], "TODO format: directives skipped")
    unit: Any = analyse("/* jccs: ignore[X] */\n/* NOLINT */\n// TODO(me): x\n/* jccsx */\n", "a.cc")
    Assertion.eq([token.line for token, _ in L.counted_comments(unit)], [3, 4], "counted comments")


def JT_comment_regex_refusal() -> None:
    """
        `cpp:comment_regex` refuses an invalid pattern.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        L.CommentRegex().validate({"pattern": "("}, None)
        Assertion(False, "invalid pattern accepted")
    except ValueError as error:
        Assertion("pattern" in str(error), "message")


def JT_primitives_declared() -> None:
    """
        The fourteen layout primitives of plan 24 section 7.2, each for `cpp` only.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [primitive.kind for primitive in L.PRIMITIVES]
    Assertion.eq(sorted(kinds), sorted([
        "indentation", "brace_placement", "brace_usage", "spacing", "declarator_layout", "statements_per_line", "blank_lines", "line_length",
        "directive_layout", "literal_form", "comment_style", "comment_regex", "preceding_comment", "namespace_comment",
    ]), "kinds")
    Assertion(all(primitive.languages == ("cpp",) for primitive in L.PRIMITIVES), "languages")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.primitives.layout (plan 24, section 7.2).
JTT_CPP_UNITS_Layout: JarTest = JarTest()
JTT_CPP_UNITS_Layout.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Layout.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Layout))
