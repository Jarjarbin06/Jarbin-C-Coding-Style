from jarbin_toolkit_jartest import JarTest, Assertion

from sources.fixers.model import FixContext
from sources.fixers.tokens import (
    BoolLiterals,
    DefineToEnum,
    ExplicitInt,
    GnuMessageText,
    IncludeInsteadOfDeclaration,
    JoinString,
    KernelAlloc,
    SplitAsmTemplate,
    StandardKeyword,
    WarnOnce,
    one_literal_changed,
)
from sources.fixers.verify import alias_tokens, same_concatenated_literals
from sources.fixers.engine import FixOutcome
from tests.JT.FIXERS.JT_FIXERS_JCCS_Comments import fix_unsafe
from tests.JT.FIXERS.JT_FIXERS_JCCS_Tokens import LINUX_ALLOCATION, context_of, fixed_files, stable
from tests.JT.helpers import suite_exit_code


# Rules of the token rewrites of plan 28 M6 (V-19, V-29, V-33, V-35, V-36, V-38 to V-42).
LINUX_BOOL: tuple[str, ...] = ("jccs:linux/variables_and_types/bool",)
EPITECH_EXTENSIONS: tuple[str, ...] = ("jccs:epitech/extensions/language_extensions",)
GNU_CONSTANTS: tuple[str, ...] = ("jccs:gnu/header_files/integer_constants",)
GNU_TYPES: tuple[str, ...] = ("jccs:gnu/variables_and_types/explicit_types",)
GNU_MESSAGES: tuple[str, ...] = ("jccs:gnu/advanced/error_messages", "jccs:gnu/advanced/quote_characters")
GNU_SYSTEM: tuple[str, ...] = ("jccs:gnu/advanced/system_functions",)
LINUX_CRASH: tuple[str, ...] = ("jccs:linux/advanced/crashing_the_kernel",)
LINUX_LENGTH: tuple[str, ...] = ("jccs:linux/functions/line_length",)
LINUX_ASM: tuple[str, ...] = ("jccs:linux/global_scope/inline_assembly",)

# Start of the kernel functions of the tests.
KERNEL_HEAD: str = "int run(int n)\n{\n"


def JT_rewrites_kernel_alloc_array() -> None:
    """
        V-19: `kzalloc(n * sizeof(*p), g)` becomes `kzalloc_objs(*p, n, g)` (either factor order, `kmalloc` too), and
        `sizeof(struct foo)` gives `kzalloc_objs(struct foo, n, g)` (plan 36, POLISH-08); three factors, another
        allocator and a comment inside are left alone; the proof needs a healthy file.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "struct foo *alloc_foo(int n)\n{\n"
    tail: str = "\treturn p;\n}\n"
    stable(LINUX_ALLOCATION, head + "\tstruct foo *p = kzalloc(n * sizeof(*p), GFP_KERNEL);\n\n" + tail,
           head + "\tstruct foo *p = kzalloc_objs(*p, n, GFP_KERNEL);\n\n" + tail, "count first")
    stable(LINUX_ALLOCATION, head + "\tstruct foo *p = kmalloc(sizeof(p[0]) * (n + 1), GFP_KERNEL);\n\n" + tail,
           head + "\tstruct foo *p = kmalloc_objs(p[0], (n + 1), GFP_KERNEL);\n\n" + tail, "size first")
    stable(LINUX_ALLOCATION, head + "\tstruct foo *p = kzalloc(n * sizeof(struct foo), GFP_KERNEL);\n\n" + tail,
           head + "\tstruct foo *p = kzalloc_objs(struct foo, n, GFP_KERNEL);\n\n" + tail, "type name")
    for label, call in (
        ("three factors", "kzalloc(2 * n * sizeof(*p), GFP_KERNEL)"),
        ("other allocator", "kvzalloc(n * sizeof(*p), GFP_KERNEL)"),
        ("comment inside", "kzalloc(n /* items */ * sizeof(*p), GFP_KERNEL)"),
    ):
        source: str = head + f"\tstruct foo *p = {call};\n\n" + tail
        stable(LINUX_ALLOCATION, source, source, label)
    text: str = head + "\tstruct foo *p = kzalloc(n * sizeof(*p), GFP_KERNEL);\n\n" + tail
    context: FixContext = context_of(text, 3, 18)
    Assertion(KernelAlloc().proof(context, text.replace("kzalloc(n * sizeof(*p), ", "kzalloc_objs(*p, n, ")), "array form refused by the proof")
    Assertion(not KernelAlloc().proof(context, text.replace("kzalloc(n * sizeof(*p), ", "kzalloc_objs(*p n, ")), "broken call accepted by the proof")


def JT_rewrites_double_negation() -> None:
    """
        V-29: the `!!` given to a bool variable, an assignment to one and a bool return value is removed; a value given
        to an int or to a bool pointer is left alone; the proof refuses another removed token.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "bool ready(int count, int *items)\n{\n\tbool found = !!count;\n\n\tfound = !!items;\n\treturn !!(count + found);\n}\n"
    expected: str = "bool ready(int count, int *items)\n{\n\tbool found = count;\n\n\tfound = items;\n\treturn (count + found);\n}\n"
    stable(LINUX_BOOL, source, expected, "variable, assignment and return")
    kept: str = "int ready(int count)\n{\n\tint found = !!count;\n\n\treturn !!found;\n}\n"
    stable(LINUX_BOOL, kept, kept, "int targets")
    for label, text in (("int variable", "int f(int c)\n{\n\tint x = !!c;\n\n\treturn x;\n}\n"), ("bool pointer", "bool *f(bool *c)\n{\n\tbool *x = !!c;\n\n\treturn x;\n}\n")):
        Assertion.eq(BoolLiterals().propose(context_of(text, 3, 10 if label == "int variable" else 12, {"aspect": "double_negation"})), (), label)
    context: FixContext = context_of("bool a(int c)\n{\n\treturn !!c;\n}\n", 3, 9, {"aspect": "double_negation"})
    Assertion(BoolLiterals().proof(context, "bool a(int c)\n{\n\treturn c;\n}\n"), "removal refused by the proof")
    Assertion(not BoolLiterals().proof(context, "bool a(int c)\n{\n\treturn -c;\n}\n"), "other change accepted by the proof")


def JT_rewrites_standard_keyword() -> None:
    """
        V-33: GNU spellings of standard keywords are written in standard C; `__alignof__` only before a type name; a
        keyword without a twin, a directive and a keyword redefined as a macro are left alone; `alias_tokens` refuses
        another replacement.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "int twice(int *__restrict__ value)\n{\n    __const int size = __alignof__(int);\n    __volatile__ __signed__ char c = 0;\n\n    return *value * size + c;\n}\n"
    expected: str = "int twice(int *restrict value)\n{\n    const int size = _Alignof(int);\n    volatile signed char c = 0;\n\n    return *value * size + c;\n}\n"
    stable(EPITECH_EXTENSIONS, source, expected, "keywords rewritten")
    for label, kept in (
        ("alignof of an expression", "int size(int value)\n{\n    return __alignof__ value;\n}\n"),
        ("no standard twin", "__attribute__((noreturn)) void stop(void);\n"),
        ("inside a directive", "#define INLINE __inline__\n"),
        ("standard name is a macro", "#define restrict __restrict\nint copy(int *__restrict value);\n"),
    ):
        stable(EPITECH_EXTENSIONS, kept, kept, label)
    Assertion(alias_tokens("__inline int f(void);\n", "inline int f(void);\n", {"__inline": "inline"}), "alias refused")
    Assertion(not alias_tokens("__inline int f(void);\n", "static int f(void);\n", {"__inline": "inline"}), "other keyword accepted")
    context: FixContext = context_of("__inline int f(void);\n", 1, 1)
    Assertion(StandardKeyword().proof(context, "inline int f(void);\n"), "fix refused by its proof")


def JT_rewrites_define_to_enum() -> None:
    """
        V-35: an integer constant macro becomes an enum constant, sign kept, parentheses dropped and comment kept;
        suffixes, values beyond int, names used in another directive or another file, conditional definitions,
        headers without a guard and assembly headers are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    guard: str = "#ifndef LIMITS_H\n#define LIMITS_H\n\n{}\n#endif /* LIMITS_H */\n"
    stable(GNU_CONSTANTS, guard.format("#define MAX_LINES 10\n#define MAX_FILES (0x20) /* Files.  */\n#define LOW -3\n"),
           guard.format("enum { MAX_LINES = 10 };\nenum { MAX_FILES = 0x20 }; /* Files.  */\nenum { LOW = -3 };\n"), "guarded header", "limits.h")
    stable(GNU_CONSTANTS, "#define WIDTH 010\n\nint width = WIDTH;\n", "enum { WIDTH = 010 };\n\nint width = WIDTH;\n", "source file, octal value")
    for label, text, path in (
        ("suffix", guard.format("#define BIG 10L\n"), "limits.h"),
        ("beyond int", guard.format("#define BIG 0x80000000\n"), "limits.h"),
        ("tested by #if", guard.format("#define LEVEL 2\n#if LEVEL > 1\nint deep;\n#endif\n"), "limits.h"),
        ("undefined", "#define LEVEL 2\n#undef LEVEL\n", "a.c"),
        ("defined twice", "#ifdef BIG\n#define LEVEL 2\n#else\n#define LEVEL 1\n#endif\n", "a.c"),
        ("no include guard", "#define LEVEL 2\n", "limits.h"),
        ("assembly header", guard.format("#define LEVEL 2\n#ifndef __ASSEMBLY__\nint deep;\n#endif\n"), "limits.h"),
    ):
        stable(GNU_CONSTANTS, text, text, label, path)
    project: dict[str, str] = {"limits.h": guard.format("#define LEVEL 2\n"), "a.c": "#include \"limits.h\"\n#ifdef LEVEL\nint deep;\n#endif\n"}
    Assertion.eq(fixed_files(GNU_CONSTANTS, project)["limits.h"], project["limits.h"], "tested in another file")
    Assertion.eq(DefineToEnum.value_text([]), None, "empty body")
    context: FixContext = context_of("#define N 1\n", 1, 1)
    Assertion(not DefineToEnum().proof(context, "enum { N = 1 ;\n"), "broken enum accepted by the proof")


def JT_rewrites_explicit_int() -> None:
    """
        V-36: `int` written after the specifiers of a declaration and on its own line before a GNU function name; a K&R
        definition, a macro call at file scope and a non-keyword specifier are left alone; the proof refuses another
        added token.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "/* Counter.  */\nstatic counter = 1;\nstatic const *names;\n\n/* Return zero.  */\nzero (void)\n{\n  return 0;\n}\n"
    expected: str = "/* Counter.  */\nstatic int counter = 1;\nstatic const int *names;\n\n/* Return zero.  */\nint\nzero (void)\n{\n  return 0;\n}\n"
    stable(GNU_TYPES, source, expected, "declarations and definition")
    for label, kept in (
        ("K&R definition", "add (a, b)\n     int a;\n     int b;\n{\n  return a + b;\n}\n"),
        ("macro call", "DEFINE_LIST (names);\n"),
    ):
        stable(GNU_TYPES, kept, kept, label)
    context: FixContext = context_of("static x;\n", 1, 1)
    Assertion(ExplicitInt().proof(context, "static int x;\n"), "int refused by the proof")
    Assertion(not ExplicitInt().proof(context, "static long x;\n"), "other type accepted by the proof")


def JT_rewrites_gnu_message_text() -> None:
    """
        V-38: the final period of a message is removed and its grave accent becomes an apostrophe; a period of an
        ellipsis or of a string continued by a splice is left alone; the proof refuses a change outside one literal.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "#include <stdio.h>\n\n/* Report FILE.  */\nvoid\nreport (char const *file)\n{\n"
    stable(GNU_MESSAGES, head + "  fprintf (stderr, \"demo: cannot read `%s'.\\n\", file);\n}\n",
           head + "  fprintf (stderr, \"demo: cannot read '%s'\\n\", file);\n}\n", "period and grave accent")
    for label, kept in (
        ("ellipsis", head + "  printf (\"Processing...\\n\");\n}\n"),
        ("continued string", head + "  printf (\"Processing \\\nthe file.\\n\");\n}\n"),
    ):
        stable(GNU_MESSAGES, kept, kept, label)
    Assertion(one_literal_changed("f(\"a.\");\n", "f(\"a\");\n"), "one literal refused")
    Assertion(not one_literal_changed("f(\"a.\");\n", "g(\"a\");\n"), "other change accepted")
    context: FixContext = context_of("char const *m = \"done.\";\n", 1, 22)
    Assertion.eq(GnuMessageText().propose(context)[0].replacement, "", "period removed")


def JT_rewrites_include_instead_of_declaration() -> None:
    """
        V-39: the own declaration of a system function becomes the include of its header, or is only deleted when an
        earlier include names it; a function not in the table, a K&R declaration, a conditional declaration, a
        function the project defines and a later feature test macro are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    stable(GNU_SYSTEM, "/* Demo.  */\nvoid *malloc (unsigned long n);\n", "/* Demo.  */\n#include <stdlib.h>\n", "header added")
    stable(GNU_SYSTEM, "#include <string.h>\n\nsize_t strlen (char const *s);\n", "#include <string.h>\n\n", "header already included")
    for label, kept in (
        ("K&R declaration", "char *getenv ();\n"),
        ("conditional", "#ifdef OLD\nvoid *malloc (unsigned long n);\n#endif\n"),
        ("feature test macro after", "void *malloc (unsigned long n);\n#define _GNU_SOURCE 1\n"),
        ("project definition", "void *malloc (unsigned long n);\n\nvoid *\nmalloc (unsigned long n)\n{\n  return 0;\n}\n"),
        ("shared line", "void *malloc (unsigned long n); int x;\n"),
    ):
        stable(GNU_SYSTEM, kept, kept, label)
    context: FixContext = context_of("void *malloc (unsigned long n);\n", 1, 7)
    Assertion(not IncludeInsteadOfDeclaration().proof(context, "void *malloc (unsigned long n;\n"), "broken text accepted by the proof")


def JT_rewrites_warn_once() -> None:
    """
        V-40: `WARN_ON(` and `WARN(` become their `_ONCE` forms; a name not called and a project macro without its
        `_ONCE` form are left alone; the proof refuses another replacement.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_CRASH, KERNEL_HEAD + "\tWARN_ON(n < 0);\n\tWARN(n > 9, \"big\");\n\treturn 0;\n}\n",
           KERNEL_HEAD + "\tWARN_ON_ONCE(n < 0);\n\tWARN_ONCE(n > 9, \"big\");\n\treturn 0;\n}\n", "both macros")
    kept: str = "#define WARN_ON(c) report(c)\n\n" + KERNEL_HEAD + "\tWARN_ON(n < 0);\n\treturn 0;\n}\n"
    stable(LINUX_CRASH, kept, kept, "project macro without its once form")
    context: FixContext = context_of(KERNEL_HEAD + "\tWARN_ON(n);\n\treturn 0;\n}\n", 3, 2)
    Assertion(not WarnOnce().proof(context, KERNEL_HEAD + "\tBUG_ON(n);\n\treturn 0;\n}\n"), "other name accepted by the proof")


def JT_rewrites_join_string() -> None:
    """
        V-41: the pieces of a string broken across lines are joined; a hex or octal escape the next piece would
        extend, a macro and a comment between the pieces are left alone; the concatenation proof refuses a changed
        value.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_LENGTH, KERNEL_HEAD + "\tpr_info(\"this message is \"\n\t\t\"split\\n\");\n\treturn 0;\n}\n",
           KERNEL_HEAD + "\tpr_info(\"this message is split\\n\");\n\treturn 0;\n}\n", "two pieces")
    for label, call in (
        ("hex escape", "\tpr_info(\"\\x1\"\n\t\t\"F\");\n"),
        ("octal escape", "\tpr_info(\"\\1\"\n\t\t\"2\");\n"),
        ("macro between", "\tpr_info(\"%\" PRIu64\n\t\t\"\\n\", n);\n"),
        ("comment between", "\tpr_info(\"a\" /* b */\n\t\t\"c\");\n"),
    ):
        source: str = KERNEL_HEAD + call + "\treturn 0;\n}\n"
        stable(LINUX_LENGTH, source, source, label)
    long_text: str = KERNEL_HEAD + "\tpr_info(\"" + "x" * 50 + "\"\n\t\t\"" + "y" * 40 + "\\n\");\n\treturn 0;\n}\n"
    outcome: FixOutcome = fix_unsafe(LINUX_LENGTH, long_text, "a.c")
    Assertion.eq(outcome.contents["a.c"].decode("utf-8"), long_text, "joined line beyond the column limit (C3)")
    Assertion(any("line_length" in item.reason for file in outcome.files for item in file.rejected), "join not rejected by the regression check")
    Assertion(same_concatenated_literals("f(\"a\"\n\"b\");\n", "f(\"ab\");\n"), "join refused")
    Assertion(not same_concatenated_literals("f(\"\\x1\" \"F\");\n", "f(\"\\x1F\");\n"), "extended escape accepted")
    context: FixContext = context_of(KERNEL_HEAD + "\tf(\"a\"\n\t  \"b\");\n\treturn 0;\n}\n", 3, 4)
    Assertion(not JoinString().proof(context, KERNEL_HEAD + "\tf(\"ac\");\n\treturn 0;\n}\n"), "changed value accepted by the proof")


def JT_rewrites_split_asm_template() -> None:
    """
        V-42: an assembly template becomes one instruction per string and line, aligned under the first string; a
        template with `;`, a trailing newline, a comment between its pieces or two instructions glued without a newline
        is left alone; the assembly layout proof ignores the tabs after a newline but not another change.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "void magic(void)\n{\n"
    stable(LINUX_ASM, head + "\tasm (\"magic %reg1, #42\\n\\tmore_magic %reg2, %reg3\");\n\tasm volatile(\"nop\\n\" \"nop\" ::: \"memory\");\n}\n",
           head + "\tasm (\"magic %reg1, #42\\n\\t\"\n\t     \"more_magic %reg2, %reg3\");\n\tasm volatile(\"nop\\n\\t\"\n\t             \"nop\" ::: \"memory\");\n}\n",
           "two templates")
    for label, statement in (
        ("semicolon", "\tasm (\"nop; nop\\n\\tnop\");\n"),
        ("trailing newline", "\tasm (\"nop\\n\\tnop\\n\");\n"),
        ("comment between", "\tasm (\"nop\\n\" /* x */ \"nop\");\n"),
        ("glued instructions", "\tasm (\"nop\"\n\t     \"nop\");\n"),
    ):
        source: str = head + statement + "}\n"
        stable(LINUX_ASM, source, source, label)
    Assertion.eq(SplitAsmTemplate.instructions("a\\n\\t b\\x41"), ["a", "b\\x41"], "instructions")
    Assertion(same_concatenated_literals("asm(\"a\\nb\");\n", "asm(\"a\\n\\t\" \"b\");\n", asm_layout=True), "layout refused")
    Assertion(not same_concatenated_literals("asm(\"a\\nb\");\n", "asm(\"a\\n\\t\" \"c\");\n", asm_layout=True), "other instruction accepted")
    Assertion(not same_concatenated_literals("asm(\"a\\nb\");\n", "asm(\"a\\n\\t\" \"b\");\n"), "layout accepted without the assembly layout")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the token rewrites (sources/fixers/tokens.py, plan 28 M6: V-19, V-29, V-33, V-35, V-36, V-38 to V-42).
JTT_JCCS_FIXERS_Rewrites: JarTest = JarTest()
JTT_JCCS_FIXERS_Rewrites.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Rewrites.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Rewrites))
