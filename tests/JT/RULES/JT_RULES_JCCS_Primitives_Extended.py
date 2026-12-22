from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import build_plan
from sources.engine.runner import run_plan
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from sources.rules.primitives.naming import name_words
from sources.rules.primitives.structure import parse_field_conditions
from tests.JT.helpers import expect_error, suite_exit_code


def _keys(checks: str, files: dict[str, bytes], applies_to: str = "c, h") -> list[str]:
    """
        Run a one-rule catalog on an in-memory project and return "path:line:column" of its findings.

        Parameters
        ----------
        checks : str
            `[check:*]` sections.
        files : dict[str, bytes]
            Project files.
        applies_to : str
            File kinds of the rule.

        Returns
        ----------
        list[str]
            Locations of the findings, sorted.
    """
    text: str = f"[rule]\nschema = 2\nid = demo/sample\nseverity = minor\napplies_to = {applies_to}\n{checks}"
    rule = load_rule_text(text, "demo", "sample")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/sample",))
    result = run_plan(plan, build_project_context(files))
    diagnostics: list[Diagnostic] = [item for item in result.diagnostics if item.rule_id == "project:demo/sample"]
    return [f"{item.location.path}:{item.location.line}:{item.location.column}" for item in diagnostics]


def JT_node_forbid_value_used() -> None:
    """
        `value_used` sees through parentheses, comma operands and (void) casts.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"void f(int i)\n{\n    i++;\n    (void)i++;\n    g(i++);\n    i++, i--;\n    x = (i++);\n}\n"
    found = _keys("[check:x]\nkind = node_forbid\nnode = update_expression\npattern.fields = value_used=true\n", {"a.c": source})
    Assertion.eq(found, ["a.c:5:7", "a.c:7:10"], "invalid value_used")


def JT_node_forbid_conditions() -> None:
    """
        Field conditions are validated and support comparisons.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(len(parse_field_conditions(("a=1", "b>=2", "c!=x"))), 3, "conditions not parsed")
    expect_error(ValueError, parse_field_conditions, ("nonsense",))
    source: bytes = b"int a, b;\nvoid f(void)\n{\n    int c, d;\n    int e;\n}\n"
    found = _keys("[check:x]\nkind = node_forbid\nnode = declaration\npattern.fields = declarator_count>1, in_function=true\n", {"a.c": source})
    Assertion.eq(found, ["a.c:4:5"], "invalid combined conditions")


def JT_include_guard_variants() -> None:
    """
        Include guards are recognised with comments outside, and refused when incomplete or mismatched.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = include_guard\n"
    files: dict[str, bytes] = {
        "ok.h": b"/* doc */\n#ifndef OK_H\n    #define OK_H\nint x;\n#endif\n/* end */\n",
        "mismatch.h": b"#ifndef A_H\n    #define B_H\n#endif\n",
        "after.h": b"#ifndef C_H\n    #define C_H\n#endif\nint y;\n",
        "two.h": b"#ifndef D_H\n    #define D_H\n#endif\n#ifdef E\n#endif\n",
    }
    Assertion.eq(_keys(check, files, "h"), ["after.h:4:1", "mismatch.h:1:1", "two.h:3:1"], "invalid include guard results")


def JT_spacing_pointer_contexts() -> None:
    """
        Pointer asterisks after `(` or `*` need no space; multiplications are not pointer asterisks.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"int f(char **argv, int (*cb)(int))\n{\n    return argv[0][0] * cb(*(int *)argv);\n}\n"
    Assertion.eq(_keys("[check:x]\nkind = spacing\nclasses = pointer_star\n", {"a.c": source}), [], "valid asterisks reported")
    Assertion.eq(_keys("[check:x]\nkind = spacing\nclasses = binary_operator\n", {"a.c": source}), [], "valid multiplication reported")


def JT_spacing_initializer_equals() -> None:
    """
        The `=` of a declaration with an initialiser is a binary operator for spacing, like an assignment; spaced
        initialisers, scalar or braced, are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = spacing\nclasses = binary_operator\n"
    Assertion.eq(len(_keys(check, {"a.c": b"int f(int a)\n{\n    int x=a;\n\n    return x;\n}\n"})), 1, "initialiser = without spaces")
    Assertion.eq(_keys(check, {"a.c": b"int f(int a)\n{\n    int x = a;\n    int t[2] = {1, 2};\n\n    return x + t[0];\n}\n"}), [], "spaced initialisers")


def JT_spacing_comments_and_directives() -> None:
    """
        Several spaces before a comment or inside a directive are accepted; tabs never are.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"#define PI          3.14\nint x;          /* aligned */\nint\ty;\n"
    Assertion.eq(_keys("[check:x]\nkind = spacing\nclasses = separator, tab_separator\n", {"a.c": source}), ["a.c:3:4"], "invalid separator results")


def JT_braces_records_and_else() -> None:
    """
        Struct bodies may end with a declarator; `}` before `else` must share its line.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"typedef struct s {\n    int a;\n} s_t;\nvoid f(int a)\n{\n    if (a) {\n        a = 1;\n    }\n    else {\n        a = 2;\n    }\n}\n"
    Assertion.eq(_keys("[check:x]\nkind = brace_placement\n", {"a.c": source}), ["a.c:8:5"], "invalid brace results")


def JT_indentation_block_switch() -> None:
    """
        Both common switch layouts are accepted; a statement under-indented in a block is not.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"void f(int a)\n{\n    switch (a) {\n    case 1:\n        break;\n    }\n    switch (a) {\n        case 2:\n            break;\n    }\n"
        b"    if (a)\n    a = 3;\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = indentation\nmode = block\n", {"a.c": source}), ["a.c:12:1"], "invalid block indentation")


def JT_naming_words() -> None:
    """
        Names are split on underscores, digits and case changes.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(name_words("searchShortestPath"), ["search", "shortest", "path"], "camelCase not split")
    Assertion.eq(name_words("GET_value2x"), ["get", "value", "x"], "snake/upper not split")


def JT_top_level_items_categories() -> None:
    """
        Top-level items are classified (prototype, typedef, record, extern, definition, macro, conditional).

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"#define A 1\nint f(void);\ntypedef int n_t;\nstruct s;\nextern int e;\nint g = 0;\nstatic inline int h(void)\n{\n    return 0;\n}\n#ifdef X\n#endif\n"
    check: str = "[check:x]\nkind = top_level_items\nforbidden = macro, prototype, typedef, record_declaration, extern_variable, static_inline_function, conditional_directive\n"
    Assertion.eq(_keys(check, {"a.c": source}), ["a.c:1:1", "a.c:2:5", "a.c:3:1", "a.c:4:1", "a.c:5:12", "a.c:7:1", "a.c:11:1", "a.c:12:1"], "invalid categories")


def JT_const_correctness_escapes() -> None:
    """
        A pointer handed to a project function taking a const pointer stays a candidate; other escapes do not.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"int show(char const *s);\n"
        b"int a(char *p)\n{\n    return show(p);\n}\n"
        b"int b(char *p)\n{\n    return unknown(p);\n}\n"
        b"char *c(char *p)\n{\n    return p;\n}\n"
        b"void d(int *p)\n{\n    p->x = 1;\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = const_correctness\n", {"a.c": source}), ["a.c:2:13"], "invalid const candidates")


def JT_spacing_space_before_paren_and_operator_break() -> None:
    """
        `space_before_paren` wants one space before call and declaration parentheses; `operator_break` reports an
        operator at the end of a line.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"int f (int a);\nint g(int a)\n{\n  return f (a) + f(a) +\n    f  (a)\n    && a;\n}\n"
    found = _keys("[check:x]\nkind = spacing\nclasses = space_before_paren\n", {"a.c": source})
    Assertion.eq(found, ["a.c:2:6", "a.c:4:19", "a.c:5:8"], "invalid space_before_paren")
    found = _keys("[check:x]\nkind = spacing\nclasses = operator_break\n", {"a.c": source})
    Assertion.eq(found, ["a.c:4:23"], "invalid operator_break")


def JT_braces_own_line_and_no_cuddle() -> None:
    """
        `open_line = own` wants opening brackets alone on their line (one-line records accepted); `cuddle = false`
        wants closing brackets alone, even before `else` / `while`; the defaults keep the K&R placement.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"struct a { int x; };\nstruct b {\n  int y; };\nvoid f(int x)\n{\n  if (x) {\n    x++;\n  } else\n    {\n      x--;\n    }\n}\n"
    found = _keys("[check:x]\nkind = brace_placement\nopen_line = own\ncuddle = false\n", {"a.c": source})
    Assertion.eq(found, ["a.c:2:10", "a.c:3:10", "a.c:6:10", "a.c:8:3"], "invalid own-line braces")
    found = _keys("[check:x]\nkind = brace_placement\n", {"a.c": source})
    Assertion.eq(found, ["a.c:1:10", "a.c:1:19", "a.c:3:10", "a.c:9:5"], "default placement changed")


def JT_indentation_gnu_levels() -> None:
    """
        `brace_levels` indents the braces of control bodies by one level; `split_heads` accepts a function name and
        a record bracket at the level of their declaration.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"struct p\n{\n  int x;\n};\nint\nf (int x)\n{\n  if (x)\n    {\n      x++;\n    }\n  while (x)\n  {\n    x--;\n  }\n  return x;\n}\n"
    check: str = "[check:x]\nkind = indentation\nmode = block\nunit = 2\nbrace_levels = 1\nsplit_heads = true\n"
    Assertion.eq(_keys(check, {"a.c": source}), ["a.c:13:1", "a.c:14:1", "a.c:15:1"], "invalid gnu levels")
    Assertion(len(_keys("[check:x]\nkind = indentation\nmode = block\nunit = 2\n", {"a.c": source})) > 3, "defaults accept gnu levels")


def JT_node_forbid_gnu_fields() -> None:
    """
        Virtual fields `if_branch`, `has_else`, `split_else_if`, `condition_of`, `line_count`,
        `defines_struct_tag`, `declares_function`, `after_function_definition` and `has_type`.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"struct s { int a; } v;\nstruct t { int a; };\nint a,\n  b;\nint f (void)\n{\n  int c;\n\n"
        b"  if (a)\n    if (b) c = 1; else c = 2;\n  else\n    if ((c = 3)) c = 4;\n  while ((c = 5))\n    c = 6;\n  return c;\n}\nint g (void);\nh (void)\n{\n  return 0;\n}\n"
    )
    files: dict[str, bytes] = {"a.c": source}
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = if_statement\npattern.fields = if_branch=then, has_else=true\n", files), ["a.c:10:5"], "if_branch")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = if_statement\npattern.fields = split_else_if=true\n", files), ["a.c:12:5"], "split_else_if")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = assignment_expression\npattern.fields = condition_of=if_statement\n", files), ["a.c:12:10"], "condition_of")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = declaration\npattern.fields = line_count>1\n", files), ["a.c:3:1"], "line_count")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = declaration\npattern.fields = defines_struct_tag=true, declarator_count>0\n", files), ["a.c:1:1"], "defines_struct_tag")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = declaration\npattern.fields = declares_function=true, after_function_definition=true\n", files), ["a.c:17:1"], "after_function_definition")
    Assertion.eq(_keys("[check:x]\nkind = node_forbid\nnode = function_definition\npattern.fields = has_type=false\n", files), ["a.c:18:1"], "has_type")


def JT_column_one_items() -> None:
    """
        `column_one` checks function names and braces, file-scope record braces (one-line bodies and nested records
        excluded) and openers in column one inside function bodies.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"struct a { int x; };\nstruct b {\n  int y;\n  };\nint\nf (void)\n{\n  struct c {\n    int z;\n  } v;\n(void) v;\n  return 0;\n}\nint g (void)\n  {\n    return 1;\n  }\n"
    found = _keys("[check:x]\nkind = column_one\nitems = function_name, function_brace, record_braces, function_body_openers\n", {"a.c": source})
    Assertion.eq(found, ["a.c:2:10", "a.c:4:3", "a.c:11:1", "a.c:14:5", "a.c:15:3"], "invalid column_one")


def JT_comment_primitives() -> None:
    """
        `token_regex`, `preceding_comment`, `header_comment` and `sentence_start` on comments and strings.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"/* Helpers. this is it.  */\n/* Counter.  */\nint n;\nint m;\nint\nf (void)\n{\n  static int s;\n  return n ? 1 : \"/tmp\"[0];\n}\n"
    Assertion.eq(_keys("[check:x]\nkind = token_regex\nkinds = string\npattern = /tmp\n", {"a.c": source}), ["a.c:9:19"], "token_regex string")
    Assertion.eq(_keys("[check:x]\nkind = token_regex\nkinds = comment\npattern = \\. (?=[a-z])\n", {"a.c": source}), ["a.c:1:11"], "token_regex comment")
    Assertion.eq(_keys("[check:x]\nkind = preceding_comment\nitems = function_definition, file_scope_variable, static_local_variable\n", {"a.c": source}), ["a.c:4:1", "a.c:5:1", "a.c:8:3"], "preceding_comment")
    Assertion.eq(_keys("[check:x]\nkind = header_comment\nmode = present\n", {"a.c": source, "b.c": b"int x;\n"}), ["b.c:1:1"], "header present")
    Assertion.eq(_keys("[check:x]\nkind = header_comment\nmode = file_name\n", {"a.c": source, "b.c": b"int x;\n", "c.c": b"/* c.c -- c.  */\n"}), ["a.c:1:1"], "header file_name")
    Assertion.eq(_keys("[check:x]\nkind = sentence_start\n", {"a.c": source + b"/* n is set. e.g. counted.  */\n"}), ["a.c:1:13"], "sentence_start")


def JT_conditional_comments_modes() -> None:
    """
        `conditional_comments`: missing comments of long or nested `#endif`, of every `#else`, and the stated sense.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"#ifdef A\nint a;\n#endif\n#ifndef B\n#else\n#endif /* B */\n#if C\n#if D\n#endif /* D */\n#endif /* not C */\n"
    Assertion.eq(_keys("[check:x]\nkind = conditional_comments\nmode = endif\n", {"a.c": source}), [], "short endif")
    Assertion.eq(_keys("[check:x]\nkind = conditional_comments\nmode = endif\nshort_lines = 0\n", {"a.c": source}), ["a.c:3:1"], "long endif")
    Assertion.eq(_keys("[check:x]\nkind = conditional_comments\nmode = else\n", {"a.c": source}), ["a.c:5:1"], "else")
    Assertion.eq(_keys("[check:x]\nkind = conditional_comments\nmode = sense\n", {"a.c": source}), ["a.c:10:1"], "sense")


def JT_result_and_free_primitives() -> None:
    """
        `result_checked` accepts tested, returned and later-tested results; `freed_block_use` reports reads through
        a freed pointer until it is assigned again.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"void *f (int n)\n{\n  char *p = malloc (n);\n  char *q;\n  char *r = malloc (n);\n\n"
        b"  if (!p)\n    return 0;\n  if ((q = malloc (n)) == 0)\n    return 0;\n  malloc (n);\n  use (malloc (n));\n"
        b"  free (p);\n  q = p->next;\n  p = q;\n  q = p->next;\n  return malloc (n);\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = result_checked\nfunctions = malloc\n", {"a.c": source}), ["a.c:5:13", "a.c:11:3", "a.c:12:8"], "result_checked")
    Assertion.eq(_keys("[check:x]\nkind = freed_block_use\n", {"a.c": source}), ["a.c:14:7"], "freed_block_use")


def JT_scope_and_cast_primitives() -> None:
    """
        `shadowing` (same file and project globals), `static_written` and `pointer_integer_cast`.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {
        "a.c": b"int total = 1;\nstatic int fixed = 2;\nint f (int total)\n{\n  int shared = total + fixed;\n  int *p = &shared;\n\n  total++;\n  return (long) p + (int) &shared + (unsigned) shared + (uintptr_t) p;\n}\n",
        "b.c": b"int shared;\n",
    }
    Assertion.eq(_keys("[check:x]\nkind = shadowing\n", files), ["a.c:3:12", "a.c:5:7"], "shadowing")
    Assertion.eq(_keys("[check:x]\nkind = static_written\n", files), ["a.c:1:5"], "static_written")
    Assertion.eq(_keys("[check:x]\nkind = pointer_integer_cast\n", files), ["a.c:9:10", "a.c:9:21"], "pointer_integer_cast")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the layout, structure, naming and heuristic primitives.
JTT_JCCS_RULES_Primitives_Extended: JarTest = JarTest()
JTT_JCCS_RULES_Primitives_Extended.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Primitives_Extended.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Primitives_Extended))
