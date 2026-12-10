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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the layout, structure, naming and heuristic primitives.
JTT_JCCS_RULES_Primitives_Extended: JarTest = JarTest()
JTT_JCCS_RULES_Primitives_Extended.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Primitives_Extended.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Primitives_Extended))
