from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import FixContext, Fixer
from jccs_python.fixers import FIXERS
from jccs_python.fixers.code import CompareSingleton, RemoveSemicolon, SplitImports
from jccs_python.fixers.layout import (FixBlankLines, FixComment, FixContinuation, FixDocstringBlankLines, FixSpacing, Reindent, RemoveTrailingComma,
                                       TripleDoubleQuotes)
from jccs_python.verifier import PythonVerifier

from ..helpers import analyse, source, suite_exit_code


def _context(text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, data: Mapping[str, Any] | None = None) -> FixContext:
    """
        Fix context of a diagnostic at a position (the diagnostic is a stand-in: fixers read its location and data).

        Parameters
        ----------
        text : str
            Python text.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        parameters : Mapping[str, Any] | None
            Check parameters.
        data : Mapping[str, Any] | None
            Data of the diagnostic.

        Returns
        ----------
        FixContext
            The context, without unit (as JCCS gives it for an addon language).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=data or {})
    return FixContext(source(text), None, diagnostic, parameters or {})


def _apply(fixer: Fixer, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None,
           data: Mapping[str, Any] | None = None) -> str:
    """
        Text after the edits a fixer proposes for a diagnostic.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            Python text.
        line : int
            1-based line.
        column : int
            1-based column.
        parameters : Mapping[str, Any] | None
            Check parameters.
        data : Mapping[str, Any] | None
            Data of the diagnostic.

        Returns
        ----------
        str
            The new text.
    """
    for edit in sorted(fixer.propose(_context(text, line, column, parameters, data)), key=lambda edit: -edit.start):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _same_program(before: str, after: str) -> bool:
    """
        Whether the verifier of the frontend accepts a fix.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when accepted.
    """
    return PythonVerifier().same_program(analyse(before), analyse(after)) is None


def JT_fixers_declared() -> None:
    """
        Every fixer of plan 23 section 6 is registered once, for the `python` language.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    for kind in ("fix_spacing", "fix_blank_lines", "reindent", "fix_continuation", "fix_comment", "triple_double_quotes", "remove_trailing_comma",
                 "split_imports", "compare_singleton", "remove_semicolon", "fix_docstring_blank_lines"):
        Assertion.eq(kinds.count(kind), 1, f"{kind} once")
    for fixer in FIXERS:
        Assertion.eq(fixer.languages, ("python",), f"{fixer.kind} language")
        Assertion(bool(fixer.description), f"{fixer.kind} description")


def JT_fixers_spacing() -> None:
    """
        fix_spacing fixes the issue at the diagnostic only, is idempotent and keeps the program.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "spam( ham[1 ])\n"
    fixed: str = _apply(FixSpacing(), text, 1, 6, {"aspect": "inside_brackets"})
    Assertion.eq(fixed, "spam(ham[1 ])\n", "one issue")
    Assertion.eq(_apply(FixSpacing(), text, 1, 1, {"aspect": "inside_brackets"}), text, "nothing at another place")
    Assertion(_same_program(text, fixed), "verified")
    Assertion.eq(_apply(FixSpacing(), "def f(a = 1):\n    pass\n", 1, 8, {"aspect": "keyword_equals"}), "def f(a= 1):\n    pass\n", "E251 before")
    Assertion.eq(_apply(FixSpacing(), "x = a +  b\n", 1, 7, {"aspect": "operator_symmetry"}), "x = a + b\n", "symmetry")


def JT_fixers_blank_lines() -> None:
    """
        fix_blank_lines inserts and removes blank lines, keeping the line breaks of the file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "x = 1\ndef f():\n    pass\n"
    fixed: str = _apply(FixBlankLines(), text, 2, 1, {"aspect": "top_level", "count": 2})
    Assertion.eq(fixed, "x = 1\n\n\ndef f():\n    pass\n", "inserted")
    Assertion.eq(_apply(FixBlankLines(), fixed, 4, 1, {"aspect": "top_level", "count": 2}), fixed, "idempotent")
    Assertion.eq(_apply(FixBlankLines(), "def f():\n\n\n    return 1\n", 2, 1, {"aspect": "after_def_line"}), "def f():\n    return 1\n", "after def")
    Assertion(_same_program(text, fixed), "verified")


def JT_fixers_reindent() -> None:
    """
        reindent gives the same edits for every diagnostic, keeps the program, leaves strings alone and is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if x:\n\ty = '''\n\tvalue'''\n  # c\n\tz = 1\n"
    fixed: str = _apply(Reindent(), text, 2, 1, {"indent_size": 4})
    Assertion.eq(fixed, "if x:\n    y = '''\n\tvalue'''\n    # c\n    z = 1\n", "reindented")
    Assertion.eq(_apply(Reindent(), text, 5, 1), fixed, "same for another diagnostic, default size")
    Assertion.eq(_apply(Reindent(), fixed, 2, 1), fixed, "idempotent")
    Assertion(_same_program(text, fixed), "verified")


def JT_fixers_continuation() -> None:
    """
        fix_continuation aligns a continuation line and removes a backslash inside brackets.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_apply(FixContinuation(), "foo = f(a,\n    b)\n", 2, 5, {"aspect": "under_visual"}), "foo = f(a,\n        b)\n", "aligned")
    text: str = "x = [1, \\\n     2]\n"
    fixed: str = _apply(FixContinuation(), text, 1, 9, {"aspect": "redundant_backslash"})
    Assertion.eq(fixed, "x = [1,\n     2]\n", "backslash removed")
    Assertion(_same_program(text, fixed), "verified")


def JT_fixers_comment() -> None:
    """
        fix_comment changes the whitespace of comments only; several `#` are not fixed (the verifier would refuse).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_apply(FixComment(), "x = 1 # c\n", 1, 6, {"aspect": "inline_gap"}), "x = 1  # c\n", "gap")
    Assertion.eq(_apply(FixComment(), "x = 1  #  c\n", 1, 8, {"aspect": "inline_start"}), "x = 1  # c\n", "start")
    Assertion.eq(_apply(FixComment(), "#c\nx = 1\n", 1, 1, {"aspect": "block_start"}), "# c\nx = 1\n", "block start")
    Assertion.eq(_apply(FixComment(), "x = 1  ##c\n", 1, 8, {"aspect": "inline_start"}), "x = 1  ##c\n", "hashes left")
    Assertion(_same_program("x = 1  #  c\n", "x = 1  # c\n"), "verified")


def JT_fixers_quotes_and_commas() -> None:
    """
        triple_double_quotes rewrites strings and docstrings when their value allows it; remove_trailing_comma keeps
        the tree.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_apply(TripleDoubleQuotes(), "a = '''x'''\n", 1, 5), "a = \"\"\"x\"\"\"\n", "triple single")
    Assertion.eq(_apply(TripleDoubleQuotes(), "def f():\n    'Doc.'\n", 2, 5), "def f():\n    \"\"\"Doc.\"\"\"\n", "single-quoted docstring")
    Assertion.eq(_apply(TripleDoubleQuotes(), "a = '''say \"hi\"'''\n", 1, 5), "a = '''say \"hi\"'''\n", "refused before a closing quote")
    Assertion.eq(_apply(TripleDoubleQuotes(), "a = f'''{x}'''\n", 1, 5), "a = f'''{x}'''\n", "f-strings left alone")
    Assertion(_same_program("a = '''x'''\n", "a = \"\"\"x\"\"\"\n"), "quotes verified")
    text: str = "f(x, )\n"
    fixed: str = _apply(RemoveTrailingComma(), text, 1, 4, {"aspect": "same_line_redundant"})
    Assertion.eq(fixed, "f(x)\n", "comma removed")
    Assertion(_same_program(text, fixed), "comma verified")


def JT_fixers_docstring_blank_lines() -> None:
    """
        fix_docstring_blank_lines removes the blank lines before a function docstring and sets the ones after it to the
        expected number.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: FixDocstringBlankLines = FixDocstringBlankLines()
    Assertion.eq(_apply(fixer, "def f():\n\n    \"\"\"Doc.\"\"\"\n    return 1\n", 3, 5, {"aspect": "blank_before"}),
                 "def f():\n    \"\"\"Doc.\"\"\"\n    return 1\n", "before")
    Assertion.eq(_apply(fixer, "def f():\n    \"\"\"Doc.\"\"\"\n\n\n    return 1\n", 2, 5, {"aspect": "blank_after"}, {"expected": "0"}),
                 "def f():\n    \"\"\"Doc.\"\"\"\n    return 1\n", "after a function")
    Assertion.eq(_apply(fixer, "class A:\n    \"\"\"Doc.\"\"\"\n    x = 1\n", 2, 5, {"aspect": "blank_after"}, {"expected": "1"}),
                 "class A:\n    \"\"\"Doc.\"\"\"\n\n    x = 1\n", "after a class")
    Assertion.eq(_apply(fixer, "x = 'a'\n", 1, 5, {"aspect": "blank_after"}), "x = 'a'\n", "not a docstring")


def JT_fixers_unsafe() -> None:
    """
        The unsafe fixers split imports, compare with singletons by identity and remove semicolons, and refuse when a
        comment or a compound statement is in the way.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_apply(SplitImports(), "import os, sys as system\n", 1, 1), "import os\nimport sys as system\n", "import")
    Assertion.eq(_apply(SplitImports(), "if x:\n    from a.b import (c,\n        d as e)\n", 2, 5),
                 "if x:\n    from a.b import c\n    from a.b import d as e\n", "from import, indented")
    Assertion.eq(_apply(SplitImports(), "import os  # one\n", 1, 1), "import os  # one\n", "one name")
    Assertion.eq(_apply(CompareSingleton(), "if x == None and y != None:\n    pass\n", 1, 18), "if x == None and y is not None:\n    pass\n", "None")
    Assertion.eq(_apply(CompareSingleton(), "ok = flag == True or other == False\n", 1, 22), "ok = flag == True or not other\n", "False")
    Assertion.eq(_apply(CompareSingleton(), "ok = True == flag\n", 1, 6), "ok = flag\n", "True on the left")
    Assertion.eq(_apply(CompareSingleton(), "if not x is None:\n    pass\n", 1, 4), "if x is not None:\n    pass\n", "not is")
    Assertion.eq(_apply(RemoveSemicolon(), "a = 1; b = 2\n", 1, 6), "a = 1\nb = 2\n", "split")
    Assertion.eq(_apply(RemoveSemicolon(), "a = 1;  # c\n", 1, 6), "a = 1  # c\n", "trailing before a comment")
    Assertion.eq(_apply(RemoveSemicolon(), "if x: a = 1; b = 2\n", 1, 12), "if x: a = 1; b = 2\n", "compound left alone")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.fixers: each fixer edits, idempotence, verifier acceptance, refusals.
JTT_PYTHON_UNITS_Fixers: JarTest = JarTest()
JTT_PYTHON_UNITS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Fixers))
