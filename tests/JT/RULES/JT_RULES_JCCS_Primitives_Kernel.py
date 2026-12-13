from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import build_plan
from sources.engine.runner import run_plan
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import RuleDefinitionError, load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


def _rule_text(checks: str, applies_to: str = "c, h") -> str:
    """
        Text of a one-rule file around some `[check:*]` sections.

        Parameters
        ----------
        checks : str
            `[check:*]` sections.
        applies_to : str
            File kinds of the rule.

        Returns
        ----------
        str
            The rule file.
    """
    return f"[rule]\nschema = 2\nid = demo/sample\nseverity = minor\napplies_to = {applies_to}\n{checks}"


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
    rule = load_rule_text(_rule_text(checks, applies_to), "demo", "sample")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/sample",))
    result = run_plan(plan, build_project_context(files))
    diagnostics: list[Diagnostic] = [item for item in result.diagnostics if item.rule_id == "project:demo/sample"]
    return sorted(f"{item.location.path}:{item.location.line}:{item.location.column}" for item in diagnostics)


def JT_tab_indentation_spaces() -> None:
    """
        `spaces` accepts tabs followed by alignment spaces, and reports a space before a tab or a whole tab width of
        spaces; comments are not checked.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"int f(int a,\n       int b)\n{\n\treturn a +\n\t       b;\n        a++;\n \treturn 0;\n"
        b"\t/*\n\t * comment\n\t */\n}\n"
    )
    found = _keys("[check:x]\nkind = tab_indentation\nmode = spaces\n", {"a.c": source})
    Assertion.eq(found, ["a.c:6:1", "a.c:7:1"], "invalid spaces results")
    found = _keys("[check:x]\nkind = tab_indentation\nmode = spaces\ntab_width = 4\n", {"a.c": source})
    Assertion.eq(found, ["a.c:2:1", "a.c:5:2", "a.c:6:1", "a.c:7:1"], "tab width not used")


def JT_tab_indentation_levels() -> None:
    """
        `levels` aligns case labels (and stacked labels) with their switch, skips goto labels, and wants
        continuation lines to the right of their statement.

        Returns
        ----------
        None
            Nothing.
    """
    good: bytes = (
        b"int f(int a,\n\tint b)\n{\n\tswitch (a) {\n\tcase 1:\n\tcase 2:\n\t\tb++;\n\t\tbreak;\n\tdefault:\n\t\tbreak;\n\t}\n"
        b"\tif (a &&\n\t    b)\n\t\tgoto out;\nout:\n\treturn b;\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = tab_indentation\nmode = levels\n", {"a.c": good}), [], "kernel layout reported")
    bad: bytes = b"int f(int a)\n{\n\tswitch (a) {\n\t\tcase 1:\n\t\tbreak;\n\t}\n\tif (a &&\n\tb)\n\t\t\treturn 1;\n  return 0;\n}\n"
    Assertion.eq(_keys("[check:x]\nkind = tab_indentation\nmode = levels\n", {"a.c": bad}), ["a.c:10:1", "a.c:4:1", "a.c:8:1", "a.c:9:1"], "invalid levels results")


def JT_tab_indentation_depth() -> None:
    """
        `depth` counts indentation levels: an else-if chain stays at one level, a fourth level is reported once per
        block.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"void f(int a)\n{\n\tif (a)\n\t\ta--;\n\telse if (a > 1)\n\t\ta++;\n\telse if (a > 2)\n\t\ta = 0;\n"
        b"\twhile (a) {\n\t\tif (a) {\n\t\t\tfor (;;) {\n\t\t\t\ta--;\n\t\t\t\ta++;\n\t\t\t}\n\t\t}\n\t}\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = tab_indentation\nmode = depth\n", {"a.c": source}), ["a.c:12:5"], "invalid depth results")
    Assertion.eq(_keys("[check:x]\nkind = tab_indentation\nmode = depth\nmax = 4\n", {"a.c": source}), [], "max not used")


def JT_token_gap() -> None:
    """
        `token_gap` checks punctuators by text and operators of nodes, accepts line breaks, skips directives and
        refuses a check with nothing to do.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = b"#define X ( 1 )\nint f(struct s *p)\n{\n\treturn g( p->a, p . b,\n\t\t p->c );\n}\n"
    found = _keys("[check:x]\nkind = token_gap\nvalues = (\nafter = none\n", {"a.c": source})
    Assertion.eq(found, ["a.c:4:10"], "invalid opening parenthesis results")
    found = _keys("[check:x]\nkind = token_gap\nvalues = )\nbefore = none\n", {"a.c": source})
    Assertion.eq(found, ["a.c:5:9"], "invalid closing parenthesis results")
    found = _keys("[check:x]\nkind = token_gap\nnode = member_expression\nbefore = none\nafter = none\n", {"a.c": source})
    Assertion.eq(found, ["a.c:4:20"], "invalid member results")
    expect_error(RuleDefinitionError, _keys, "[check:x]\nkind = token_gap\nafter = none\n", {"a.c": source})
    expect_error(RuleDefinitionError, _keys, "[check:x]\nkind = token_gap\nvalues = (\n", {"a.c": source})


def JT_brace_usage() -> None:
    """
        `brace_usage` reports braces around lone statements, branches without braces next to branches that need
        them, and loops whose body is a control statement; comments and multi-statement blocks keep their braces.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"void f(int a)\n{\n\tif (a) {\n\t\tg();\n\t}\n\tif (a) {\n\t\tg();\n\t\th();\n\t} else\n\t\th();\n"
        b"\tif (a) {\n\t\t/* why */\n\t\tg();\n\t}\n\twhile (a) {\n\t\ta--;\n\t}\n\tfor (;;)\n\t\tif (a)\n\t\t\tbreak;\n"
        b"\tdo {\n\t\ta++;\n\t} while (a);\n\tif (a)\n\t\tg();\n\telse if (a > 1) {\n\t\th();\n\t} else {\n\t\tg();\n\t}\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = brace_usage\naspect = unnecessary\n", {"a.c": source}), ["a.c:15:12", "a.c:26:18", "a.c:3:9"], "invalid unnecessary results")
    Assertion.eq(_keys("[check:x]\nkind = brace_usage\naspect = all_arms\n", {"a.c": source}), ["a.c:10:3"], "invalid all_arms results")
    Assertion.eq(_keys("[check:x]\nkind = brace_usage\naspect = loop_body\n", {"a.c": source}), ["a.c:19:3"], "invalid loop_body results")


def JT_block_comment() -> None:
    """
        `block_comment` checks multi-line comments only, accepts the kernel-doc opening, and checks only the
        selected parts.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"/* one line */\n/**\n * doc\n */\nint a;\n/* text\n * more\n */\nint b;\n/*\n * text\n   more\n */\n"
        b"int c;\n/*\n * text */\nint d;\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = block_comment\n", {"a.c": source}), ["a.c:12:1", "a.c:16:1", "a.c:6:1"], "invalid comment results")
    Assertion.eq(_keys("[check:x]\nkind = block_comment\nparts = closing\n", {"a.c": source}), ["a.c:16:1"], "parts not used")


def JT_prototype_form() -> None:
    """
        `prototype_form` reports unnamed parameters and extern on prototypes, never on macro calls, `void`,
        definitions or extern variables.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"extern int x;\nextern int f(int a);\nint g(int, char *name);\nint h(void);\nint k(const char *fmt, ...);\n"
        b"int g(int a, char *name)\n{\n\treturn a;\n}\nEXPORT_SYMBOL(g);\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = prototype_form\naspect = extern\n", {"a.c": source}), ["a.c:2:1"], "invalid extern results")
    Assertion.eq(_keys("[check:x]\nkind = prototype_form\naspect = parameter_names\n", {"a.c": source}), ["a.c:3:7"], "invalid parameter names results")


def JT_typedef_kind() -> None:
    """
        `typedef_kind` tells structures, unions, enums, data pointers, function pointers and other types apart.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"typedef struct s s_t;\ntypedef union u u_t;\ntypedef enum e e_t;\ntypedef struct s *sp_t;\n"
        b"typedef int (*cb_t)(int);\ntypedef unsigned long flags_t;\n"
    )
    found = _keys("[check:x]\nkind = typedef_kind\nkinds = struct, pointer\n", {"a.h": source})
    Assertion.eq(found, ["a.h:1:18", "a.h:4:19"], "invalid struct and pointer results")
    found = _keys("[check:x]\nkind = typedef_kind\nkinds = union, enum, function_pointer, other\n", {"a.h": source})
    Assertion.eq(found, ["a.h:2:17", "a.h:3:16", "a.h:5:15", "a.h:6:23"], "invalid other results")


def JT_bool_value() -> None:
    """
        `bool_value` reports 0 and 1 or `!!` given to booleans (initializers, assignments, returns of boolean
        functions) and boolean members, never integers or pointers.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"bool on = 1;\nint count = 1;\nstruct s {\n\tbool flag;\n\tbool *ptr;\n};\n"
        b"bool f(bool b, int n)\n{\n\tbool *p = 0;\n\n\tb = 0;\n\tn = 1;\n\ton = !!n;\n\treturn 1;\n}\n"
        b"int g(void)\n{\n\treturn 1;\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = bool_value\naspect = integer_value\n", {"a.c": source}), ["a.c:11:6", "a.c:14:9", "a.c:1:11"], "invalid integer results")
    Assertion.eq(_keys("[check:x]\nkind = bool_value\naspect = double_negation\n", {"a.c": source}), ["a.c:13:7"], "invalid double negation results")
    Assertion.eq(_keys("[check:x]\nkind = bool_value\naspect = field\n", {"a.c": source}), ["a.c:4:7"], "invalid field results")


def JT_asm_template() -> None:
    """
        `asm_template` reads the template of every spelling of the keyword, after its qualifiers and before the
        first colon, and measures its size.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"void f(void)\n{\n\t__asm__ __volatile__(\"a\\n\\t\"\n\t\t\"b\" : \"=r\" (x));\n\tasm(\"a\\nb\");\n"
        b"\tasm goto(\"a\\n\\t\" \"b\" :::: out);\nout:\n\treturn;\n}\n"
    )
    found = _keys("[check:x]\nkind = asm_template\naspect = one_instruction_per_string\n", {"a.c": source})
    Assertion.eq(found, ["a.c:5:6", "a.c:6:19"], "invalid template results")
    found = _keys("[check:x]\nkind = asm_template\naspect = size\nmax = 1\n", {"a.c": source})
    Assertion.eq(found, ["a.c:3:23", "a.c:6:11"], "invalid size results")


def JT_split_string_and_export() -> None:
    """
        `split_string` reports strings broken across lines; `export_placement` wants the export of a function of
        the file on the line after it, and ignores exports of variables.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"int v;\nEXPORT_SYMBOL(v);\nint f(void)\n{\n\tpr_info(\"a\" \"b\");\n\tpr_info(\"a\"\n\t\t\"b\");\n\treturn 0;\n}\n"
        b"EXPORT_SYMBOL(f);\nint g(void)\n{\n\treturn 0;\n}\n\nEXPORT_SYMBOL_GPL(g);\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = split_string\n", {"a.c": source}), ["a.c:6:10"], "invalid split string results")
    found = _keys("[check:x]\nkind = export_placement\nmacros = EXPORT_SYMBOL\\w*\n", {"a.c": source})
    Assertion.eq(found, ["a.c:16:1"], "invalid export results")


def JT_exported_kernel_doc() -> None:
    """
        `preceding_comment` with the `exported_function` items reports the exported functions only, and with
        `opener` it wants a comment starting with it (kernel-doc `/**`); `exported_function` needs `export_macros`.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"/**\n * a() - Do a.\n */\nint a(void)\n{\n\treturn 0;\n}\nEXPORT_SYMBOL(a);\n\n"
        b"/* Do b. */\nint b(void)\n{\n\treturn 0;\n}\nEXPORT_SYMBOL_GPL(b);\n\n"
        b"int c(void)\n{\n\treturn 0;\n}\nEXPORT_SYMBOL(c);\n\n"
        b"int d(void)\n{\n\treturn 0;\n}\n"
    )
    checks: str = "[check:x]\nkind = preceding_comment\nitems = exported_function\nexport_macros = EXPORT_SYMBOL\\w*\n"
    Assertion.eq(_keys(checks + "opener = /**\n", {"a.c": source}), ["a.c:11:1", "a.c:17:1"], "invalid kernel-doc results")
    Assertion.eq(_keys(checks, {"a.c": source}), ["a.c:17:1"], "any comment not accepted without opener")
    expect_error(RuleDefinitionError, _keys, "[check:x]\nkind = preceding_comment\nitems = exported_function\n", {"a.c": source})


def JT_specifier_body() -> None:
    """
        `specifier_body` counts lines of code (not blank or comment lines) of functions with the specifier only.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"static inline int a(int x)\n{\n\t/* note */\n\tx++;\n\n\treturn x;\n}\n"
        b"static inline int b(int x)\n{\n\tx++;\n\tx++;\n\treturn x;\n}\n"
        b"static int c(int x)\n{\n\tx++;\n\tx++;\n\treturn x;\n}\n"
    )
    found = _keys("[check:x]\nkind = specifier_body\nspecifier = inline\nmax = 2\n", {"a.h": source})
    Assertion.eq(found, ["a.h:8:1"], "invalid inline results")


def JT_macro_shape() -> None:
    """
        `macro_shape` tells wrapped from unwrapped statements, finds control flow, unused parameters, void casts,
        unparenthesized constant expressions and parameters.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"#define A(x) do { f(x); g(x); } while (0)\n"
        b"#define B(x) f(x); g(x)\n"
        b"#define C(x) ({ int r = f(x); r; })\n"
        b"#define D int d;\n"
        b"#define E(x) do { if (f(x)) return -1; } while (0)\n"
        b"#define F(x, y) f(x)\n"
        b"#define G(x) do { (void)(x); } while (0)\n"
        b"#define H 1 << 2\n"
        b"#define I (1 << 2)\n"
        b"#define J(x) (x * 2)\n"
        b"#define K(x) ((x)->x + #x)\n"
        b"#define L (-1)\n"
        b"#define M -1\n"
    )
    cases: dict[str, list[str]] = {
        "multiple_statements": ["a.h:2:1"],
        "control_flow": ["a.h:5:1"],
        "unused_parameters": ["a.h:6:1"],
        "void_cast": ["a.h:7:1"],
        "constant_parentheses": ["a.h:13:1", "a.h:8:1"],
        "parameter_parentheses": ["a.h:10:1"],
    }
    for aspect, expected in cases.items():
        Assertion.eq(_keys(f"[check:x]\nkind = macro_shape\naspect = {aspect}\n", {"a.h": source}), expected, f"invalid {aspect} results")


def JT_conditional_block() -> None:
    """
        `conditional_block` reports conditionals inside function bodies, and long blocks whose `#endif` has no
        comment.

        Returns
        ----------
        None
            Nothing.
    """
    source: bytes = (
        b"#ifdef A\nint a;\nint b;\nint c;\n#endif\n#ifdef B\nint d;\n#endif /* B */\n"
        b"void f(void)\n{\n#if C\n\tg();\n#endif\n}\n"
    )
    Assertion.eq(_keys("[check:x]\nkind = conditional_block\naspect = in_function\n", {"a.c": source}), ["a.c:11:1", "a.c:13:1"], "invalid in_function results")
    found = _keys("[check:x]\nkind = conditional_block\naspect = endif_comment\nmax_lines = 1\n", {"a.c": source})
    Assertion.eq(found, ["a.c:5:1"], "invalid endif results")
    Assertion.eq(_keys("[check:x]\nkind = conditional_block\naspect = endif_comment\n", {"a.c": source}), [], "default limit not used")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the primitives written for the `linux` ruleset (sources/rules/primitives/tabs.py, constructs.py,
# preprocessor.py).
JTT_JCCS_RULES_Primitives_Kernel: JarTest = JarTest()
JTT_JCCS_RULES_Primitives_Kernel.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Primitives_Kernel.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Primitives_Kernel))
