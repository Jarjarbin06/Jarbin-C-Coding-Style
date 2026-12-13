import re
import tempfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.analysis.unit import CUnit
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import run_plan
from sources.enums import FixApplicability, SeverityLevel
from sources.fixers.comments import CommentTemplate, InsertEpitechHeader, current_year, gnu_comment
from sources.fixers.conflicts import apply_edits
from sources.fixers.engine import FixOptions, FixOutcome, fix_project
from sources.fixers.model import Edit, FixContext
from sources.fixers.verify import comments_only, make_comments_only
from sources.rules.catalog import RuleCatalog
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()

# Fix options of `--fix --unsafe-fixes`.
UNSAFE: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))

# The rules of the GNU documentation templates.
GNU_RULES: tuple[str, ...] = (
    "jccs:gnu/functions/function_comments",
    "jccs:gnu/global_scope/file_header",
    "jccs:gnu/global_scope/variable_comments",
    "jccs:gnu/global_scope/conditional_comments",
)

# The rule of the kernel-doc template.
LINUX_RULES: tuple[str, ...] = ("jccs:linux/functions/comments",)

# A GNU program with every kind of missing documentation.
GNU_SOURCE: str = (
    "#include <stdio.h>\n#include <stdarg.h>\n\nint verbose;\nstatic char *names[4], *labels[4];\n\n"
    "#if defined (WINDOWSNT) && BIG > 3\n# ifdef BIG\nint big;\n# endif\n#endif\n\n"
    "static int\ncount_names (char const *prefix, int max_count)\n{\n  static int calls;\n\n  calls++;\n  return max_count + calls;\n}\n\n"
    "void\nreport (char const *format, ...)\n{\n  va_list args;\n\n  va_start (args, format);\n  vfprintf (stderr, format, args);\n  va_end (args);\n}\n\n"
    "static void\nreset (void)\n{\n  verbose = 0;\n}\n\n"
    "int\nmain (int argc, char **argv)\n{\n  reset ();\n  report (\"%d\\n\", count_names (argv[0], argc));\n  return 0;\n}\n"
)

# GNU_SOURCE once fixed with `--unsafe-fixes`.
GNU_FIXED: str = (
    "/* tool.c -- describe what the program is for.  */\n\n"
    "#include <stdio.h>\n#include <stdarg.h>\n\n"
    "/* Describe what verbose holds.  */\nint verbose;\n/* Describe what names and labels hold.  */\nstatic char *names[4], *labels[4];\n\n"
    "#if defined (WINDOWSNT) && BIG > 3\n# ifdef BIG\n/* Describe what big holds.  */\nint big;\n# endif /* BIG */\n#endif /* WINDOWSNT && BIG > 3 */\n\n"
    "/* Describe what count_names does.\n   PREFIX: describe its meaning and any unusual value.\n   MAX_COUNT: describe its meaning and any unusual value.\n"
    "   Return: describe the meaning of the return value.  */\n"
    "static int\ncount_names (char const *prefix, int max_count)\n{\n  /* Describe what calls holds.  */\n  static int calls;\n\n  calls++;\n  return max_count + calls;\n}\n\n"
    "/* Describe what report does.\n   FORMAT: describe its meaning and any unusual value.\n   Describe the variable arguments.  */\n"
    "void\nreport (char const *format, ...)\n{\n  va_list args;\n\n  va_start (args, format);\n  vfprintf (stderr, format, args);\n  va_end (args);\n}\n\n"
    "/* Describe what reset does.  */\nstatic void\nreset (void)\n{\n  verbose = 0;\n}\n\n"
    "/* Describe what main does.\n   ARGC: describe its meaning and any unusual value.\n   ARGV: describe its meaning and any unusual value.\n"
    "   Return: describe the meaning of the return value.  */\n"
    "int\nmain (int argc, char **argv)\n{\n  reset ();\n  report (\"%d\\n\", count_names (argv[0], argc));\n  return 0;\n}\n"
)

# A kernel file with exported functions.
LINUX_SOURCE: str = (
    "// SPDX-License-Identifier: GPL-2.0\n#include <linux/module.h>\n\nstatic int active_users;\n\n"
    "int count_active_users(void)\n{\n\treturn active_users;\n}\nEXPORT_SYMBOL(count_active_users);\n\n"
    "void set_users(int count, const char *reason, ...)\n{\n\tactive_users = count;\n}\nEXPORT_SYMBOL_GPL(set_users);\n\n"
    "static void reset(void)\n{\n\tactive_users = 0;\n}\n\n"
    "/* Not kernel-doc. */\nvoid *lookup_user(int id)\n{\n\treturn NULL;\n}\nEXPORT_SYMBOL(lookup_user);\n"
)

# LINUX_SOURCE once fixed with `--unsafe-fixes` (the comment of another form before a function becomes its kernel-doc
# comment, plan 28 V-59).
LINUX_FIXED: str = (
    "// SPDX-License-Identifier: GPL-2.0\n#include <linux/module.h>\n\nstatic int active_users;\n\n"
    "/**\n * count_active_users() - Describe what count_active_users does.\n *\n * Return: Describe the return value.\n */\n"
    "int count_active_users(void)\n{\n\treturn active_users;\n}\nEXPORT_SYMBOL(count_active_users);\n\n"
    "/**\n * set_users() - Describe what set_users does.\n * @count: Describe this argument.\n * @reason: Describe this argument.\n"
    " * @...: Describe the variable arguments.\n */\n"
    "void set_users(int count, const char *reason, ...)\n{\n\tactive_users = count;\n}\nEXPORT_SYMBOL_GPL(set_users);\n\n"
    "static void reset(void)\n{\n\tactive_users = 0;\n}\n\n"
    "/** lookup_user() - Not kernel-doc. */\nvoid *lookup_user(int id)\n{\n\treturn NULL;\n}\nEXPORT_SYMBOL(lookup_user);\n"
)

# Year given by the fixed clock of the Epitech header tests.
FIXED_YEAR: int = 2031

# Project root of the Epitech header tests (its name is the project name of the header).
PROJECT_ROOT: str = "/home/student/my_shell"

# Pattern of C-G1 (`c_header`), to check the headers of the unit tests.
C_HEADER: re.Pattern[str] = re.compile(r"\A/\*\n\*\* EPITECH PROJECT, \d{4}\n\*\* \S.*\n\*\* File description:\n(?:\*\* .*\S.*\n)+\*/(?:\n|\Z)")


def epitech_header(text: str, path: str = "main.c", root: str = PROJECT_ROOT, parameters: dict[str, object] | None = None) -> str:
    """
        Text of a file once the Epitech header fixer (year from a fixed clock) applied its edits, or the text
        unchanged when it proposes none.

        Parameters
        ----------
        text : str
            Content of the file.
        path : str
            File name (`Makefile` for a Makefile).
        root : str
            Project root.
        parameters : dict[str, object] | None
            Check parameters (none by default: the pattern of the check is not applied).

        Returns
        ----------
        str
            The fixed text.
    """
    project = build_project_context({path: text.encode("utf-8")})
    diagnostic: Diagnostic = Diagnostic("r", None, "C-G1", SeverityLevel.MINOR, "m", Location(path, 1, 1))
    context: FixContext = FixContext(project.files[path], project.unit(path), diagnostic, dict(parameters or {}), root)
    edits: tuple[Edit, ...] = InsertEpitechHeader(lambda: FIXED_YEAR).propose(context)
    return apply_edits(text, edits) if edits else text


def ruleset_rules(name: str) -> tuple[str, ...]:
    """
        Every rule of a built-in ruleset.

        Parameters
        ----------
        name : str
            Ruleset name (`gnu`, `linux`).

        Returns
        ----------
        tuple[str, ...]
            Rule IDs.
    """
    return tuple(rule_id for rule_id in CATALOG.rules if rule_id.startswith(f"jccs:{name}/"))


def fix_unsafe(rules: Iterable[str], text: str, path: str = "a.c") -> FixOutcome:
    """
        Fix one file with some rules, unsafe fixes included.

        Parameters
        ----------
        rules : Iterable[str]
            Rule IDs.
        text : str
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        FixOutcome
            The outcome.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=tuple(rules))
    return fix_project(plan, {path: text.encode("utf-8")}, options=UNSAFE)


def fixed(rules: Iterable[str], text: str, path: str = "a.c") -> str:
    """
        Fixed text of one file (unsafe fixes included); no fix may be rejected.

        Parameters
        ----------
        rules : Iterable[str]
            Rule IDs.
        text : str
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        str
            The fixed content.
    """
    result: FixOutcome = fix_unsafe(rules, text, path)
    Assertion(not any(file.rejected for file in result.files), f"a fix was rejected: {[item.reason for file in result.files for item in file.rejected]}")
    return result.contents[path].decode("utf-8")


def findings(rules: Iterable[str], text: str, path: str = "a.c") -> Counter[tuple[str, str | None, str]]:
    """
        Findings of every severity, review items included, by rule, check and message (lines are left out, since
        a template moves the code down).

        Parameters
        ----------
        rules : Iterable[str]
            Rule IDs.
        text : str
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        Counter[tuple[str, str | None, str]]
            The findings.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=tuple(rules))
    diagnostics: tuple[Diagnostic, ...] = tuple(run_plan(plan, build_project_context({path: text.encode("utf-8")})).diagnostics)
    return Counter((item.rule_id, item.check_id, item.message) for item in diagnostics)


def JT_comment_templates_gnu_function() -> None:
    """
        CGNU-F3: the template names what the function does, each argument in upper case, the variable arguments and
        the return value (left out for `void`, kept for `void *`), above the return type line.

        Returns
        ----------
        None
            Nothing.
    """
    rule: tuple[str, ...] = ("jccs:gnu/functions/function_comments",)
    head: str = "/* a.c -- x.  */\n\n#include <stdio.h>\n\n"
    Assertion.eq(fixed(rule, head + "static void\nreset (void)\n{\n}\n"), head + "/* Describe what reset does.  */\nstatic void\nreset (void)\n{\n}\n", "void function")
    Assertion.eq(
        fixed(rule, head + "void *\nfind (int key, ...)\n{\n  return 0;\n}\n"),
        head + "/* Describe what find does.\n   KEY: describe its meaning and any unusual value.\n   Describe the variable arguments.\n"
        "   Return: describe the meaning of the return value.  */\nvoid *\nfind (int key, ...)\n{\n  return 0;\n}\n",
        "void * function with variable arguments",
    )
    long_name: str = "a_function_with_a_really_quite_long_name_for_wrapping_tests"
    text: str = fixed(rule, head + f"int\n{long_name} (int second_argument_name_that_is_long)\n{{\n  return 0;\n}}\n")
    Assertion(all(len(line) <= 79 for line in text.splitlines()[:6]), "template longer than 79 columns")
    Assertion(f"/* Describe what {long_name}\n   does.\n   SECOND_ARGUMENT_NAME_THAT_IS_LONG: describe its meaning and any unusual\n   value.\n" in text, "long sentences not wrapped")
    Assertion.eq(fixed(rule, head + "int a; int\nf (void)\n{\n  return 0;\n}\n"), head + "int a; int\nf (void)\n{\n  return 0;\n}\n", "function sharing a line got a template")
    crlf: str = "/* a.c -- x.  */\r\n\r\n#include <stdio.h>\r\nint\r\nf (void)\r\n{\r\n  return 0;\r\n}\r\n"
    Assertion.eq(fixed(rule, crlf), crlf.replace("int\r\nf", "/* Describe what f does.\r\n   Return: describe the meaning of the return value.  */\r\nint\r\nf"), "CRLF not followed")


def JT_comment_templates_gnu_file_and_variables() -> None:
    """
        CGNU-G3 and CGNU-G6: the header names the file and its purpose (what the program is for when the file
        defines `main`), an empty line follows; each static or global declaration gets a comment at its indentation.

        Returns
        ----------
        None
            Nothing.
    """
    header: tuple[str, ...] = ("jccs:gnu/global_scope/file_header",)
    Assertion.eq(fixed(header, "int counter;\n", "count.c"), "/* count.c -- describe the purpose of this file.  */\n\nint counter;\n", "header")
    Assertion.eq(fixed(header, "\nint counter;\n", "count.c"), "/* count.c -- describe the purpose of this file.  */\n\nint counter;\n", "extra empty line")
    Assertion.eq(fixed(header, "/* Helpers.  */\nint total;\n", "b.c"), "/* b.c -- Helpers.  */\nint total;\n", "existing comment not named (V-51)")
    variables: tuple[str, ...] = ("jccs:gnu/global_scope/variable_comments",)
    head: str = "/* a.c -- x.  */\n\n#include <stdio.h>\n\n"
    source: str = head + "int a, b, c;\n\nint\nf (void)\n{\n  static int last;\n\n  return ++last;\n}\n"
    expected: str = head + "/* Describe what a, b and c hold.  */\nint a, b, c;\n\nint\nf (void)\n{\n  /* Describe what last holds.  */\n  static int last;\n\n  return ++last;\n}\n"
    Assertion.eq(fixed(variables, source), expected, "variable templates")
    Assertion.eq(fixed(variables, head + "int a; int b;\n"), head + "/* Describe what a holds.  */\nint a; int b;\n", "second declaration of a line got a template")


def JT_comment_templates_gnu_first_item() -> None:
    """
        An item that starts the file waits for the header (the first comment of a GNU file is its header): the
        whole GNU set converges with the header first.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = fixed(GNU_RULES, "int counter;\n", "count.c")
    Assertion.eq(text, "/* count.c -- describe the purpose of this file.  */\n\nint counter;\n", "header and variable template")
    Assertion.eq(fixed(("jccs:gnu/global_scope/variable_comments",), "int counter;\n"), "int counter;\n", "item at the start of the file got a template")


def JT_comment_templates_gnu_conditionals() -> None:
    """
        CGNU-G7: `#else` and `#endif` get the condition with its sense as in the GNU examples, the condition of the
        last `#elif` branch in a chain (V-58); continued directives and too long lines are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    rule: tuple[str, ...] = ("jccs:gnu/global_scope/conditional_comments",)
    body: str = "int a;\nint b;\nint c;\nint d;\nint e;\nint f;\n"
    Assertion.eq(fixed(rule, f"#ifdef foo\n{body}#else\n{body}#endif\n"), f"#ifdef foo\n{body}#else /* not foo */\n{body}#endif /* not foo */\n", "#ifdef")
    Assertion.eq(fixed(rule, f"#ifndef foo\n{body}#else\n{body}#endif\n"), f"#ifndef foo\n{body}#else /* foo */\n{body}#endif /* foo */\n", "#ifndef")
    Assertion.eq(fixed(rule, f"#ifndef foo\n{body}#endif\n"), f"#ifndef foo\n{body}#endif /* not foo */\n", "#ifndef without #else")
    Assertion.eq(fixed(rule, f"#if !A\n{body}#else  \n#endif\n"), f"#if !A\n{body}#else /* not (!A) */  \n#endif /* not (!A) */\n", "negated expression")
    Assertion.eq(fixed(rule, f"#if defined(X) || Y\n{body}#endif\n"), f"#if defined(X) || Y\n{body}#endif /* X || Y */\n", "defined reduced")
    elif_chain: str = f"#if A\n{body}#elif B\n#else\n#endif\n"
    Assertion.eq(fixed(rule, elif_chain), f"#if A\n{body}#elif B\n#else /* not B */\n#endif /* not B */\n", "#elif chain (V-58)")
    continued: str = f"#if A \\\n  && B\n{body}#endif\n"
    Assertion.eq(fixed(rule, continued), continued, "continued directive got a comment")
    long_condition: str = "#if " + " && ".join(f"CONDITION_NUMBER_{number}" for number in range(4)) + f"\n{body}#endif\n"
    Assertion.eq(fixed(rule, long_condition), long_condition, "comment longer than 79 columns")


def JT_comment_templates_kernel_doc() -> None:
    """
        CLINUX-F6: exported functions get a kernel-doc template (`name() -`, `@argument:` lines, `@...:`, `Return:`
        unless `void`), static and unexported functions nothing, a function with a plain comment gets that comment as
        its kernel-doc comment (V-59).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(fixed(LINUX_RULES, LINUX_SOURCE), LINUX_FIXED, "kernel-doc templates")
    source: str = "static int helper(int x)\n{\n\treturn x;\n}\n"
    Assertion.eq(fixed(LINUX_RULES, source), source, "unexported function got a template")


def JT_comment_templates_proof() -> None:
    """
        A template fix is refused when anything but comments and layout would change (`comments_only`), and the
        GNU comment builder refuses a word that cannot fit.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(comments_only("int a;\n", "/* A.  */\nint a;\n"), "a comment counted as code")
    Assertion(not comments_only("int a;\n", "int a = 1;\n"), "a code change accepted")
    Assertion(not comments_only("#else\n", "# else x\n"), "a directive change accepted")
    Assertion.eq(gnu_comment(["Describe " + "x" * 90 + "."], ""), None, "a word longer than the limit accepted")

    class Breaking(CommentTemplate):
        """
            Template fixer that edits code (for the proof).
            (CommentTemplate)
        """

        kind = "breaking"

        def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
            """
                Edits replacing code.

                Parameters
                ----------
                context : FixContext
                    File, diagnostic and check parameters.
                unit : CUnit
                    The file.

                Returns
                ----------
                tuple[Edit, ...]
                    The edits.
            """
            return (Edit(0, 3, "long"),)

    project = build_project_context({"a.c": b"int a;\n"})
    diagnostic: Diagnostic = Diagnostic("r", None, "X", SeverityLevel.MINOR, "m", Location("a.c", 1, 1))
    Assertion.eq(Breaking().propose(FixContext(project.files["a.c"], project.unit("a.c"), diagnostic)), (), "a code edit was proposed")


def JT_comment_templates_rechecked() -> None:
    """
        Whole GNU and Linux sets: the templates remove every finding of their rules, add no finding of any rule
        (every severity, review items included), are only applied with unsafe fixes, and a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    for name, path, source, expected, fixed_rules in (
            ("gnu", "tool.c", GNU_SOURCE, GNU_FIXED, ("CGNU-F3", "CGNU-G3", "CGNU-G6", "CGNU-G7")),
            ("linux", "users.c", LINUX_SOURCE, LINUX_FIXED, ("CLINUX-F6",)),
    ):
        rules: tuple[str, ...] = ruleset_rules(name)
        Assertion.eq(fixed(rules, source, path), expected, f"{name}: fixed text")
        before = findings(rules, source, path)
        after = findings(rules, expected, path)
        Assertion(not (after - before), f"{name}: new findings {sorted(after - before)}")
        Assertion(not [key for key in after if key[2].startswith(fixed_rules) and key[1] in ("missing", "else", "endif", "exported")
                       and "lookup_user" not in key[2]], f"{name}: findings of the fixed rules remain")
        safe: FixOutcome = fix_project(build_plan(CATALOG, ProjectConfig(), only=rules), {path: source.encode("utf-8")})
        Assertion("Describe" not in safe.contents[path].decode("utf-8"), f"{name}: template applied without unsafe fixes")
        again: FixOutcome = fix_unsafe(rules, expected, path)
        Assertion(not any(file.changed for file in again.files), f"{name}: a second run changed the file")


def JT_comment_templates_command() -> None:
    """
        `jccs check --ruleset gnu --fix --unsafe-fixes` writes the templates, counts them as unsafe, and a second
        run fixes nothing; `--fix` alone leaves them out.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"tool.c": GNU_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--no-cache", "--no-color", "--ruleset", "gnu", "--fix"], root)
        Assertion((root / "tool.c").read_text(encoding="utf-8") == GNU_SOURCE, "--fix applied an unsafe template")
        code, out, _ = run_main(["check", "--no-log", "--no-cache", "--no-color", "--ruleset", "gnu", "--fix", "--unsafe-fixes"], root)
        Assertion("Fixed: 11 fix(es) in 1 file(s), 11 unsafe" in out, f"unsafe templates not counted: {out[-300:]}")
        Assertion((root / "tool.c").read_text(encoding="utf-8") == GNU_FIXED, "file not fixed")
        code, out, _ = run_main(["check", "--no-log", "--no-cache", "--no-color", "--ruleset", "gnu", "--fix", "--unsafe-fixes"], root)
        Assertion(code == 0 and "Fixed: 0 fix(es)" in out, "second run fixed something")


def JT_epitech_header_insert() -> None:
    """
        C-G1: a C or H file without a header gets the standard header (year of the clock, name of the project root,
        "Describe ..." description) and an empty line; an in-memory project gets `project_name`; a comment that is
        not an Epitech header stays under the new header.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "/*\n** EPITECH PROJECT, 2031\n** my_shell\n** File description:\n** Describe the purpose of main.c.\n*/\n"
    code: str = "int main(void)\n{\n    return 0;\n}\n"
    Assertion.eq(epitech_header(code), header + "\n" + code, "header inserted")
    Assertion(C_HEADER.match(epitech_header(code)) is not None, "inserted header does not match C-G1")
    Assertion.eq(epitech_header("\n\n" + code), header + "\n" + code, "leading empty lines kept")
    Assertion.eq(epitech_header("int helper(void);\n", "include/my.h"),
                 header.replace("main.c", "my.h") + "\nint helper(void);\n", ".h file: file name without its directory")
    Assertion.eq(epitech_header(code, root="."), header.replace("my_shell", "project_name") + "\n" + code, "in-memory project name")
    Assertion.eq(epitech_header("/* License: MIT */\n" + code), header + "\n/* License: MIT */\n" + code, "other comment replaced")
    Assertion.eq(epitech_header("/* never closed\nint a;\n"), "/* never closed\nint a;\n", "unterminated comment got a header")


def JT_epitech_header_repair() -> None:
    """
        C-G1: a leading comment holding `EPITECH PROJECT` is rewritten into the valid header, keeping its four-digit
        year, project name and description lines and filling only the missing parts.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(epitech_header("/*\n** EPITECH PROJECT, 26\n** my_project\n** File description:\n** Header.\n*/\n", "old.h"),
                 "/*\n** EPITECH PROJECT, 2031\n** my_project\n** File description:\n** Header.\n*/\n", "short year replaced, fields kept")
    Assertion.eq(epitech_header("/*\n** EPITECH PROJECT, 2024\n** File description:\n** Helpers.\n** Two lines.\n*/\n\nint a;\n"),
                 "/*\n** EPITECH PROJECT, 2024\n** my_shell\n** File description:\n** Helpers.\n** Two lines.\n*/\n\nint a;\n", "missing project name")
    Assertion.eq(epitech_header("\n/*\n * EPITECH PROJECT 2023\n * game\n */ int a;\n"),
                 "/*\n** EPITECH PROJECT, 2023\n** game\n** File description:\n** Describe the purpose of main.c.\n*/\n int a;\n",
                 "other layout, missing description, code after the comment")
    valid: str = "/*\n** EPITECH PROJECT, 2024\n** game\n** File description:\n** Game.\n*/\n\nint a;\n"
    Assertion.eq(epitech_header(valid), valid, "valid header changed")


def JT_epitech_header_line_endings() -> None:
    """
        C-G1: the header follows the line endings of the file; with the pattern of the check, a CRLF header (which
        the pattern refuses) is not proposed. An empty file gets the header alone, without an empty line after it.

        Returns
        ----------
        None
            Nothing.
    """
    crlf: str = "int a;\r\n"
    expected: str = "/*\r\n** EPITECH PROJECT, 2031\r\n** my_shell\r\n** File description:\r\n** Describe the purpose of main.c.\r\n*/\r\n\r\nint a;\r\n"
    Assertion.eq(epitech_header(crlf), expected, "CRLF not followed")
    Assertion.eq(epitech_header(crlf, parameters={"pattern": C_HEADER}), crlf, "a header the check refuses was proposed")
    Assertion.eq(epitech_header("int a;\n", parameters={"pattern": C_HEADER}).count("EPITECH"), 1, "LF header refused by the pattern")
    alone: str = "/*\n** EPITECH PROJECT, 2031\n** my_shell\n** File description:\n** Describe the purpose of main.c.\n*/\n"
    Assertion.eq(epitech_header(""), alone, "empty file")
    Assertion.eq(epitech_header("\n\n"), alone, "file of empty lines")


def JT_epitech_header_makefile() -> None:
    """
        Makefile header of the `make` set: the `##` form is inserted or repaired like the C header, a continued comment
        stays whole under the new header, and `make_comments_only` refuses any change after the leading comments.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "##\n## EPITECH PROJECT, 2031\n## my_shell\n## File description:\n## Describe the purpose of Makefile.\n##\n"
    rules: str = "all:\n\tcc main.c\n"
    Assertion.eq(epitech_header(rules, "Makefile"), header + "\n" + rules, "header inserted")
    Assertion.eq(epitech_header("##\n## EPITECH PROJECT, 2026\n## my_project\n##\n", "Makefile"),
                 "##\n## EPITECH PROJECT, 2026\n## my_project\n## File description:\n## Describe the purpose of Makefile.\n##\n", "header repaired")
    Assertion.eq(epitech_header("# EPITECH PROJECT, 2025\n# lib\n# File description:\n# Builds lib.\nNAME = lib\n", "Makefile"),
                 "##\n## EPITECH PROJECT, 2025\n## lib\n## File description:\n## Builds lib.\n##\nNAME = lib\n", "one-# header repaired")
    continued: str = "# Notes \\\nall:\n" + rules
    Assertion.eq(epitech_header(continued, "Makefile"), header + "\n" + continued, "continued comment split")
    Assertion(make_comments_only(rules, header + "\n" + rules), "a header counted as a change")
    Assertion(not make_comments_only(rules, header + rules.replace("cc", "gcc")), "a rule change accepted")
    Assertion(not make_comments_only("# a \\\nall:\n", "# a\nall:\n"), "a continued comment turned into a rule")


def JT_epitech_header_rechecked() -> None:
    """
        Whole `epitech` set (C and H files, CRLF included) and `make` set (Makefile): the header removes the finding
        of the rule, adds no finding of any rule, is only applied with unsafe fixes, and a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    year: int = current_year()
    for name, path, source in (
            ("epitech", "main.c", "#include <unistd.h>\n\nint main(void)\n{\n    write(1, \"a\\n\", 2);\n    return 0;\n}\n"),
            ("epitech", "old.h", "/*\n** EPITECH PROJECT, 26\n** my_project\n** Header.\n*/\n\n#ifndef OLD_H_\n    #define OLD_H_\nint old(void);\n#endif\n"),
            ("epitech", "crlf.c", "int main(void)\r\n{\r\n    return 0;\r\n}\r\n"),
            ("make", "Makefile", "NAME = app\n\nall: $(NAME)\n\n$(NAME):\n\tcc -o $(NAME) main.c\n"),
    ):
        rules: tuple[str, ...] = ruleset_rules(name)
        text: str = fixed(rules, source, path)
        Assertion(f"EPITECH PROJECT, {year}\n" in text and "File description:" in text, f"{path}: no header: {text!r}")
        before = findings(rules, source, path)
        after = findings(rules, text, path)
        Assertion(not [key for key in after if key[1] in ("c_header", "makefile_header")], f"{path}: header finding remains")
        Assertion(not (after - before), f"{path}: new findings {sorted(after - before)}")
        safe: FixOutcome = fix_project(build_plan(CATALOG, ProjectConfig(), only=rules), {path: source.encode("utf-8")})
        Assertion("EPITECH PROJECT, " + str(year) not in safe.contents[path].decode("utf-8"), f"{path}: header applied without unsafe fixes")
        again: FixOutcome = fix_unsafe(rules, text, path)
        Assertion(not any(file.changed for file in again.files), f"{path}: a second run changed the file")


def JT_epitech_header_command() -> None:
    """
        `jccs check --fix --unsafe-fixes` in a project whose root holds `.JCCS/` writes the headers of the C file and
        the Makefile with the name of that directory, and a second run fixes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"my_shell/main.c": "int main(void)\n{\n    return 0;\n}\n", "my_shell/Makefile": "all:\n\tcc main.c\n"})
        project: Path = root / "my_shell"
        (project / ".JCCS").mkdir()
        arguments: list[str] = ["check", "--no-log", "--no-cache", "--no-color", "--fix", "--unsafe-fixes"]
        code, out, _ = run_main(arguments, project)
        Assertion("Fixed: 2 fix(es) in 2 file(s), 2 unsafe" in out, f"headers not counted: {out[-300:]}")
        year: int = current_year()
        Assertion((project / "main.c").read_text(encoding="utf-8").startswith(f"/*\n** EPITECH PROJECT, {year}\n** my_shell\n"), "C header not written")
        Assertion((project / "Makefile").read_text(encoding="utf-8").startswith(f"##\n## EPITECH PROJECT, {year}\n## my_shell\n"), "Makefile header not written")
        code, out, _ = run_main(arguments, project)
        Assertion(code == 0 and "Fixed: 0 fix(es)" in out, f"second run fixed something: {out[-300:]}")


def JT_comment_templates_conditional_sense_and_linux() -> None:
    """
        Plan 28, V-47: CGNU-G7 `sense` rewrites a comment that states the condition in the wrong sense and leaves a
        comment that holds more; CLINUX-H2 `endif_comment` appends the condition of a long block as the opener writes
        it (the last `#elif` branch in a chain, V-58), refuses continued directives, and a second pass changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    gnu: tuple[str, ...] = ("jccs:gnu/global_scope/conditional_comments",)
    source: str = "#ifdef foo\nint with_foo;\n#else /* foo */\nint without_foo;\n#endif /* foo */\n"
    expected: str = "#ifdef foo\nint with_foo;\n#else /* not foo */\nint without_foo;\n#endif /* not foo */\n"
    Assertion.eq(fixed(gnu, source), expected, "wrong sense")
    Assertion.eq(fixed(gnu, expected), expected, "second pass")
    negated: str = "#ifndef BAR\nint a;\n#else /* !BAR */\nint b;\n#endif /* (BAR) */\n"
    Assertion.eq(fixed(gnu, negated), "#ifndef BAR\nint a;\n#else /* BAR */\nint b;\n#endif /* BAR */\n", "negation and parentheses")
    more: str = "#ifdef foo\nint a;\n#else /* foo is set */\nint b;\n#endif /* not foo */\n"
    Assertion.eq(fixed(gnu, more), more, "comment holding more than the condition")
    other: str = "#ifdef foo\nint a;\n#endif /* bar */\n"
    Assertion.eq(fixed(gnu, other), other, "comment naming another condition")
    linux: tuple[str, ...] = ("jccs:linux/header_files/conditional_compilation",)
    body: str = "".join(f"int item_{number}(void);\n" for number in range(11))
    Assertion.eq(fixed(linux, f"#ifdef CONFIG_DEMO\n{body}#endif\n", "a.h"), f"#ifdef CONFIG_DEMO\n{body}#endif /* CONFIG_DEMO */\n", "#ifdef")
    Assertion.eq(fixed(linux, f"#ifndef _LINUX_DEMO_H\n{body}#endif\n", "a.h"), f"#ifndef _LINUX_DEMO_H\n{body}#endif /* _LINUX_DEMO_H */\n", "#ifndef: no sense")
    Assertion.eq(fixed(linux, f"#if defined(CONFIG_A) && B\n{body}#else\n#endif\n", "a.h"), f"#if defined(CONFIG_A) && B\n{body}#else\n#endif /* defined(CONFIG_A) && B */\n", "#if as written")
    Assertion.eq(fixed(linux, f"#ifdef CONFIG_DEMO\n{body}#endif /* CONFIG_DEMO */\n", "a.h"), f"#ifdef CONFIG_DEMO\n{body}#endif /* CONFIG_DEMO */\n", "second pass")
    Assertion.eq(fixed(linux, f"#if A\n{body}#elif B\n#endif\n", "a.h"), f"#if A\n{body}#elif B\n#endif /* B */\n", "#elif chain (V-58)")
    for label, text in (
        ("continued directive", f"#if A \\\n  && B\n{body}#endif\n"),
        ("too long", "#if " + " && ".join(f"CONFIG_NUMBER_{number}" for number in range(5)) + f"\n{body}#endif\n"),
    ):
        Assertion.eq(fixed(linux, text, "a.h"), text, label)


def JT_comment_sentences() -> None:
    """
        Plan 28, V-48: CGNU-G5 gets a second space after a sentence end and a capital letter at the start of a
        sentence; abbreviations, single letters, version numbers and commented-out code are left alone, a second space
        past 79 columns is rejected by the regression check (CGNU-F1), and a second pass changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    rule: tuple[str, ...] = ("jccs:gnu/global_scope/comment_sentences",)
    head: str = "/* a.c -- sentences.  */\n"
    source: str = head + "/* Lines are truncated here. the width is fixed. */\nint truncate_lines;\n"
    expected: str = head + "/* Lines are truncated here.  The width is fixed.  */\nint truncate_lines;\n"
    Assertion.eq(fixed(rule, source), expected, "two spaces and capital letter")
    Assertion.eq(fixed(rule, expected), expected, "second pass")
    block: str = head + "/* The width is set once.\n   the height follows.  */\nint size;\n"
    Assertion.eq(fixed(rule, block), head + "/* The width is set once.\n   The height follows.  */\nint size;\n", "sentence on the next line of a block comment")
    for label, text in (
        ("abbreviation", head + "/* Values are rounded approx. by the caller.  */\nint size;\n"),
        ("single letter", head + "/* Done in step b. then it stops.  */\nint size;\n"),
        ("version number", head + "/* Needs version 1.2. Older ones fail.  */\nint size;\n"),
        ("commented-out code", head + "/* size = compute(a); done. next one.  */\nint size;\n"),
    ):
        Assertion.eq(fixed(rule, text), text, label)
    full: str = head + "/* " + "x" * 65 + ". Next.  */\nint size;\n"
    outcome: FixOutcome = fix_unsafe(ruleset_rules("gnu"), full)
    Assertion.eq(outcome.contents["a.c"].decode("utf-8"), full, "line pushed past 79 columns")
    Assertion(any("line_length" in item.reason for file in outcome.files for item in file.rejected), "the column limit did not reject the second space")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the documentation template fixers (sources/fixers/comments.py).
JTT_JCCS_FIXERS_Comments: JarTest = JarTest()
JTT_JCCS_FIXERS_Comments.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Comments.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Comments))
