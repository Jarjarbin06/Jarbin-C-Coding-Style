from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import SeverityLevel
from sources.fixers.base import Fixer
from sources.fixers.conflicts import apply_edits
from sources.fixers.model import Edit, FixContext
from sources.fixers.project import FixProject
from sources.engine.plan import ActivePlan, build_plan
from sources.configs.project import ProjectConfig
from sources.fixers.engine import FixOutcome, fix_project
from sources.fixers.tokens import FixBraces, InsertIncludeGuard, KernelAlloc, MacroBody, PrototypeForm, SplitDeclaration, VoidParameterList
from sources.fixers.verify import added_directives_only, inserted_tokens_only, removed_tokens_only, reparse, same_declarations, same_tree_modulo_braces, wrapped_macro_body
from tests.JT.FIXERS.JT_FIXERS_JCCS_Comments import CATALOG, UNSAFE, fixed, ruleset_rules
from tests.JT.helpers import suite_exit_code


# Rules of the token fixers (plan 28, V-12 to V-17 and V-44).
VOID_RULE: tuple[str, ...] = ("jccs:epitech/functions/functions_without_parameters",)
EPITECH_DECLARATIONS: tuple[str, ...] = ("jccs:epitech/layout_inside_a_function_scope/variable_declarations",)
GNU_DECLARATIONS: tuple[str, ...] = ("jccs:gnu/layout_inside_a_function_scope/variable_declarations",)
LINUX_DECLARATIONS: tuple[str, ...] = ("jccs:linux/layout_inside_a_function_scope/variable_declarations",)
LINUX_BRACES: tuple[str, ...] = ("jccs:linux/control_structures/braces",)
GNU_NESTED_IF: tuple[str, ...] = ("jccs:gnu/control_structures/nested_if_statements", "jccs:gnu/layout_inside_a_function_scope/indentation")
LINUX_PROTOTYPES: tuple[str, ...] = ("jccs:linux/functions/function_prototypes",)
LINUX_ALLOCATION: tuple[str, ...] = ("jccs:linux/advanced/memory_allocation",)
LINUX_MACROS: tuple[str, ...] = ("jccs:linux/header_files/macros",)
EPITECH_GUARD: tuple[str, ...] = ("jccs:epitech/header_files/include_guard", "jccs:epitech/extensions/language_extensions")
EPITECH_GUARD_LAYOUT: tuple[str, ...] = (*EPITECH_GUARD, "jccs:epitech/global_scope/indentation_of_preprocessor")


def stable(rules: Iterable[str], text: str, expected: str, label: str, path: str = "a.c") -> None:
    """
        Assert that `--fix --unsafe-fixes` gives the expected text with no rejected fix, and that fixing the result
        again changes nothing (idempotence; an expected text equal to the input is a refusal).

        Parameters
        ----------
        rules : Iterable[str]
            Rule IDs.
        text : str
            Content of the file.
        expected : str
            Fixed content.
        label : str
            What is checked.
        path : str
            File name.

        Returns
        ----------
        None
            Nothing.
    """
    names: tuple[str, ...] = tuple(rules)
    result: str = fixed(names, text, path)
    Assertion.eq(result, expected, label)
    Assertion.eq(fixed(names, result, path), result, f"{label}: a second pass changed the text")


def fixed_files(rules: Iterable[str], files: Mapping[str, str]) -> dict[str, str]:
    """
        Fixed texts of a project of several files (unsafe fixes included); no fix may be rejected.

        Parameters
        ----------
        rules : Iterable[str]
            Rule IDs.
        files : Mapping[str, str]
            Content of each file, by path.

        Returns
        ----------
        dict[str, str]
            The fixed content of each file.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=tuple(rules))
    result: FixOutcome = fix_project(plan, {path: text.encode("utf-8") for path, text in files.items()}, options=UNSAFE)
    Assertion(not any(file.rejected for file in result.files), f"a fix was rejected: {[item.reason for file in result.files for item in file.rejected]}")
    return {path: result.contents[path].decode("utf-8") for path in files}


def context_of(text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, path: str = "a.c") -> FixContext:
    """
        Fix context of a diagnostic at a position of a C text, with the project view of a one-file project.

        Parameters
        ----------
        text : str
            Content of the file.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        parameters : Mapping[str, Any] | None
            Check parameters.
        path : str
            File name.

        Returns
        ----------
        FixContext
            The context.
    """
    project = build_project_context({path: text.encode("utf-8")})
    diagnostic: Diagnostic = Diagnostic("r", "c", "X", SeverityLevel.MAJOR, "m", Location(path, line, column))
    return FixContext(project.files[path], project.unit(path), diagnostic, MappingProxyType(dict(parameters or {})), project=FixProject(project, path))


def proposed(fixer: Fixer, context: FixContext) -> str:
    """
        Text of the file once the edits a fixer proposes are applied (the text unchanged when it proposes none).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        context : FixContext
            The fix context.

        Returns
        ----------
        str
            The text.
    """
    edits: tuple[Edit, ...] = fixer.propose(context)
    return apply_edits(context.source.text, edits) if edits else context.source.text


def JT_tokens_void_parameter_list() -> None:
    """
        V-12: `f()` becomes `f(void)` in function and function pointer declarators; a comment between the parentheses
        and a declarator named by a macro of the file or of another project file (C5) are left alone; the proof refuses
        any other new token.

        Returns
        ----------
        None
            Nothing.
    """
    stable(VOID_RULE, "int get_value();\nvoid (*on_exit)();\n", "int get_value(void);\nvoid (*on_exit)(void);\n", "empty lists", "a.h")
    stable(VOID_RULE, "int get_value( );\n", "int get_value(void);\n", "whitespace between the parentheses")
    stable(VOID_RULE, "int get_value(/* none */);\n", "int get_value(/* none */);\n", "comment between the parentheses")
    text: str = "#define get_value real_get_value\nint get_value();\n"
    Assertion.eq(proposed(VoidParameterList(), context_of(text, 2, 14)), text, "declarator named by a macro")
    project: dict[str, str] = {"names.h": "#define get_value real_get_value\n", "a.c": "#include \"names.h\"\nint get_value();\nint get_count();\n"}
    result: dict[str, str] = fixed_files(VOID_RULE, project)
    Assertion.eq(result["a.c"], "#include \"names.h\"\nint get_value();\nint get_count(void);\n", "declarator named by a macro of another file")
    context: FixContext = context_of("int get_value();\n", 1, 14)
    Assertion(VoidParameterList().proof(context, "int get_value(void);\n"), "void refused by the proof")
    Assertion(not VoidParameterList().proof(context, "int get_value(int);\n"), "another token accepted by the proof")


def JT_tokens_split_declaration() -> None:
    """
        V-13: one declarator per declaration, the specifiers repeated with their gap, stars and initializers kept, the
        indentation of the declaration on each new line (Epitech, GNU, Linux fields); a body in the specifiers, a
        typedef, a comment inside, a `register` array and a `for` header are left alone; the proof refuses a changed
        initializer.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "int f(int a)\n{\n"
    stable(EPITECH_DECLARATIONS, head + "    int *p, b = 2;\n\n    p = &b;\n    return a + *p;\n}\n",
           head + "    int *p;\n    int b = 2;\n\n    p = &b;\n    return a + *p;\n}\n", "Epitech local declaration")
    stable(EPITECH_DECLARATIONS, head + "    static const char *x[3], y;\n\n    return a;\n}\n",
           head + "    static const char *x[3];\n    static const char y;\n\n    return a;\n}\n", "storage and qualifiers repeated")
    stable(GNU_DECLARATIONS, "int    foo,\n       bar;\n", "int    foo;\nint    bar;\n", "GNU declaration spanning lines")
    stable(LINUX_DECLARATIONS, "struct point {\n\tint x, y;\n};\n", "struct point {\n\tint x;\n\tint y;\n};\n", "Linux fields")
    stable(LINUX_DECLARATIONS, "struct bits {\n\tunsigned a : 3, b : 4;\n};\n", "struct bits {\n\tunsigned a : 3;\n\tunsigned b : 4;\n};\n", "bit fields")
    for label, source in (
        ("body in the specifiers", "struct s { int q; } m, n;\n"),
        ("comment inside", "int a, /* second */ b;\n"),
        ("for header", "void f(void)\n{\n\tfor (int i = 0, j = 0; i < j; i++)\n\t\tg();\n}\n"),
        ("register array", "void f(int n)\n{\n\tregister int a[4], b;\n}\n"),
        ("declaration sharing its line", "int c; int a, b;\n"),
    ):
        stable(LINUX_DECLARATIONS, source, source, label)
    Assertion.eq(fixed(LINUX_DECLARATIONS, "typedef int a, b;\n"), "typedef int a, b;\n", "typedef split")
    context: FixContext = context_of("int a = 1, b = 2;\n", 1, 1)
    Assertion(SplitDeclaration().proof(context, "int a = 1;\nint b = 2;\n"), "split refused by the proof")
    Assertion(not SplitDeclaration().proof(context, "int a = 1;\nint b = 3;\n"), "changed initializer accepted by the proof")
    Assertion(not SplitDeclaration().proof(context, "int a = 1;\nlong b = 2;\n"), "changed type accepted by the proof")


def JT_tokens_fix_braces() -> None:
    """
        V-14: braces removed around single simple statements of an if chain and of a loop, added to every bare branch
        of a chain that needs them and to a loop body that is not a simple statement (Linux, `} else {` and
        `} while`), and around an if-else nested in another if (GNU, brackets alone on their lines); a macro call, a
        comment after the brace, a body on its header line and a call of a lower-case macro of another file (C5) are left
        alone; the proof refuses a dangling else.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "void run(int c, int t)\n{\n"
    stable(LINUX_BRACES, head + "\tif (c) {\n\t\ta();\n\t} else {\n\t\tb();\n\t}\n}\n", head + "\tif (c)\n\t\ta();\n\telse\n\t\tb();\n}\n", "unnecessary braces of a chain")
    stable(LINUX_BRACES, head + "\twhile (c) {\n\t\tc--;\n\t}\n}\n", head + "\twhile (c)\n\t\tc--;\n}\n", "unnecessary braces of a loop")
    stable(LINUX_BRACES, head + "\tif (c) {\n\t\ta();\n\t\tb();\n\t} else\n\t\td();\n}\n",
           head + "\tif (c) {\n\t\ta();\n\t\tb();\n\t} else {\n\t\td();\n\t}\n}\n", "bare else branch")
    stable(LINUX_BRACES, head + "\tif (c)\n\t\td();\n\telse if (t) {\n\t\ta();\n\t\tb();\n\t}\n}\n",
           head + "\tif (c) {\n\t\td();\n\t} else if (t) {\n\t\ta();\n\t\tb();\n\t}\n}\n", "bare first branch")
    stable(LINUX_BRACES, head + "\twhile (c)\n\t\tif (t)\n\t\t\tc--;\n}\n", head + "\twhile (c) {\n\t\tif (t)\n\t\t\tc--;\n\t}\n}\n", "loop body")
    stable(LINUX_BRACES, head + "\tdo\n\t\tif (t)\n\t\t\tc--;\n\twhile (c);\n}\n", head + "\tdo {\n\t\tif (t)\n\t\t\tc--;\n\t} while (c);\n}\n", "do body")
    gnu: str = "/* Play.  */\nvoid\nplay (int foo, int bar)\n{\n  if (foo)\n    if (bar)\n      win ();\n    else\n      lose ();\n  else\n    lose ();\n}\n"
    stable(GNU_NESTED_IF, gnu, gnu.replace("    if (bar)\n      win ();\n    else\n      lose ();\n", "    {\n      if (bar)\n        win ();\n      else\n        lose ();\n    }\n"), "GNU nested if-else")
    for label, source in (
        ("macro call", head + "\tif (c) {\n\t\tFOO(c);\n\t}\n}\n"),
        ("comment after the brace", head + "\twhile (c) {\n\t\tc--;\n\t}\t/* done */\n}\n"),
        ("body on the header line", head + "\twhile (c) if (t)\n\t\tc--;\n}\n"),
    ):
        stable(LINUX_BRACES, source, source, label)
    braced_call: str = "#include \"steps.h\"\n\nvoid run(int c)\n{\n\tif (c) {\n\t\trun_twice(c);\n\t}\n\tif (c) {\n\t\tc--;\n\t}\n}\n"
    result: dict[str, str] = fixed_files(LINUX_BRACES, {"steps.h": "#define run_twice(c) do { a(c); b(c); } while (0)\n", "a.c": braced_call})
    Assertion.eq(result["a.c"], braced_call.replace("\tif (c) {\n\t\tc--;\n\t}\n", "\tif (c)\n\t\tc--;\n"), "lower-case macro of another file")
    before: str = "void f(int a, int b)\n{\n\tif (a) {\n\t\tif (b)\n\t\t\tx();\n\t} else\n\t\ty();\n}\n"
    dangling: str = "void f(int a, int b)\n{\n\tif (a)\n\t\tif (b)\n\t\t\tx();\n\telse\n\t\ty();\n}\n"
    Assertion(not same_tree_modulo_braces(reparse("a.c", before, ()), reparse("a.c", dangling, ())), "dangling else accepted by the proof")
    braced: str = "void f(int a)\n{\n\tif (a) {\n\t\tx();\n\t}\n}\n"
    Assertion(same_tree_modulo_braces(reparse("a.c", braced, ()), reparse("a.c", braced.replace(" {", "").replace("\t}\n}", "}"), ())), "braces refused by the proof")


def JT_tokens_prototype_form() -> None:
    """
        V-15: `extern` removed from a function prototype; a declaration that also declares a variable and a keyword
        followed by a line break are left alone; the proof refuses another removed token.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_PROTOTYPES, "extern int memparse(char *ptr, char **retptr);\n", "int memparse(char *ptr, char **retptr);\n", "extern prototype", "a.h")
    stable(LINUX_PROTOTYPES, "extern int count(int users), total;\n", "extern int count(int users), total;\n", "variable declared too", "a.h")
    stable(LINUX_PROTOTYPES, "extern\nint count(int users);\n", "extern\nint count(int users);\n", "line break after extern", "a.h")
    context: FixContext = context_of("extern int count(int users);\n", 1, 1, path="a.h")
    Assertion(PrototypeForm().proof(context, "int count(int users);\n"), "extern refused by the proof")
    Assertion(not PrototypeForm().proof(context, "int count(int);\n"), "another removed token accepted by the proof")


def JT_tokens_kernel_alloc() -> None:
    """
        V-17: the cast before a kernel allocator removed in an initializer, an assignment, a return and an argument; a
        cast whose result is dereferenced or accessed is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "struct foo *alloc_foo(void)\n{\n"
    source: str = head + "\tstruct foo *p = (struct foo *)kmalloc_obj(*p, GFP_KERNEL);\n\tstruct foo *q;\n\n" \
        "\tq = (struct foo *) kzalloc(sizeof(*q), GFP_KERNEL);\n\tuse(q, (char *)vmalloc(16));\n\treturn (struct foo *)kmalloc(8, GFP_KERNEL);\n}\n"
    expected: str = head + "\tstruct foo *p = kmalloc_obj(*p, GFP_KERNEL);\n\tstruct foo *q;\n\n" \
        "\tq = kzalloc(sizeof(*q), GFP_KERNEL);\n\tuse(q, vmalloc(16));\n\treturn kmalloc(8, GFP_KERNEL);\n}\n"
    stable(LINUX_ALLOCATION, source, expected, "casts removed")
    kept: str = head + "\t((struct foo *)kmalloc(8, GFP_KERNEL))->size = 1;\n\treturn NULL;\n}\n"
    stable(LINUX_ALLOCATION, kept, kept, "member access through the cast")
    text: str = head + "\tstruct foo *p = (struct foo *)kmalloc(8, GFP_KERNEL);\n\n\treturn p;\n}\n"
    context: FixContext = context_of(text, 3, 18)
    Assertion(KernelAlloc().proof(context, text.replace("(struct foo *)", "")), "cast removal refused by the proof")
    Assertion(not KernelAlloc().proof(context, text.replace("(struct foo *)kmalloc(8, ", "kmalloc(")), "removed argument accepted by the proof")


def JT_tokens_macro_body() -> None:
    """
        V-44: the body of an object-like macro with an operator wrapped in parentheses, continued bodies included; a
        type, a comma, a string, `##` and an attribute list are left alone; the proof refuses a macro that becomes
        function-like.

        Returns
        ----------
        None
            Nothing.
    """
    stable(LINUX_MACROS, "#define CONSTEXP CONSTANT | 3\n", "#define CONSTEXP (CONSTANT | 3)\n", "expression wrapped", "a.h")
    stable(LINUX_MACROS, "#define SUM 1 + \\\n\t2\n", "#define SUM (1 + \\\n\t2)\n", "continued body", "a.h")
    stable(LINUX_MACROS, "#define SIZE sizeof(int) * 4 /* bytes */\n", "#define SIZE (sizeof(int) * 4) /* bytes */\n", "trailing comment kept outside", "a.h")
    for label, source in (
        ("type", "#define POINTER unsigned int *\n"),
        ("comma", "#define PAIR 1, 2 + 3\n"),
        ("string", "#define NAME \"a\" + 1\n"),
        ("paste", "#define JOIN a ## b + 1\n"),
        ("attribute", "#define PACKED __attribute__((packed)) | 1\n"),
    ):
        stable(LINUX_MACROS, source, source, label, "a.h")
    Assertion(wrapped_macro_body("#define A 1 | 2\n", "#define A (1 | 2)\n", "A"), "wrapped body refused by the proof")
    Assertion(not wrapped_macro_body("#define A 1 | 2\n", "#define A(1 | 2)\n", "A"), "function-like macro accepted by the proof")
    Assertion(inserted_tokens_only("#define A 1 | 2\n", "#define A (1 | 2)\n", ("(", ")")), "parentheses refused by inserted_tokens_only")
    Assertion(not inserted_tokens_only("#define A 1 | 2\n", "#define A (1 & 2)\n", ("(", ")")), "changed operator accepted by inserted_tokens_only")
    context: FixContext = context_of("#define A 1 | 2\n", 1, 1, path="a.h")
    Assertion(not MacroBody().proof(context, "#define A(1 | 2)\n"), "function-like macro accepted by the fixer proof")


def JT_tokens_include_guard() -> None:
    """
        V-43: a header without a guard gets `#ifndef`, an indented `#define` after its leading comments and `#endif` at
        its end, its directives one preprocessor level deeper; `#pragma once` is replaced by the guard. Refused: a C
        file, CRLF line endings, a partial guard, a name the file, a macro of another file or another file already
        holds, a late or repeated `#pragma once`, code sharing its line with a comment; the proof refuses any other
        change than the guard directives.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** list\n*/\n\n"
    stable(EPITECH_GUARD_LAYOUT, header + "#include <stddef.h>\n\nint get_one(void);\n",
           header + "#ifndef MY_LIST_H_\n    #define MY_LIST_H_\n    #include <stddef.h>\n\nint get_one(void);\n#endif /* !MY_LIST_H_ */\n", "guard added", "my-list.h")
    stable(EPITECH_GUARD_LAYOUT, header + "#pragma once\n\n#define SIZE 4\n",
           header + "#ifndef ONCE_H_\n    #define ONCE_H_\n\n    #define SIZE 4\n#endif /* !ONCE_H_ */\n", "pragma once replaced", "once.h")
    stable(EPITECH_GUARD, "int get_one(void);", "#ifndef A_H_\n    #define A_H_\nint get_one(void);\n#endif /* !A_H_ */\n", "no final line break", "a.h")
    stable(EPITECH_GUARD, "/* Only a comment. */\n", "/* Only a comment. */\n#ifndef A_H_\n    #define A_H_\n#endif /* !A_H_ */\n", "header without code", "a.h")
    stable(EPITECH_GUARD, "#pragma once\nint get_one(void);\n", "#pragma once\nint get_one(void);\n", "C file", "a.c")
    for label, source in (
        ("CRLF line endings", "int get_one(void);\r\n"),
        ("partial guard", "#include <x.h>\n#ifndef A_H_\n    #define A_H_\n#endif\n"),
        ("if !defined guard", "#include <x.h>\n#if !defined(A_H_)\n    #define A_H_\n#endif\n"),
        ("name held by the file", "#define A_H_ 1\nint get_one(void);\n"),
        ("late pragma once", "int get_one(void);\n#pragma once\n"),
        ("pragma once twice", "#pragma once\n#pragma once\nint get_one(void);\n"),
        ("pragma once with a comment", "#pragma once /* one */\nint get_one(void);\n"),
        ("code after a comment", "/* one */ int get_one(void);\n"),
    ):
        Assertion.eq(fixed(EPITECH_GUARD, source, "a.h"), source, label)
    for label, other in (("macro of another file", "#define A_H_ 1\n"), ("name in another file", "#ifdef A_H_\n#endif\n")):
        project: dict[str, str] = {"a.h": "int get_one(void);\n", "b.c": other}
        Assertion.eq(fixed_files(EPITECH_GUARD, project)["a.h"], project["a.h"], label)
    Assertion(InsertIncludeGuard.guard_name("src/my-list.h") == "MY_LIST_H_", "guard name of a file name")
    Assertion(InsertIncludeGuard.guard_name("2d.h") is None, "guard name starting with a digit")
    added: tuple[str, ...] = ("#ifndef A_H_", "#define A_H_", "#endif")
    Assertion(added_directives_only("int f(void);\n", "#ifndef A_H_\n    #define A_H_\nint f(void);\n#endif /* !A_H_ */\n", added), "guard refused by the proof")
    Assertion(added_directives_only("#pragma once\nint f(void);\n", "#ifndef A_H_\n#define A_H_\nint f(void);\n#endif\n", added, ("#pragma once",)), "pragma replacement refused")
    Assertion(not added_directives_only("int f(void);\n", "#ifndef A_H_\n#define A_H_\nint f(int);\n#endif\n", added), "changed code accepted by the proof")
    Assertion(not added_directives_only("#pragma once\nint f(void);\n", "#ifndef A_H_\n#define A_H_\nint f(void);\n#endif\n", added), "removed directive accepted")
    Assertion(not added_directives_only("#define B 1\n", "#ifndef A_H_\n#define A_H_\n#define B 2\n#endif\n", added), "changed directive accepted")
    context: FixContext = context_of("int get_one(void);\n", 1, 1, path="a.h")
    Assertion(InsertIncludeGuard().proof(context, "#ifndef A_H_\n    #define A_H_\nint get_one(void);\n#endif /* !A_H_ */\n"), "guard refused by the fixer proof")
    Assertion(not InsertIncludeGuard().proof(context, "#ifndef A_H_\n#define A_H_\nint get_one(void);\n#define B\n#endif\n"), "extra directive accepted by the fixer proof")
    bare: FixContext = FixContext(context.source, context.unit, context.diagnostic, context.parameters)
    Assertion.eq(InsertIncludeGuard().propose(bare), (), "guard proposed without a project view")


def JT_tokens_proof_helpers() -> None:
    """
        `inserted_tokens_only`, `removed_tokens_only` and `same_declarations` accept only what they name.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(inserted_tokens_only("int f();\n", "int f(void);\n", ("void",)), "insertion refused")
    Assertion(not inserted_tokens_only("int f();\n", "int f(int);\n", ("void",)), "other insertion accepted")
    Assertion(not inserted_tokens_only("int f(x);\n", "int f(void);\n", ("void",)), "replacement accepted")
    Assertion(removed_tokens_only("extern int f(void);\n", "int f(void);\n", ("extern",)), "removal refused")
    Assertion(not removed_tokens_only("static int f(void);\n", "int f(void);\n", ("extern",)), "other removal accepted")
    old = reparse("a.c", "int a, *b = 0;\n", ())
    Assertion(same_declarations(old, reparse("a.c", "int a;\nint *b = 0;\n", ())), "split refused")
    Assertion(not same_declarations(old, reparse("a.c", "int a;\nint b = 0;\n", ())), "lost star accepted")
    Assertion(not same_declarations(old, reparse("a.c", "int *b = 0;\nint a;\n", ())), "reordered declarators accepted")


def JT_tokens_rulesets() -> None:
    """
        The token fixers inside their whole ruleset (plan 28, C3): every rule of the Linux set on a file with every
        kind of finding converges without a rejected fix, and a second pass changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = (
        "// SPDX-License-Identifier: GPL-2.0\n#include <linux/slab.h>\n\n#define DEMO_SIZE 4 | 3\n\n"
        "extern int memparse(char *ptr, char **retptr);\n\nstruct point {\n\tint x, y;\n};\n\n"
        "int run(int condition, int test)\n{\n\tint width, height;\n\tstruct point *p = (struct point *)kmalloc_obj(*p, GFP_KERNEL);\n\n"
        "\tif (condition) {\n\t\twidth = 1;\n\t}\n\tif (condition) {\n\t\twidth = 2;\n\t\theight = 3;\n\t} else\n\t\theight = 4;\n"
        "\twhile (condition)\n\t\tif (test)\n\t\t\tcondition--;\n\tkfree(p);\n\treturn width + height;\n}\n"
    )
    expected: str = (
        "// SPDX-License-Identifier: GPL-2.0\n#include <linux/slab.h>\n\n#define DEMO_SIZE (4 | 3)\n\n"
        "int memparse(char *ptr, char **retptr);\n\nstruct point {\n\tint x;\n\tint y;\n};\n\n"
        "int run(int condition, int test)\n{\n\tint width;\n\tint height;\n\tstruct point *p = kmalloc_obj(*p, GFP_KERNEL);\n\n"
        "\tif (condition)\n\t\twidth = 1;\n\tif (condition) {\n\t\twidth = 2;\n\t\theight = 3;\n\t} else {\n\t\theight = 4;\n\t}\n"
        "\twhile (condition) {\n\t\tif (test)\n\t\t\tcondition--;\n\t}\n\tkfree(p);\n\treturn width + height;\n}\n"
    )
    stable(ruleset_rules("linux"), source, expected, "Linux ruleset")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the token fixers (sources/fixers/tokens.py, plan 28 V-12 to V-17, V-43 and V-44).
JTT_JCCS_FIXERS_Tokens: JarTest = JarTest()
JTT_JCCS_FIXERS_Tokens.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Tokens.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Tokens))
