from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.directives import MacroDefinition, collect_directives, collect_macros
from sources.analysis.lexer import tokenize
from sources.fixers.model import FixContext
from sources.fixers.statements import HoistDeclaration, MoveExport, move_lines
from sources.fixers.tokens import AddConst, AddStatic, BoolLiterals, KernelMacros, MacroBody, PrototypeForm, ReplaceEscapeE, SplitCommaStatement
from sources.fixers.verify import do_while_body, literal_values, parenthesized_parameters, replaced_tokens_only, stream_proof, token_permutation
from tests.JT.FIXERS.JT_FIXERS_JCCS_Comments import fixed
from tests.JT.FIXERS.JT_FIXERS_JCCS_Tokens import LINUX_ALLOCATION, LINUX_MACROS, LINUX_PROTOTYPES, EPITECH_DECLARATIONS, context_of, fixed_files, proposed, stable
from tests.JT.helpers import suite_exit_code


# Rules of the token and statement fixers of plan 28 M4 (V-11, V-16, V-18, V-20 to V-26, V-28, V-45, V-46).
EPITECH_EXTENSIONS: tuple[str, ...] = ("jccs:epitech/extensions/language_extensions",)
EPITECH_STATIC: tuple[str, ...] = ("jccs:epitech/advanced/static",)
EPITECH_CONST: tuple[str, ...] = ("jccs:epitech/advanced/constant_pointers",)
EPITECH_LINES: tuple[str, ...] = ("jccs:epitech/layout_inside_a_function_scope/code_line_content",)
GNU_ASSIGNMENT: tuple[str, ...] = ("jccs:gnu/control_structures/assignment_in_condition",)
LINUX_LINES: tuple[str, ...] = ("jccs:linux/layout_inside_a_function_scope/code_line_content",)
LINUX_KERNEL_MACROS: tuple[str, ...] = ("jccs:linux/advanced/kernel_macros",)
LINUX_BOOL: tuple[str, ...] = ("jccs:linux/variables_and_types/bool",)
LINUX_EXPORTS: tuple[str, ...] = ("jccs:linux/global_scope/exported_functions",)

# Epitech header of the files of the Epitech tests.
EPITECH_HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"


def JT_statements_replace_escape_e() -> None:
    """
        V-11: `\\e` becomes `\\x1B`, or `\\033` before a hex digit, in strings and character constants, prefixes kept;
        the fix is safe (`same_literal_values`), and the proof refuses a literal whose value changes.

        Returns
        ----------
        None
            Nothing.
    """
    stable(EPITECH_EXTENSIONS, "char const *a = \"\\e[0m\";\n", "char const *a = \"\\x1B[0m\";\n", "escape before a bracket")
    stable(EPITECH_EXTENSIONS, "char const *a = \"\\eA\\e\";\n", "char const *a = \"\\033A\\x1B\";\n", "escape before a hex digit")
    stable(EPITECH_EXTENSIONS, "int c = L'\\e';\n", "int c = L'\\x1B';\n", "wide character constant")
    stable(EPITECH_EXTENSIONS, "char const *a = \"\\\\e\";\n", "char const *a = \"\\\\e\";\n", "escaped backslash")
    Assertion.eq(ReplaceEscapeE.rewrite("u8\"\\e1\""), "u8\"\\0331\"", "u8 string")
    Assertion.eq(ReplaceEscapeE.rewrite("\"\\\\e\""), None, "no escape")
    Assertion(stream_proof("char *a = \"\\e[\";\n", "char *a = \"\\x1B[\";\n", ("same_literal_values",)), "same value refused")
    Assertion(not stream_proof("char *a = \"\\eA\";\n", "char *a = \"\\x1BA\";\n", ("same_literal_values",)), "swallowed hex digit accepted")
    Assertion(not stream_proof("char *a = \"\\e\";\n", "char *a = L\"\\x1B\";\n", ("same_literal_values",)), "new prefix accepted")
    Assertion.eq(literal_values("'\\033'"), ("'", (27,)), "octal escape value")
    context: FixContext = context_of("char *a = \"\\e\";\n", 1, 11)
    Assertion(ReplaceEscapeE().proof(context, "char *a = \"\\x1B\";\n"), "fix refused by its proof")


def JT_statements_bool_literals() -> None:
    """
        V-28: `0` and `1` given to a bool become `false` and `true` when `<stdbool.h>` or `<linux/types.h>` is
        included (through a project header too); a file without them is left alone; the proof refuses any other
        replaced token.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "static bool ready = 0;\n\nbool is_ready(int count)\n{\n\tbool found;\n\n\tfound = 1;\n\tif (count)\n\t\treturn 0;\n\treturn found;\n}\n"
    expected: str = body.replace("ready = 0", "ready = false").replace("found = 1", "found = true").replace("return 0", "return false")
    stable(LINUX_BOOL, "#include <linux/types.h>\n" + body, "#include <linux/types.h>\n" + expected, "kernel header")
    stable(LINUX_BOOL, body, body, "no header declaring true and false")
    project: dict[str, str] = {"types.h": "#include <stdbool.h>\n", "a.c": "#include \"types.h\"\n" + body}
    Assertion.eq(fixed_files(LINUX_BOOL, project)["a.c"], "#include \"types.h\"\n" + expected, "header included through a project header")
    pairs: dict[str, tuple[str, ...]] = {"0": ("false",), "1": ("true",)}
    Assertion(replaced_tokens_only("bool a = 0;\n", "bool a = false;\n", pairs), "replacement refused")
    Assertion(not replaced_tokens_only("bool a = 0;\n", "bool a = true;\n", pairs), "other value accepted")
    Assertion(not replaced_tokens_only("bool a = 0;\n", "bool a = 0;\n", pairs), "no change accepted")
    context: FixContext = context_of("#include <stdbool.h>\nbool a = 0;\n", 2, 10)
    Assertion(not BoolLiterals().proof(context, "#include <stdbool.h>\nbool a = 2;\n"), "other token accepted by the fixer proof")


def JT_statements_split_comma_statement() -> None:
    """
        V-24: the commas of a statement of a block become statements at its indentation; an unbraced body, a comment
        inside and a statement sharing its line are left alone; the proof refuses another replaced token.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "int main(void)\n{\n\tint a = 0;\n\tint b = 0;\n\n"
    stable(LINUX_LINES, head + "\ta = 1, b = 2, do_this();\n\treturn a + b;\n}\n", head + "\ta = 1;\n\tb = 2;\n\tdo_this();\n\treturn a + b;\n}\n", "three parts")
    stable(LINUX_LINES, head + "\ta = 1,\n\t\tb = 2;\n\treturn a + b;\n}\n", head + "\ta = 1;\n\tb = 2;\n\treturn a + b;\n}\n", "statement over two lines")
    for label, statement in (
        ("unbraced body", "\tif (a)\n\t\tdo_this(), do_that();\n"),
        ("comment inside", "\ta = 1, /* then */ b = 2;\n"),
    ):
        source: str = head + statement + "\treturn a + b;\n}\n"
        Assertion.eq(fixed(LINUX_LINES, source), source, label)
    context: FixContext = context_of("void f(void)\n{\n\ta(), b();\n}\n", 3, 2)
    Assertion(SplitCommaStatement().proof(context, "void f(void)\n{\n\ta();\n\tb();\n}\n"), "split refused by the proof")
    Assertion(not SplitCommaStatement().proof(context, "void f(void)\n{\n\ta();\n\tc();\n}\n"), "other change accepted by the proof")


def JT_statements_kernel_macros() -> None:
    """
        V-26: `sizeof(a) / sizeof(a[0])` and `sizeof a / sizeof *a` become `ARRAY_SIZE(a)` for an array when the macro
        is known; a pointer parameter, a shadowed name and a file without `<linux/kernel.h>` are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "#include <linux/kernel.h>\n\nstatic int values[] = { 1, 2, 3 };\n\n"
    stable(LINUX_KERNEL_MACROS, head + "int count(void)\n{\n\treturn sizeof(values) / sizeof(values[0]) + sizeof values / sizeof *values;\n}\n",
           head + "int count(void)\n{\n\treturn ARRAY_SIZE(values) + ARRAY_SIZE(values);\n}\n", "array of the file")
    for label, source in (
        ("pointer parameter", head + "int count(int values[])\n{\n\treturn sizeof(values) / sizeof(values[0]);\n}\n"),
        ("shadowed name", head + "int count(void)\n{\n\tint values[4];\n\n\treturn sizeof(values) / sizeof(values[0]);\n}\n"),
        ("macro not known", "static int values[] = { 1, 2, 3 };\n\nint count(void)\n{\n\treturn sizeof(values) / sizeof(values[0]);\n}\n"),
    ):
        stable(LINUX_KERNEL_MACROS, source, source, label)
    context: FixContext = context_of(head + "int n = sizeof(values) / sizeof(values[0]);\n", 5, 9)
    Assertion(not KernelMacros().proof(context, head + "int n = ARRAY_SIZE(values;\n"), "broken call accepted by the proof")


def JT_statements_kernel_sizeof_field() -> None:
    """
        V-27 (plan 36, POLISH-08): `sizeof(((struct s *)0)->f)` becomes `sizeof_field(struct s, f)` when the macro is
        known (`<linux/stddef.h>`, or used in the file); a file without it, a cast from another value and a comment
        inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "#include <linux/stddef.h>\n\nstruct foo {\n\tint bar;\n};\n\n"
    stable(LINUX_KERNEL_MACROS, head + "int size(void)\n{\n\treturn sizeof(((struct foo *)0)->bar);\n}\n",
           head + "int size(void)\n{\n\treturn sizeof_field(struct foo, bar);\n}\n", "member of a struct")
    for label, source in (
        ("macro not known", "struct foo {\n\tint bar;\n};\n\nint size(void)\n{\n\treturn sizeof(((struct foo *)0)->bar);\n}\n"),
        ("not cast from 0", head + "int size(void)\n{\n\treturn sizeof(((struct foo *)1)->bar);\n}\n"),
        ("comment inside", head + "int size(void)\n{\n\treturn sizeof(((struct foo *)0 /* null */)->bar);\n}\n"),
    ):
        stable(LINUX_KERNEL_MACROS, source, source, label)


def JT_statements_kernel_alloc_structure() -> None:
    """
        V-18: `kmalloc(sizeof(struct foo), g)` becomes `kmalloc(sizeof(*p), g)` when the result goes to a
        `struct foo *` by its initializer or an assignment; another type, a cast and a pointer to pointer are left
        alone.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "struct foo *alloc_foo(void)\n{\n"
    source: str = head + "\tstruct foo *p = kmalloc(sizeof(struct foo), GFP_KERNEL);\n\tstruct foo *q;\n\n" \
        "\tq = kzalloc(sizeof(struct foo), GFP_KERNEL);\n\tkfree(q);\n\treturn p;\n}\n"
    expected: str = source.replace("kmalloc(sizeof(struct foo)", "kmalloc(sizeof(*p)").replace("kzalloc(sizeof(struct foo)", "kzalloc(sizeof(*q)")
    stable(LINUX_ALLOCATION, source, expected, "initializer and assignment")
    for label, statement in (
        ("other structure", "\tstruct bar *p = kmalloc(sizeof(struct foo), GFP_KERNEL);\n"),
        ("pointer to pointer", "\tstruct foo **p = kmalloc(sizeof(struct foo), GFP_KERNEL);\n"),
        ("union for a struct", "\tstruct foo *p = kmalloc(sizeof(union foo), GFP_KERNEL);\n"),
    ):
        kept: str = head + statement + "\n\treturn NULL;\n}\n"
        stable(LINUX_ALLOCATION, kept, kept, label)


def JT_statements_prototype_names() -> None:
    """
        V-16: an unnamed prototype parameter gets the name of the definition, in the file or in another project file;
        no definition, two definitions, a name that is a macro and a mismatched type are left alone; the proof
        refuses a changed type.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_PROTOTYPES, "int count_users(int, char **);\n\nint count_users(int users, char **names)\n{\n\treturn users + !names;\n}\n",
           "int count_users(int users, char **names);\n\nint count_users(int users, char **names)\n{\n\treturn users + !names;\n}\n", "definition of the file")
    project: dict[str, str] = {"users.h": "int count_users(int);\n", "users.c": "#include \"users.h\"\n\nint count_users(int users)\n{\n\treturn users;\n}\n"}
    Assertion.eq(fixed_files(LINUX_PROTOTYPES, project)["users.h"], "int count_users(int users);\n", "definition of another file")
    for label, source in (
        ("no definition", "int count_users(int);\n"),
        ("macro name", "#define users 3\nint count_users(int);\n\nint count_users(int users)\n{\n\treturn users;\n}\n"),
        ("type mismatch", "int count_users(long);\n\nint count_users(int users)\n{\n\treturn users;\n}\n"),
        ("array parameter", "int sum(int []);\n\nint sum(int values[])\n{\n\treturn values[0];\n}\n"),
    ):
        stable(LINUX_PROTOTYPES, source, source, label, "a.c")
    text: str = "int count(int);\n\nint count(int users)\n{\n\treturn users;\n}\n"
    context: FixContext = context_of(text, 1, 11)
    Assertion(PrototypeForm().proof(context, text.replace("count(int);", "count(int users);")), "name refused by the proof")
    Assertion(not PrototypeForm().proof(context, text.replace("count(int);", "count(long users);")), "changed type accepted by the proof")


def JT_statements_add_static() -> None:
    """
        V-20: `static` written before the definition and the prototypes of a symbol no other file uses; `main`, a
        symbol another file mentions, a name in a string, an `extern` declaration and a context without a project view
        are left alone; the proof refuses another inserted token.

        Returns
        ----------
        None
            Nothing.
    """
    main: str = EPITECH_HEADER + "int main(void)\n{\n    return 0;\n}\n"
    tools: str = EPITECH_HEADER + "int add_numbers(int a, int b);\nint counter = 0;\n\nint add_numbers(int a, int b)\n{\n    return a + b + counter;\n}\n"
    result: dict[str, str] = fixed_files(EPITECH_STATIC, {"src/main.c": main, "src/tools.c": tools})
    Assertion.eq(result["src/tools.c"], tools.replace("int add_numbers", "static int add_numbers").replace("int counter", "static int counter"), "function and variable")
    Assertion.eq(result["src/main.c"], main, "main")
    for label, extra in (
        ("symbol mentioned by another file", "/* see add_numbers and counter */\n"),
    ):
        kept: dict[str, str] = fixed_files(EPITECH_STATIC, {"src/main.c": main + extra, "src/tools.c": tools})
        Assertion.eq(kept["src/tools.c"], tools, label)
    named: str = EPITECH_HEADER + "int helper(void)\n{\n    return 1;\n}\n\nchar const *name(void)\n{\n    return \"helper\";\n}\n"
    Assertion.eq(fixed_files(EPITECH_STATIC, {"src/main.c": main, "src/named.c": named})["src/named.c"],
                 named.replace("char const *name", "static char const *name"), "name in a string")
    declared: str = EPITECH_HEADER + "extern int counter;\nint counter = 0;\n"
    Assertion.eq(fixed_files(EPITECH_STATIC, {"src/main.c": main, "src/c.c": declared})["src/c.c"], declared, "extern declaration")
    context: FixContext = context_of("int counter = 0;\n", 1, 5)
    bare: FixContext = FixContext(context.source, context.unit, context.diagnostic, context.parameters)
    Assertion.eq(AddStatic().propose(bare), (), "static proposed without a project view")
    Assertion(AddStatic().proof(context, "static int counter = 0;\n"), "static refused by the proof")
    Assertion(not AddStatic().proof(context, "static int counter = 1;\n"), "other change accepted by the proof")


def JT_statements_add_const() -> None:
    """
        V-21: `char *text` becomes `char const *text` in the definition and the prototypes of the file, and in the
        prototypes of other files as one multi-file fix; a prototype of another type, a function another file defines,
        a static function another file declares, a function stored as a pointer and a pointer to pointer are left
        alone; the proof refuses another inserted token.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = EPITECH_HEADER + "static int get_first(char *text);\n\nstatic int get_first(char *text)\n{\n    return text[0];\n}\n\nint run(void)\n{\n    return get_first(\"a\");\n}\n"
    stable(EPITECH_CONST, source, source.replace("char *text", "char const *text"), "definition and prototype")
    stored: str = source.replace("return get_first(\"a\");", "int (*f)(char *) = get_first;\n\n    return f(\"a\");")
    stable(EPITECH_CONST, stored, stored, "function stored as a pointer")
    project: dict[str, str] = {"get.h": "int get_first(char *text);\n", "get.c": EPITECH_HEADER + "#include \"get.h\"\n\nint get_first(char *text)\n{\n    return text[0];\n}\n",
                               "main.c": "#include \"get.h\"\n\nint main(void)\n{\n    return get_first(\"a\");\n}\n"}
    constant: dict[str, str] = {path: text.replace("char *text", "char const *text") for path, text in project.items()}
    Assertion.eq(fixed_files(EPITECH_CONST, project), constant, "prototype in another file (multi-file fix, plan 28 C6)")
    Assertion.eq(fixed_files(EPITECH_CONST, constant), constant, "a second run changed the files")
    for label, files in (
        ("prototype of another type", {**project, "get.h": "int get_first(char const *text);\n"}),
        ("defined in another file", {**project, "other.c": "static int get_first(char *text)\n{\n    return text[1];\n}\n"}),
        ("static function declared elsewhere", {**project, "get.c": project["get.c"].replace("int get_first(char *text)\n{", "static int get_first(char *text)\n{")}),
        ("stored as a pointer in another file", {**project, "main.c": "#include \"get.h\"\n\nint main(void)\n{\n    int (*f)(char *) = get_first;\n\n    return f(\"a\");\n}\n"}),
    ):
        Assertion.eq(fixed_files(EPITECH_CONST, files)["get.c"], files["get.c"], label)
    text: str = "int get(char *text)\n{\n    return text[0];\n}\n"
    context: FixContext = context_of(text, 1, 15)
    Assertion.eq(proposed(AddConst(), context), text.replace("char *", "char const *"), "proposed edit")
    Assertion(AddConst().proof(context, text.replace("char *", "char const *")), "const refused by the proof")
    Assertion(not AddConst().proof(context, text.replace("char *", "char const **")), "other token accepted by the proof")


def JT_statements_macro_parameters() -> None:
    """
        V-45: the uses of a parameter that need parentheses get them; a parameter used as a type, a use next to `##`
        and a called parameter are left alone; the proof (`parenthesized_parameters`) refuses another change.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_MACROS, "#define square(x) (x * x)\n", "#define square(x) ((x) * (x))\n", "both uses", "a.h")
    stable(LINUX_MACROS, "#define first(p) (p->items[0] + p->count)\n", "#define first(p) ((p)->items[0] + (p)->count)\n", "member access", "a.h")
    for label, source in (
        ("cast type", "#define NEW(T) (T *)malloc(sizeof(T))\n"),
        ("declaration", "#define DECLARE(T) do { T *item = 0; use(item); } while (0)\n"),
        ("paste", "#define JOIN(x) (a ## x + 1)\n"),
        ("call", "#define CALL(f) (f(1) + 1)\n"),
    ):
        stable(LINUX_MACROS, source, source, label, "a.h")
    Assertion(parenthesized_parameters("#define sq(x) (x * x)\n", "#define sq(x) ((x) * (x))\n", "sq", "x"), "wrapped uses refused")
    Assertion(not parenthesized_parameters("#define sq(x) (x * x)\n", "#define sq(x) ((x) * (x) + 1)\n", "sq", "x"), "other change accepted")
    Assertion(not parenthesized_parameters("#define sq(x) (x * x)\n", "#define sq (x) ((x) * (x))\n", "sq", "x"), "object-like macro accepted")
    macro: MacroDefinition = collect_macros(collect_directives(tokenize("#define F(a, b) (a + b * a)\n")))[0]
    Assertion.eq([token.text for token in macro.parameter_tokens], ["a", "b"], "parameter tokens")
    Assertion.eq(len(macro.parameter_uses("a")), 2, "uses of one parameter")
    Assertion.eq(len(macro.parameter_uses()), 3, "uses of every parameter")


def JT_statements_macro_do_while() -> None:
    """
        V-46: several statements become `do { ... } while (0)` when every use is a whole statement in a function, in
        the file or in another project file; a use in an expression or at file scope, a declaration, `break` and a use
        in another file's expression are left alone; the proof (`do_while_body`) refuses another change.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_MACROS, "#define twice(x) do_this(x); do_that(x)\n", "#define twice(x) do { do_this(x); do_that(x); } while (0)\n", "unused macro", "a.h")
    used: str = "#define twice(x) do_this(x); do_that(x);\n\nvoid run(int a)\n{\n\tif (a)\n\t\ttwice(a);\n}\n"
    stable(LINUX_MACROS, used, used.replace("do_this(x); do_that(x);", "do { do_this(x); do_that(x); } while (0)"), "statement use")
    for label, source in (
        ("expression use", "#define twice(x) do_this(x); do_that(x)\n\nint run(int a)\n{\n\treturn twice(a);\n}\n"),
        ("declaration", "#define DECLARE(x) int x = 0; use(x)\n"),
        ("break", "#define STOP(x) use(x); break\n"),
    ):
        stable(LINUX_MACROS, source, source, label)
    project: dict[str, str] = {"m.h": "#define twice(x) do_this(x); do_that(x)\n", "a.c": "#include \"m.h\"\n\nint run(int a)\n{\n\treturn twice(a), 0;\n}\n"}
    Assertion.eq(fixed_files(LINUX_MACROS, project)["m.h"], project["m.h"], "expression use in another file")
    Assertion(do_while_body("#define t(x) a(x); b(x)\n", "#define t(x) do { a(x); b(x); } while (0)\n", "t"), "block refused")
    Assertion(not do_while_body("#define t(x) a(x); b(x)\n", "#define t(x) do { a(x); b(x) } while (0)\n", "t"), "missing semicolon accepted")
    context: FixContext = context_of("#define t(x) a(x); b(x)\n", 1, 1, {"aspect": "multiple_statements"}, "a.h")
    Assertion(not MacroBody().proof(context, "#define t(x) { a(x); b(x); }\n"), "plain block accepted by the fixer proof")


def JT_statements_move_export() -> None:
    """
        V-25: an export moves to the line after its function's bracket, a blank line going with it when it had one on
        each side; an export inside `#ifdef` and a function already followed by its export are left alone; the proof
        (`token_permutation`) refuses a changed token.

        Returns
        ----------
        None
            Nothing.
    """
    up: str = "int system_is_up(void)\n{\n\treturn 1;\n}\n"
    down: str = "int system_is_down(void)\n{\n\treturn 0;\n}\n"
    stable(LINUX_EXPORTS, up + "\nEXPORT_SYMBOL(system_is_up);\n\n" + down, up + "EXPORT_SYMBOL(system_is_up);\n\n" + down, "blank line before the export")
    stable(LINUX_EXPORTS, up + "\n" + down + "EXPORT_SYMBOL_GPL(system_is_up);\n", up + "EXPORT_SYMBOL_GPL(system_is_up);\n\n" + down, "export after the next function")
    stable(LINUX_EXPORTS, "EXPORT_SYMBOL(system_is_up);\n\n" + up, "\n" + up + "EXPORT_SYMBOL(system_is_up);\n", "export before its function")
    guarded: str = up + "\n#ifdef CONFIG_UP\nEXPORT_SYMBOL(system_is_up);\n#endif\n"
    stable(LINUX_EXPORTS, guarded, guarded, "export inside #ifdef")
    twice: str = up + "EXPORT_SYMBOL(system_is_up);\n\nEXPORT_SYMBOL_GPL(system_is_up);\n"
    stable(LINUX_EXPORTS, twice, twice, "function already followed by its export")
    Assertion(token_permutation("a;b;c;d;", "a;c;d;b;"), "moved run refused")
    Assertion(not token_permutation("a;b;c;", "a;c;c;"), "changed token accepted")
    Assertion(not token_permutation("a;b;", "a;b;"), "unchanged text accepted")
    context: FixContext = context_of(up + "\nEXPORT_SYMBOL(system_is_up);\n", 6, 1)
    Assertion(not MoveExport().proof(context, up + "EXPORT_SYMBOL(system_is_down);\n"), "changed export accepted by the fixer proof")
    Assertion.eq(len(move_lines(context, 6, 6, 5)), 2, "move over a line as an insertion and a removal")
    Assertion.eq(len(move_lines(context, 6, 6, 5, frozenset({5}))), 1, "move next to the removed lines in one edit")
    Assertion.eq(move_lines(context, 6, 6, 1, frozenset({4})), (), "dropped line apart from the moved lines")
    Assertion.eq(move_lines(context, 6, 6, 6), (), "destination inside the moved lines")


def JT_statements_hoist_condition_assignment() -> None:
    """
        V-22: an assignment evaluated first in an `if` condition moves before the `if` (Epitech and GNU); `while`, an
        assignment after `&&`, an `else if`, an unbraced `if` and a target that is not a name are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = EPITECH_HEADER + "char *fill(void)\n{\n    char *ptr;\n\n"
    stable(EPITECH_LINES, head + "    if ((ptr = malloc(42)) != NULL)\n        ptr[0] = 'A';\n    return ptr;\n}\n",
           head + "    ptr = malloc(42);\n    if (ptr != NULL)\n        ptr[0] = 'A';\n    return ptr;\n}\n", "Epitech condition")
    stable(EPITECH_LINES, head + "    if (!(ptr = malloc(42)))\n        return NULL;\n    return ptr;\n}\n",
           head + "    ptr = malloc(42);\n    if (!ptr)\n        return NULL;\n    return ptr;\n}\n", "negated assignment")
    gnu: str = "#include <stdlib.h>\n\n/* Allocate.  */\nvoid\ncopy (char *foo)\n{\n  if ((foo = (char *) malloc (sizeof *foo)) == NULL)\n    fatal (\"exhausted\");\n}\n"
    Assertion.eq(fixed(GNU_ASSIGNMENT, gnu), gnu.replace("  if ((foo = (char *) malloc (sizeof *foo)) == NULL)\n", "  foo = (char *) malloc (sizeof *foo);\n  if (foo == NULL)\n"), "GNU condition")
    for label, statement in (
        ("while condition", "    while ((ptr = next()) != NULL)\n        use(ptr);\n"),
        ("after &&", "    if (ready() && (ptr = malloc(42)) != NULL)\n        use(ptr);\n"),
        ("right operand", "    if (NULL != (ptr = malloc(42)))\n        use(ptr);\n"),
        ("else if", "    if (ready())\n        use(NULL);\n    else if ((ptr = malloc(42)) != NULL)\n        use(ptr);\n"),
        ("unbraced if", "    if (ready())\n        if ((ptr = malloc(42)) != NULL)\n            use(ptr);\n"),
        ("member target", "    if ((data.ptr = malloc(42)) != NULL)\n        use(ptr);\n"),
    ):
        source: str = head + statement + "    return ptr;\n}\n"
        Assertion.eq(fixed(EPITECH_LINES, source), source, label)


def JT_statements_hoist_declaration() -> None:
    """
        V-23: a declaration after a statement moves to the declarations that open the body, its initializer left as an
        assignment; with no declaration at the top it goes first with a blank line after it. A `const`, a `static`, an
        initializer list, a VLA, a shadowed name and a function with a `goto` are left alone; the proof refuses a
        changed initializer.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "long gcd(long a, long b)\n{\n"
    stable(EPITECH_DECLARATIONS, head + "    long big = a;\n\n    big = big + b;\n    long rest = big % b;\n    long last;\n    last = rest;\n    return last;\n}\n",
           head + "    long big = a;\n    long rest;\n    long last;\n\n    big = big + b;\n    rest = big % b;\n    last = rest;\n    return last;\n}\n", "after the top declarations")
    stable(EPITECH_DECLARATIONS, head + "    a = a + b;\n    long rest = a;\n    return rest;\n}\n",
           head + "    long rest;\n\n    a = a + b;\n    rest = a;\n    return rest;\n}\n", "no top declaration")
    for label, statement in (
        ("const", "    long const rest = a;\n"),
        ("static", "    static long rest = 0;\n"),
        ("initializer list", "    long rest[2] = { 1, 2 };\n"),
        ("VLA", "    long rest[a];\n"),
        ("shadowed name", "    long b = 2;\n"),
    ):
        source: str = head + "    a = a + 1;\n" + statement + "    return a;\n}\n"
        stable(EPITECH_DECLARATIONS, source, source, label)
    jumping: str = head + "    a = a + 1;\n    long rest = a;\n\n    if (rest)\n        goto end;\nend:\n    return a;\n}\n"
    stable(EPITECH_DECLARATIONS, jumping, jumping, "goto in the function")
    text: str = head + "    a = a + b;\n    long rest = a;\n    return rest;\n}\n"
    context: FixContext = context_of(text, 4, 5)
    good: str = head + "    long rest;\n\n    a = a + b;\n    rest = a;\n    return rest;\n}\n"
    Assertion(HoistDeclaration().proof(context, good), "hoist refused by the proof")
    Assertion(not HoistDeclaration().proof(context, good.replace("rest = a;", "rest = b;")), "changed initializer accepted by the proof")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the token and statement fixers of plan 28 M4 (sources/fixers/tokens.py, sources/fixers/statements.py).
JTT_JCCS_FIXERS_Statements: JarTest = JarTest()
JTT_JCCS_FIXERS_Statements.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Statements.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Statements))
