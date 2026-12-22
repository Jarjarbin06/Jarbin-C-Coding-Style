from jarbin_toolkit_jartest import JarTest, Assertion

from sources.fixers.comments import MoveBodyComment
from sources.fixers.model import FixContext
from sources.fixers.statements import LogicToIf, MoveDeclarationUp, SplitAssignments, SplitRecordDeclaration, TernaryToIf, move_lines
from sources.fixers.verify import token_permutation
from tests.JT.FIXERS.JT_FIXERS_JCCS_Tokens import context_of, proposed, stable
from tests.JT.helpers import suite_exit_code


# Rules of the statement and comment movers of plan 28 M6 (V-09, V-30 to V-32, V-34, V-37, V-52).
GNU_FORM_FEEDS: tuple[str, ...] = ("jccs:gnu/global_scope/form_feeds",)
EPITECH_TERNARY: tuple[str, ...] = ("jccs:epitech/control_structures/ternary_operators",)
EPITECH_LINES: tuple[str, ...] = ("jccs:epitech/layout_inside_a_function_scope/code_line_content",)
LINUX_LINES: tuple[str, ...] = ("jccs:linux/layout_inside_a_function_scope/code_line_content",)
GNU_EXTERNAL: tuple[str, ...] = ("jccs:gnu/global_scope/external_declarations",)
GNU_EXTERN: tuple[str, ...] = ("jccs:gnu/layout_inside_a_function_scope/extern_declarations",)
GNU_RECORDS: tuple[str, ...] = ("jccs:gnu/variables_and_types/structure_declarations",)
EPITECH_COMMENTS: tuple[str, ...] = ("jccs:epitech/functions/comments_inside_a_function",)

# Opening of the Epitech functions of the tests (four-space indentation).
EPITECH_HEAD: str = "void pick(int a, int b)\n{\n    int c;\n    int d;\n\n"

# GNU function before the declarations the tests move.
GNU_ONE: str = "/* Return one.  */\nint\none (void)\n{\n  return 1;\n}\n"


def JT_movers_place_form_feed() -> None:
    """
        V-09: a form feed outside a function goes alone on its line, one inside a function is removed (a line of
        layout emptied or deleted, a gap kept as a space); form feeds in strings, comments and directives, and a line
        with two, are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    stable(GNU_FORM_FEEDS, "/* a.c -- pages.  */\n\n\f/* Page two.  */\n\nint\ntwo (void)\n{\n  int x = 2;\n\n\f\n  return x;\n}\n",
           "/* a.c -- pages.  */\n\n\f\n/* Page two.  */\n\nint\ntwo (void)\n{\n  int x = 2;\n\n  return x;\n}\n", "rule example")
    stable(GNU_FORM_FEEDS, "int a;  \f int b;\n", "int a;\n\f\nint b;\n", "code on both sides")
    stable(GNU_FORM_FEEDS, "int a;\n  \f\n", "int a;\n\f\n", "indented form feed")
    stable(GNU_FORM_FEEDS, "int\ntwo (void)\n{\n  int x = 2;\n\f\n  return\fx;\n}\n", "int\ntwo (void)\n{\n  int x = 2;\n\n  return x;\n}\n", "inside a function")
    stable(GNU_FORM_FEEDS, "int\ntwo (void)\n{\n\f  return 2;\n}\n", "int\ntwo (void)\n{\n  return 2;\n}\n", "in the indentation of a function line")
    for label, source in (
        ("string", "char const *s = \"a\fb\";\n"),
        ("comment", "/* a \f b */\n"),
        ("two form feeds", "\f\f\n"),
        ("directive", "#define A\f1\n"),
    ):
        stable(GNU_FORM_FEEDS, source, source, label)


def JT_movers_ternary_to_if() -> None:
    """
        V-30: a ternary statement becomes an `if` / `else`, a literal arm left out (`if (!(c))` for a literal first
        arm); nested ternaries, comma operands, two literal arms, comments, unbraced bodies and statements over two
        lines are left alone; the proof refuses a changed arm.

        Returns
        ----------
        None
            Nothing.
    """
    stable(EPITECH_TERNARY, EPITECH_HEAD + "    a ? go_there() : check();\n    first() ? second() : 0;\n    (a > b) ? 0 : check();\n}\n",
           EPITECH_HEAD + "    if (a)\n        go_there();\n    else\n        check();\n    if (first())\n        second();\n"
           "    if (!(a > b))\n        check();\n}\n", "both arms, then a literal arm")
    for label, statement in (
        ("nested ternary", "    a ? b ? x() : y() : z();\n"),
        ("comma operand", "    a ? (x(), y()) : z();\n"),
        ("two literal arms", "    a ? 1 : 0;\n"),
        ("comment inside", "    a ? x() /* left */ : y();\n"),
        ("unbraced body", "    if (b)\n        a ? x() : y();\n"),
        ("two lines", "    a ? x()\n        : y();\n"),
    ):
        source: str = EPITECH_HEAD + statement + "}\n"
        stable(EPITECH_TERNARY, source, source, label)
    text: str = EPITECH_HEAD + "    a ? x() : y();\n}\n"
    context: FixContext = context_of(text, 6, 5)
    good: str = proposed(TernaryToIf(), context)
    Assertion(TernaryToIf().proof(context, good), "if refused by the proof")
    Assertion(not TernaryToIf().proof(context, good.replace("y();", "z();")), "changed arm accepted by the proof")


def JT_movers_logic_to_if() -> None:
    """
        V-31: `ok && run();` becomes `if (ok)`, `a || b();` becomes `if (!(a))`, a parenthesized test keeps its
        parentheses; chains of operators, comments and unbraced bodies are left alone; the proof refuses a changed
        test.

        Returns
        ----------
        None
            Nothing.
    """
    stable(EPITECH_LINES, EPITECH_HEAD + "    a && run();\n    b || stop();\n    ((a != b) || (b != 2)) && printf(\"Hello\\n\");\n}\n",
           EPITECH_HEAD + "    if (a)\n        run();\n    if (!(b))\n        stop();\n    if ((a != b) || (b != 2))\n        printf(\"Hello\\n\");\n}\n", "and, or, grouped test")
    for label, statement in (
        ("chain of operators", "    a && b && run();\n"),
        ("comment inside", "    a && /* then */ run();\n"),
        ("unbraced body", "    if (b)\n        a && run();\n"),
    ):
        source: str = EPITECH_HEAD + statement + "}\n"
        stable(EPITECH_LINES, source, source, label)
    text: str = EPITECH_HEAD + "    a && run();\n}\n"
    context: FixContext = context_of(text, 6, 5)
    good: str = proposed(LogicToIf(), context)
    Assertion(LogicToIf().proof(context, good), "if refused by the proof")
    Assertion(not LogicToIf().proof(context, good.replace("if (a)", "if (!a)")), "changed test accepted by the proof")


def JT_movers_split_assignments() -> None:
    """
        V-32: a chain of assignments to names of one type becomes one assignment per line, from the right (Epitech and
        Linux); compound operators, declarations, other types, volatile objects, fields, undeclared names and values
        that increment are left alone; the proof refuses a changed target, and reads the directives after the
        statement (a slice of the tokens) without error.

        Returns
        ----------
        None
            Nothing.
    """
    stable(EPITECH_LINES, EPITECH_HEAD + "    c = d = a + b;\n    a = b = c = 0;\n}\n",
           EPITECH_HEAD + "    d = a + b;\n    c = d;\n    c = 0;\n    b = c;\n    a = b;\n}\n", "two and three targets")
    linux: str = "int main(void)\n{\n\tint a = 0;\n\tint b = 0;\n\n\ta = b = 2;\n\treturn a;\n}\n"
    stable(LINUX_LINES, linux, linux.replace("\ta = b = 2;\n", "\tb = 2;\n\ta = b;\n"), "Linux tabs")
    for label, declarations, statement in (
        ("compound operator", "    int c;\n    int d;\n", "    c += d = 0;\n"),
        ("declaration", "    int d;\n", "    int c = d = 0;\n"),
        ("other type", "    int c;\n    long d;\n", "    c = d = 0;\n"),
        ("volatile object", "    int c;\n    volatile int d;\n", "    c = d = 0;\n"),
        ("undeclared name", "    int c;\n", "    c = g = 0;\n"),
        ("increment in the value", "    int c;\n    int d;\n", "    c = d = a++;\n"),
    ):
        source: str = "void pick(int a, int b)\n{\n" + declarations + "\n" + statement + "}\n"
        stable(EPITECH_LINES, source, source, label)
    field: str = "void pick(struct s *p, int b)\n{\n    int c;\n\n    c = p->x = 0;\n}\n"
    stable(EPITECH_LINES, field, field, "field")
    text: str = EPITECH_HEAD + "    c = d = 0;\n}\n"
    context: FixContext = context_of(text, 6, 9)
    good: str = proposed(SplitAssignments(), context)
    Assertion(SplitAssignments().proof(context, good), "split refused by the proof")
    Assertion(not SplitAssignments().proof(context, good.replace("c = d;", "c = a;")), "changed target accepted by the proof")
    directives: str = text + "\n#define SIZE  (2)\n#define WIDE \\\n    (3)\n"
    context = context_of(directives, 6, 9)
    good = proposed(SplitAssignments(), context)
    Assertion(SplitAssignments().proof(context, good), "split refused with directives after the statement (token slice, plan 36)")


def JT_movers_move_declaration_up() -> None:
    """
        V-34: a function declaration after a definition, and an extern or function declaration in a function, move
        before the first definition, above its comment, joining the declarations there; a comment on the declaration,
        a directive or a type between, a collision and a static declaration in a function are left alone; the proof
        refuses a changed declaration.

        Returns
        ----------
        None
            Nothing.
    """
    stable(GNU_EXTERNAL, GNU_ONE + "\nstatic int helper (int value);\n", "static int helper (int value);\n\n" + GNU_ONE, "after a definition")
    stable(GNU_EXTERNAL, "int first (void);\n\n" + GNU_ONE + "\nint helper (int value);\n\n" + GNU_ONE.replace("one", "two"),
           "int first (void);\nint helper (int value);\n\n" + GNU_ONE + "\n" + GNU_ONE.replace("one", "two"), "joins the declarations")
    trace: str = "/* Trace.  */\nint\ntrace (int value)\n{\n  extern int verbose;\n  int helper (int value);\n\n  return verbose ? helper (value) : value;\n}\n"
    stable(GNU_EXTERN, trace, "extern int verbose;\nint helper (int value);\n\n/* Trace.  */\nint\ntrace (int value)\n{\n  return verbose ? helper (value) : value;\n}\n",
           "out of a function")
    for label, source in (
        ("comment above", GNU_ONE + "\n/* Helper.  */\nstatic int helper (int value);\n"),
        ("directive between", GNU_ONE + "\n#define SIZE 2\nint helper (int value[SIZE]);\n"),
        ("type declared between", GNU_ONE + "\nstruct point { int x; };\nint area (struct point *p);\n"),
        ("collision at file scope", "int helper;\n\n" + GNU_ONE + "\nint helper (int value);\n"),
        ("static in a function", "/* Trace.  */\nint\ntrace (int value)\n{\n  static int helper (int);\n\n  return helper (value);\n}\n"),
        ("local of the same name", "/* Trace.  */\nint\ntrace (int value)\n{\n  int verbose = 1;\n\n  {\n    extern int verbose;\n\n    return verbose;\n  }\n}\n"),
    ):
        rules: tuple[str, ...] = GNU_EXTERNAL if "Return one" in source else GNU_EXTERN
        stable(rules, source, source, label)
    text: str = GNU_ONE + "\nint helper (int value);\n"
    context: FixContext = context_of(text, 8, 1)
    good: str = proposed(MoveDeclarationUp(), context)
    Assertion.eq(good, "int helper (int value);\n\n" + GNU_ONE, "proposed move")
    Assertion(MoveDeclarationUp().proof(context, good), "move refused by the proof")
    Assertion(not MoveDeclarationUp().proof(context, good.replace("int value", "long value", 1)), "changed declaration accepted by the proof")
    Assertion.eq(move_lines(context, 8, 8, 1, indent="  ", suffix="\n")[0].replacement, "  int helper (int value);\n\n", "moved line reindented")


def JT_movers_split_record_declaration() -> None:
    """
        V-37: the structure tag is declared apart from the typedef or the variables, the words before the tag moving
        to the second declaration; a comment, declarators on another line and anonymous records are left alone; the
        proof refuses a changed declarator.

        Returns
        ----------
        None
            Nothing.
    """
    stable(GNU_RECORDS, "/* Point.  */\ntypedef struct point\n{\n  int x, y;\n} point_t;\n\nstatic struct size { int w, h; } origin, *other;\n",
           "/* Point.  */\nstruct point\n{\n  int x, y;\n};\ntypedef struct point point_t;\n\nstruct size { int w, h; };\nstatic struct size origin, *other;\n",
           "typedef and variables")
    for label, source in (
        ("comment before the declarators", "struct size { int w; } /* the one */ origin;\n"),
        ("declarators on another line", "struct size { int w; }\norigin;\n"),
        ("anonymous record", "struct { int w; } origin;\n"),
    ):
        stable(GNU_RECORDS, source, source, label, "a.h")
    text: str = "struct size { int w; } origin;\n"
    context: FixContext = context_of(text, 1, 1, path="a.h")
    good: str = proposed(SplitRecordDeclaration(), context)
    Assertion.eq(good, "struct size { int w; };\nstruct size origin;\n", "proposed split")
    Assertion(SplitRecordDeclaration().proof(context, good), "split refused by the proof")
    Assertion(not SplitRecordDeclaration().proof(context, good.replace("size origin", "size other")), "changed declarator accepted by the proof")


def JT_movers_move_body_comment() -> None:
    """
        V-52: full-line comments of a body move above the function, after its comment and in order, losing the body
        indentation, without leaving a blank line twice; end-of-line comments, comments before code, commented-out
        code, comments in directives and block comments less indented than their first line are left alone; the proof
        refuses a changed comment.

        Returns
        ----------
        None
            Nothing.
    """
    stable(EPITECH_COMMENTS, "/* Returns the answer. */\nint get_answer(void)\n{\n    // the answer\n    int a = 42;\n\n    /* first\n       second */\n\n    return a;\n}\n",
           "/* Returns the answer. */\n// the answer\n/* first\n   second */\nint get_answer(void)\n{\n    int a = 42;\n\n    return a;\n}\n",
           "two comments in order")
    stable(EPITECH_COMMENTS, "int get(void)\n{\n    // only\n\n    return 1;\n}\n", "// only\nint get(void)\n{\n    return 1;\n}\n", "no blank line after the bracket")
    for label, body in (
        ("end-of-line comment", "    return 42; /* always */\n"),
        ("comment before code", "    /* why */ return 42;\n"),
        ("commented-out code", "    // return 41;\n    return 42;\n"),
        ("comment in a directive", "#define ANSWER 42 /* the answer */\n    return ANSWER;\n"),
        ("less indented block comment", "    /* first\n second */\n    return 42;\n"),
    ):
        source: str = "int get_answer(void)\n{\n" + body + "}\n"
        stable(EPITECH_COMMENTS, source, source, label)
    text: str = "int get(void)\n{\n    // only\n    return 1;\n}\n"
    context: FixContext = context_of(text, 3, 5)
    good: str = proposed(MoveBodyComment(), context)
    Assertion.eq(good, "// only\nint get(void)\n{\n    return 1;\n}\n", "proposed move")
    Assertion(MoveBodyComment().proof(context, good), "move refused by the proof")
    Assertion(not MoveBodyComment().proof(context, good.replace("// only", "// other")), "changed comment accepted by the proof")
    Assertion(token_permutation("a;\n    /* x\n       y */\n", "/* x\n   y */\na;\n", ("comment_layout_only",)), "reindented comment refused")
    Assertion(not token_permutation("a;\n    /* x\n       y */\n", "/* x\n   y */\na;\n"), "reindented comment accepted without the layout proof")
    Assertion(not token_permutation("a;b;", "b;a;", ("unknown",)), "unknown stream proof accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the statement and comment movers of plan 28 M6 (sources/fixers/statements.py, text.py, comments.py).
JTT_JCCS_FIXERS_Movers: JarTest = JarTest()
JTT_JCCS_FIXERS_Movers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Movers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Movers))
