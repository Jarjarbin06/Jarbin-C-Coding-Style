from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_fix

from sources.constants import SPLICE_PROOF
from sources.fixers.verify import stream_proof
from tests.JT.helpers import suite_exit_code


def fix_ruleset(ruleset: str, text: str, *rules: str, unsafe: bool = False, path: str = "a.c") -> Any:
    """
        `jccs check --fix` (`--unsafe-fixes` with `unsafe`) of one file with a ruleset, restricted to some rules.

        Parameters
        ----------
        ruleset : str
            Ruleset of C (`epitech`, `gnu`, `linux`).
        text : str
            Content of the file.
        *rules : str
            Rules kept (codes or IDs; none: the whole ruleset).
        unsafe : bool
            Whether unsafe fixes are applied.
        path : str
            File name.

        Returns
        ----------
        Any
            The `FixResult`.
    """
    return run_fix({path: text}, f"[rulesets]\nc = {ruleset}\n", only=rules, unsafe=unsafe)


def fixed(ruleset: str, text: str, *rules: str, unsafe: bool = False, path: str = "a.c") -> str:
    """
        Fixed text of a file, checked to be a fixpoint: fixing it again changes nothing and applies no fix.

        Parameters
        ----------
        ruleset : str
            Ruleset of C.
        text : str
            Content of the file.
        *rules : str
            Rules kept.
        unsafe : bool
            Whether unsafe fixes are applied.
        path : str
            File name.

        Returns
        ----------
        str
            The fixed text.
    """
    first: str = fix_ruleset(ruleset, text, *rules, unsafe=unsafe, path=path).files[path]
    again: Any = fix_ruleset(ruleset, first, *rules, unsafe=unsafe, path=path)
    Assertion.eq((again.files[path], again.applied), (first, ()), f"fixing {ruleset} twice changed the file")
    return first


def refused(ruleset: str, cases: dict[str, str], *rules: str, unsafe: bool = False, path: str = "a.c") -> None:
    """
        Check that each case is left unchanged by the fix.

        Parameters
        ----------
        ruleset : str
            Ruleset of C.
        cases : dict[str, str]
            Contents by label.
        *rules : str
            Rules kept.
        unsafe : bool
            Whether unsafe fixes are applied.
        path : str
            File name.

        Returns
        ----------
        None
            Nothing.
    """
    for label, text in cases.items():
        Assertion.eq(fix_ruleset(ruleset, text, *rules, unsafe=unsafe, path=path).files[path], text, f"{ruleset}: {label} changed")


# ---------------------------------------------------------------------------
# Layout and line fixes
# ---------------------------------------------------------------------------

def JT_break_before_operator() -> None:
    """
        V-07 `break_before_operator` (CGNU-L5): the operator that ends a line goes to the start of the next one; a splice
        and a string operand are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "/* F.  */\nint\nf (int a, int b)\n{\n%s  return a;\n}\n"
    source: str = body % "  if (a &&\n      b)\n    a =\n      b + 1;\n"
    Assertion.eq(fixed("gnu", source, "CGNU-L5"), body % "  if (a\n      && b)\n    a\n      = b + 1;\n", "operators")
    refused("gnu", {
        "splice": body % "  if (a && \\\n      b)\n    a = 1;\n",
        "string": "/* S.  */\nchar const *s;\n/* F.  */\nvoid\nf (void)\n{\n  s =\n    \"text\";\n}\n",
    }, "CGNU-L5")


def JT_join_else_if() -> None:
    """
        V-08 `join_else_if` (CGNU-C1 `else_if`): `else` then `if` on the next line become `else if`, and the nested
        statement moves one level left; a comment between, a tab and a block comment inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "/* P.  */\nvoid\nplay (int foo, int bar)\n{\n  if (foo)\n    win ();\n%s}\n"
    source: str = body % "  else\n    if (bar)\n      {\n        lose ();\n      }\n    else\n      win ();\n"
    Assertion.eq(fixed("gnu", source, "CGNU-C1"), body % "  else if (bar)\n    {\n      lose ();\n    }\n  else\n    win ();\n", "else if")
    refused("gnu", {
        "comment between": body % "  else /* c */\n    if (bar)\n      lose ();\n",
        "tab": body % "  else\n\tif (bar)\n\t  lose ();\n",
        "block comment": body % "  else\n    if (bar)\n      /* a\n         b */\n      lose ();\n",
    }, "CGNU-C1")


def JT_join_continued_lines() -> None:
    """
        V-10 `join_continued_lines` (C-G6 `backslash_end`, C-H3 `single_line`), safe with the proof `splice_only`: the
        backslash and the line break go, one space stays where whitespace was, a function-like macro stays one; a
        backslash in a string or a `//` comment, a splice inside a token and a line pushed past C-F3 are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "#define ADD(a, b) a + \\\n    b\n#define F\\\n(x) x\n#define G \\\n(x) x\nint total = 1 + \\\n    2;\n"
    Assertion.eq(fixed("epitech", source, "C-G6", "C-H3", path="a.h"), "#define ADD(a, b) a + b\n#define F(x) x\n#define G (x) x\nint total = 1 + 2;\n", "joined")
    refused("epitech", {
        "string": "char const *s = \"abc\\\ndef\";\n",
        "line comment": "// note \\\nint x;\n",
        "inside a token": "in\\\nt x;\n",
    }, "C-G6", path="a.h")
    long: str = "#define LONG_NAME_OF_A_MACRO (FIRST_VERY_LONG_OPERAND + SECOND_OPERAND + \\\n    THIRD_OPERAND)\n"
    Assertion.eq(fix_ruleset("epitech", long, "C-G6", "C-F3", path="a.h").files["a.h"], long, "line pushed past C-F3")
    Assertion(stream_proof("#define F\\\n(x) x\n", "#define F(x) x\n", (SPLICE_PROOF,)), "splice_only refused a join")
    Assertion(not stream_proof("#define F\\\n(x) x\n", "#define F (x) x\n", (SPLICE_PROOF,)), "splice_only accepted an object-like macro")
    Assertion(not stream_proof("#define F\\\n(x) x\n", "#define F(x) x\n", ()), "whitespace_only accepted a removed splice")


def JT_place_braces_comment_fallback() -> None:
    """
        V-57: a `}` followed by a `//` comment, with its `else` on the next line, is joined to the `else` and the
        comment goes to the end of the line of the keyword, as an unsafe fallback of `place_braces`; plain `--fix` and a
        comment on the line of the keyword leave it alone.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "int f(int a)\n{\n    if (a) {\n        a++;\n%s        a--;\n    }\n    return a;\n}\n"
    source: str = body % "    } // c\n    else {\n"
    Assertion.eq(fixed("epitech", source, "C-L4", unsafe=True), body % "    } else { // c\n", "moved comment")
    refused("epitech", {"safe only": source}, "C-L4")
    refused("epitech", {"comment on the else line": body % "    } // c\n    else { // d\n"}, "C-L4", unsafe=True)


# ---------------------------------------------------------------------------
# Comment fixes
# ---------------------------------------------------------------------------

def JT_reflow_block_comment() -> None:
    """
        V-49 `reflow_block_comment` (CLINUX-F6 `multi_line`, unsafe): a multi-line comment gets `/*` alone, ` * ` lines
        and ` */` alone at its indentation; code on its line, ASCII art and a line past 80 columns are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "/* Count the users\n * that are logged in.\n */\nint first;\n/*\n  without a star\n */\nint second;\n/**\n * with text before the end */\nint third;\n"
    expected: str = "/*\n * Count the users\n * that are logged in.\n */\nint first;\n/*\n * without a star\n */\nint second;\n/**\n * with text before the end\n */\nint third;\n"
    Assertion.eq(fixed("linux", source, "CLINUX-F6", unsafe=True), expected, "reflowed")
    refused("linux", {
        "code on the line": "int x; /* a\n   b */\n",
        "ascii art": "/* +-----+\n   | a   | */\nint x;\n",
        "too long": "/* " + "word " * 16 + "\n   " + "word " * 15 + "*/\nint x;\n",
    }, "CLINUX-F6", unsafe=True)
    refused("linux", {"safe only": source}, "CLINUX-F6")


def JT_remove_modeline() -> None:
    """
        V-50 `remove_modeline` (CLINUX-G4, unsafe): a comment holding only a modeline goes with its line (or with the
        space before it after code), a modeline line inside a longer comment goes alone, an emacs block from
        `Local Variables:` to `End:`; a modeline sharing its line with other text is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = (
        "/* -*- mode: c -*- */\n/*\nLocal Variables:\nc-basic-offset: 8\nEnd:\n*/\n/*\n * Driver notes.\n * vim: set sw=8 noet:\n */\n"
        "/* vim: set ts=8: \n * More notes.\n */\nint x; /* vim:set ts=8: */\n"
    )
    expected: str = "/*\n * Driver notes.\n */\n/*\n * More notes.\n */\nint x;\n"
    Assertion.eq(fixed("linux", source, "CLINUX-G4", unsafe=True), expected, "modelines")
    refused("linux", {
        "shared line": "/* Notes -*- mode: c -*- */\nint x;\n",
        "no end": "/*\nLocal Variables:\n*/\nint x;\n",
        "string": "char const *m = \"vim: set ts=8\";\n",
    }, "CLINUX-G4", unsafe=True)
    refused("linux", {"safe only": source}, "CLINUX-G4")


def JT_header_file_name() -> None:
    """
        V-51 `header_file_name` (CGNU-G3 `file_name`, unsafe): the header gets `name.c -- `, a wrong leading file name
        is replaced, a one-line header past 79 columns is rewrapped; an empty comment is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(fixed("gnu", "/* Helpers.  */\nint total;\n", "CGNU-G3", unsafe=True, path="b.c"), "/* b.c -- Helpers.  */\nint total;\n", "named")
    Assertion.eq(fixed("gnu", "/* old.c -- helpers.  */\nint total;\n", "CGNU-G3", unsafe=True, path="b.c"), "/* b.c -- helpers.  */\nint total;\n", "renamed")
    long: str = "/* Helpers for the long and complicated parser of the configuration files.  */\nint total;\n"
    expected: str = "/* tools.c -- Helpers for the long and complicated parser of the configuration\n   files.  */\nint total;\n"
    Assertion.eq(fixed("gnu", long, "CGNU-G3", "CGNU-F1", unsafe=True, path="tools.c"), expected, "rewrapped")
    refused("gnu", {"empty": "/* */\nint total;\n"}, "CGNU-G3", unsafe=True, path="b.c")
    refused("gnu", {"safe only": "/* Helpers.  */\nint total;\n"}, "CGNU-G3", path="b.c")


def JT_conditional_elif_chains() -> None:
    """
        V-58 `comment_conditional`: in a chain, `#else` and `#endif` state the condition of the last `#elif` branch
        (`#elifndef` negated) for GNU, and the Linux `#endif` writes it as the branch does; a continued branch is left
        alone.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "int a;\nint b;\nint c;\nint d;\nint e;\nint f;\n"
    chain: str = f"#ifdef X\n{body}#elifndef Y\n{body}#else\n{body}#endif\n"
    Assertion.eq(fixed("gnu", chain, "CGNU-G7", unsafe=True), f"#ifdef X\n{body}#elifndef Y\n{body}#else /* Y */\n{body}#endif /* Y */\n", "gnu #elifndef")
    refused("gnu", {"continued branch": f"#ifdef X\n{body}#elif A \\\n  && B\n{body}#endif\n"}, "CGNU-G7", unsafe=True)
    long: str = "".join(f"int item_{number}(void);\n" for number in range(11))
    Assertion.eq(fixed("linux", f"#if A\n#elif defined(CONFIG_B)\n{long}#endif\n", "CLINUX-H2", unsafe=True, path="a.h"),
                 f"#if A\n#elif defined(CONFIG_B)\n{long}#endif /* defined(CONFIG_B) */\n", "linux #elif")


def JT_kernel_doc_from_comment() -> None:
    """
        V-59 `insert_kernel_doc` (CLINUX-F6 `exported`): a block comment before an exported function becomes its
        kernel-doc comment, on one line or in the multi-line layout, a leading `name -` dropped; a `//` comment and a
        comment separated by an empty line are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    function: str = "int count(void)\n{\n\treturn 0;\n}\nEXPORT_SYMBOL(count);\n"
    Assertion.eq(fixed("linux", "/* count - Count the users. */\n" + function, "CLINUX-F6", unsafe=True), "/** count() - Count the users. */\n" + function, "one line")
    Assertion.eq(fixed("linux", "/* Count the users\n * that are logged in.\n */\n" + function, "CLINUX-F6", unsafe=True),
                 "/**\n * count() - Count the users\n * that are logged in.\n */\n" + function, "multi-line")
    refused("linux", {
        "line comment": "// Count the users.\n" + function,
        "empty line between": "/* Count the users. */\n\n" + function,
    }, "CLINUX-F6", unsafe=True)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the plan 28 M4 layout, line and comment fixes (V-07, V-08, V-10, V-49 to V-51, V-57 to V-59).
JTT_JCCS_FIXERS_Coverage: JarTest = JarTest()
JTT_JCCS_FIXERS_Coverage.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Coverage.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Coverage))
