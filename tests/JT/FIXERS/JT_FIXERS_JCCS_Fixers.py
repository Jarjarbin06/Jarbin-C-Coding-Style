from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import ProjectConfig
from sources.constants import BUILTIN_RULES_DIRECTORY
from sources.fixers.names import VANILLA_FIXER_NAMES as FIX_KINDS
from sources.errors.config import RuleDefinitionError
from sources.rules.loader import load_rule_text
from sources.engine.plan import ActivePlan, build_plan
from sources.fixers.engine import FixOutcome, fix_project
from sources.fixers.registry import FIXERS
from sources.fixers.text import expand_tabs, nearest_multiple
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()


def fix(rule: str, text: str, path: str = "a.c") -> str:
    """
        Fix one file with one rule and return the fixed text.

        Parameters
        ----------
        rule : str
            Rule ID (`<category>/<name>`).
        text : str
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        str
            The fixed content.
    """
    return outcome(rule, text.encode("utf-8"), path).contents[path].decode("utf-8")


def outcome(rule: str, content: bytes, path: str = "a.c") -> FixOutcome:
    """
        Fix one file with one rule.

        Parameters
        ----------
        rule : str
            Rule ID.
        content : bytes
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        FixOutcome
            The outcome.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=(rule,))
    return fix_project(plan, {path: content})


def JT_fixers_registry() -> None:
    """
        Every fix kind the loader accepts has a fixer, and every fixer is declared.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(set(FIXERS), set(FIX_KINDS), "FIX_KINDS and FIXERS differ")
    used: set[str] = {check.fix_kind for rule in CATALOG.rules.values() for check in rule.checks if check.fix_kind}
    Assertion.eq(used, set(FIX_KINDS), "a fixer is not used by any rule")
    path: Path = BUILTIN_RULES_DIRECTORY / "global_scope/trailing_spaces.ini"
    text: str = path.read_text(encoding="utf-8").replace("fix.kind = strip_trailing_whitespace", "fix.kind = strip_trailing_whitespaces")
    try:
        load_rule_text(text, "global_scope", "trailing_spaces", base_directory=path.parent)
    except RuleDefinitionError as error:
        Assertion("Did you mean 'strip_trailing_whitespace'?" in str(error), "no suggestion for an unknown fix.kind")
    else:
        Assertion(False, "unknown fix.kind accepted")


def JT_fixers_helpers() -> None:
    """
        Tab expansion and nearest indentation level.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(expand_tabs("\t", 4), "    ", "tab not expanded")
    Assertion.eq(expand_tabs("  \t ", 4), "     ", "tab stop ignored")
    Assertion.eq(nearest_multiple(5, 4), 4, "5 not rounded down")
    Assertion.eq(nearest_multiple(6, 4), 8, "tie not rounded up")
    Assertion.eq(nearest_multiple(2, 4, low=8), 8, "low bound ignored")
    Assertion.eq(nearest_multiple(6, 4, high=4), 4, "high bound ignored")


def JT_fixers_file_layout() -> None:
    """
        C-G7, C-G8, C-A3 and C-G6 fixes.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(fix("jccs:epitech/global_scope/trailing_spaces", "int a; \t\nint b;\n"), "int a;\nint b;\n", "C-G7")
    Assertion.eq(fix("jccs:epitech/global_scope/leading_trailing_lines", "\n \n\nint a;\n\n\n\n"), "int a;\n\n", "C-G8")
    Assertion.eq(fix("jccs:epitech/advanced/line_break_at_end_of_file", "int a;"), "int a;\n", "C-A3")
    Assertion.eq(fix("jccs:epitech/global_scope/line_endings", "int a;\r\nint b;\rint c;\n"), "int a;\nint b;\nint c;\n", "C-G6")
    kept: str = fix("jccs:epitech/global_scope/line_endings", "#define A 1 + \\\n    2\n")
    Assertion.eq(kept, "#define A 1 + \\\n    2\n", "backslash ending changed")


def JT_fixers_indentation() -> None:
    """
        C-L2 (tabs, whole levels) and C-G3 fixes.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/indentation"
    Assertion.eq(fix(rule, "int f(void)\n{\n\treturn 0;\n}\n"), "int f(void)\n{\n    return 0;\n}\n", "tab not replaced")
    Assertion.eq(fix(rule, "int f(void)\n{\n      return 0;\n}\n"), "int f(void)\n{\n    return 0;\n}\n", "6 spaces not set to the expected level")
    directive: str = "#ifndef A\n#define A\n  #ifdef B\n#include <b.h>\n  #endif\n#endif\n"
    expected: str = "#ifndef A\n    #define A\n    #ifdef B\n        #include <b.h>\n    #endif\n#endif\n"
    Assertion.eq(fix("jccs:epitech/global_scope/indentation_of_preprocessor", directive, "a.h"), expected, "C-G3")


def JT_fixers_spacing() -> None:
    """
        C-L3 and C-V3 spacing fixes, and the cases that must be left alone.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/spaces"
    source: str = (
        "int f(int a, int b)\n{\n    int  c = a+b*2;\n\n    g (a , b);\n    c = sizeof (int);\n"
        "    for (c = 0;c < 2; c++)\n        c++ ;\n    if(a)\n        return(c);\n    return !a;\n}\n"
    )
    expected: str = (
        "int f(int a, int b)\n{\n    int c = a + b * 2;\n\n    g(a, b);\n    c = sizeof(int);\n"
        "    for (c = 0; c < 2; c++)\n        c++;\n    if (a)\n        return (c);\n    return !a;\n}\n"
    )
    Assertion.eq(fix(rule, source), expected, "C-L3")
    Assertion.eq(fix(rule, "int f(int a)\n{\n    return a\t+ 1;\n}\n"), "int f(int a)\n{\n    return a + 1;\n}\n", "tab separator")
    pointers: str = "int f(char* s, char const * t)\n{\n    return (int*)s == * t;\n}\n"
    Assertion.eq(fix("jccs:epitech/variables_and_types/pointers", pointers), "int f(char *s, char const *t)\n{\n    return (int *)s == *t;\n}\n", "C-V3")
    hostile: str = "int f(int y)\n{\n    return - -y;\n}\n"
    result: FixOutcome = outcome(rule, hostile.encode())
    Assertion(result.contents["a.c"].decode() == hostile, "'- -y' merged into '--y'")
    Assertion(any("more than whitespace" in item.reason for file in result.files for item in file.rejected), "token change not rejected")
    split: str = "int f(int a)\n{\n    return g(a,\n        a);\n}\n"
    Assertion.eq(fix(rule, split), split, "line break after a comma removed")


def JT_fixers_braces() -> None:
    """
        C-L4 fixes: function bodies, blocks, else, records; comments stop the fix.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/curly_brackets"
    source: str = (
        "struct s\n{\n    int a;\n};\n\nint f(int c) {\n    if (c)\n    {\n        return 1;\n    }\n"
        "    if (c) {\n        return 2;\n    }\n    else {\n        return 3;\n    }\n}\n"
    )
    expected: str = (
        "struct s {\n    int a;\n};\n\nint f(int c)\n{\n    if (c) {\n        return 1;\n    }\n"
        "    if (c) {\n        return 2;\n    } else {\n        return 3;\n    }\n}\n"
    )
    Assertion.eq(fix(rule, source), expected, "C-L4")
    inline: str = "int f(int c)\n{\n    if (c) { return 1; }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, inline), "int f(int c)\n{\n    if (c) {\n        return 1;\n    }\n    return 0;\n}\n", "single-line block")
    block: str = "int f(int c)\n{\n    if (c) /* why */\n    {\n        return 1;\n    }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, block), block.replace("/* why */\n    {", "/* why */ {"), "brace not joined after a block comment")
    line: str = "int f(int c)\n{\n    if (c) // why\n    {\n        return 1;\n    }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, line), line, "brace moved into a line comment")


def JT_fixers_blank_lines() -> None:
    """
        C-G2 and C-L6 fixes.

        Returns
        ----------
        None
            Nothing.
    """
    functions: str = "int a(void)\n{\n    return 0;\n}\nint b(void)\n{\n    return 1;\n}\n\n\n/* doc */\nint c(void)\n{\n    return 2;\n}\n"
    expected: str = "int a(void)\n{\n    return 0;\n}\n\nint b(void)\n{\n    return 1;\n}\n\n/* doc */\nint c(void)\n{\n    return 2;\n}\n"
    Assertion.eq(fix("jccs:epitech/global_scope/separation_of_functions", functions), expected, "C-G2")
    body: str = "int f(int a)\n{\n    int b = a;\n    b++;\n\n    return b;\n}\n"
    Assertion.eq(fix("jccs:epitech/layout_inside_a_function_scope/blank_lines", body), "int f(int a)\n{\n    int b = a;\n\n    b++;\n    return b;\n}\n", "C-L6")


def JT_fixers_encoding() -> None:
    """
        Inserted line breaks follow the file, the BOM is kept, invalid UTF-8 files are never touched.

        Returns
        ----------
        None
            Nothing.
    """
    crlf: bytes = b"int a(void)\r\n{\r\n    return 0;\r\n}\r\nint b(void)\r\n{\r\n    return 1;\r\n}\r\n"
    fixed: bytes = outcome("jccs:epitech/global_scope/separation_of_functions", crlf).contents["a.c"]
    Assertion(b"}\r\n\r\nint b" in fixed and b"\n\n" not in fixed.replace(b"\r\n", b"R"), "inserted line break is not CRLF")
    bom: bytes = b"\xef\xbb\xbfint a; \n"
    Assertion.eq(outcome("jccs:epitech/global_scope/trailing_spaces", bom).contents["a.c"], b"\xef\xbb\xbfint a;\n", "BOM lost")
    invalid: bytes = b"int a; \n/* \xff */\n"
    result: FixOutcome = outcome("jccs:epitech/global_scope/trailing_spaces", invalid)
    Assertion(result.contents["a.c"] == invalid and not result.files, "invalid UTF-8 file fixed")


def JT_fixers_engine() -> None:
    """
        Passes reach a fixpoint, fixing twice changes nothing, and the remaining diagnostics are reported.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig())
    source: bytes = (
        b"\n/*\n** EPITECH PROJECT, 2026\n** x\n** File description:\n** x\n*/\n\nint f(int a) {\n\tint  b = a+1;\n"
        b"    if(b)\n    {\n        b++ ;\n    }\n    return b; \n}\nint g(void)\n{\n    return 0;\n}"
    )
    first: FixOutcome = fix_project(plan, {"src/a.c": source})
    Assertion(first.converged and first.files and first.files[0].changed, "nothing fixed or no fixpoint")
    Assertion(not any(file.rejected for file in first.files), "a fix was rejected")
    Assertion(not [item for item in first.result.diagnostics if item.fix_kind and not item.review], "fixable findings remain")
    second: FixOutcome = fix_project(plan, dict(first.contents))
    Assertion(not any(file.changed for file in second.files), "fixing twice changed the file")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixers (sources/fixers/).
JTT_JCCS_FIXERS_Fixers: JarTest = JarTest()
JTT_JCCS_FIXERS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Fixers))
