import ast
import configparser
import warnings
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import FixContext, Fixer
from jccs_python.fixers import FIXERS
from jccs_python.fixers.code import (PRECEDENCE_ATOM, PRECEDENCE_NOT, PRECEDENCE_OR, PRECEDENCE_TEST, CompareSingleton, RemoveRedundantParens,
                                     RemoveSemicolon, SplitCompound, SplitImports, parenthesize_if_needed, precedence, split_statements)
from jccs_python.fixers.proofs import code_dump, expected_tree, parse
from jccs_python.fixers.layout import (AddTrailingComma, FixBlankLines, FixComment, FixContinuation, FixDocstringBlankLines, FixQuotes, FixSpacing,
                                       Reindent, RemoveTrailingComma, TripleDoubleQuotes, file_layout)
from jccs_python.primitives.layout import unescape_quote
from jccs_python.parsing import quiet_parse
from jccs_python.verifier import PythonVerifier

from ..helpers import analyse, source, suite_exit_code
from ..projects import RULESETS_DIRECTORY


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
                 "split_imports", "compare_singleton", "remove_semicolon", "fix_docstring_blank_lines", "split_compound", "remove_redundant_parens",
                 "add_trailing_comma", "fix_quotes"):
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
    Assertion.eq(_apply(TripleDoubleQuotes(), "a = '''say \"hi\"'''\n", 1, 5), 'a = """say "hi\\""""\n', "final quote escaped (plan 28, P-48)")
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


def JT_fixers_compare_singleton_precedence() -> None:
    """
        compare_singleton keeps the parentheses an operand needs, puts the singleton on the right, uses the fewest
        parentheses, refuses two booleans, and is idempotent; each result parses to the expected tree.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str, str], ...] = (
        ("if (a or b) == None:\n    pass\n", 1, 13, "if (a or b) is None:\n    pass\n", "BoolOp operand"),
        ("if None != a:\n    pass\n", 1, 9, "if a is not None:\n    pass\n", "singleton on the right"),
        ("if (a or b) == False:\n    pass\n", 1, 13, "if not (a or b):\n    pass\n", "not of a BoolOp"),
        ("if c and (a or b) == True:\n    pass\n", 1, 19, "if c and (a or b):\n    pass\n", "kept operand inside and"),
        ("if (a if b else c) != None:\n    pass\n", 1, 20, "if (a if b else c) is not None:\n    pass\n", "IfExp operand"),
        ("if (lambda: a) == None:\n    pass\n", 1, 16, "if (lambda: a) is None:\n    pass\n", "Lambda operand"),
        ("if (x := a) == None:\n    pass\n", 1, 13, "if (x := a) is None:\n    pass\n", "NamedExpr operand"),
        ("if (a +\n        b) == None:\n    pass\n", 2, 12, "if (a +\n        b) is None:\n    pass\n", "multi-line operand"),
        ("if not (a or b) is b:\n    pass\n", 1, 4, "if (a or b) is not b:\n    pass\n", "not is with a BoolOp"),
        ("if ((a)) == None:\n    pass\n", 1, 11, "if a is None:\n    pass\n", "needless parentheses dropped"),
        ("if (a < b) == None:\n    pass\n", 1, 12, "if (a < b) is None:\n    pass\n", "Compare operand not chained"),
    )
    for text, line, column, expected, label in cases:
        fixed: str = _apply(CompareSingleton(), text, line, column)
        Assertion.eq(fixed, expected, label)
        Assertion.eq(_apply(CompareSingleton(), fixed, line, column), fixed, f"{label}: idempotent")
    Assertion.eq(_apply(CompareSingleton(), "ok = True == False\n", 1, 6), "ok = True == False\n", "two booleans refused")
    Assertion.eq(_apply(CompareSingleton(), "ok = (a or  # c\n      b) == None\n", 1, 6), "ok = (a or  # c\n      b) == None\n", "comment refused")


def JT_fixers_expected_tree() -> None:
    """
        expected_tree accepts a text that parses to the tree with the node replaced, refuses another grouping or a
        syntax error, and leaves the tree unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "x = (a or b) == None\n"
    tree: Any = ast.parse(text)
    node: Any = tree.body[0].value
    before: str = ast.dump(tree)
    replacement: ast.AST = ast.Compare(left=node.left, ops=[ast.Is()], comparators=node.comparators)
    Assertion(expected_tree(tree, node, replacement, "x = (a or b) is None\n"), "grouping kept")
    Assertion(not expected_tree(tree, node, replacement, "x = a or b is None\n"), "other grouping refused")
    Assertion(not expected_tree(tree, node, replacement, "x = (a or b is None\n"), "syntax error refused")
    Assertion.eq(ast.dump(tree), before, "tree restored")


def JT_fixers_quiet_parse() -> None:
    """
        The fixers and the verifier parse a file with an invalid escape sequence without printing a SyntaxWarning, and
        quiet_parse raises the errors of ast.parse.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = 'import re\nPATTERN = re.compile("\\d")\nif PATTERN == None:\n    pass\nx = 1; y = 2\n'
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Assertion(parse(text) is not None, "parsed")
        Assertion.eq(_apply(CompareSingleton(), text, 3, 12), text.replace("PATTERN == None", "PATTERN is None"), "fixed")
        Assertion(code_dump(text) is not None, "code dump")
        Assertion(_same_program(text, text.replace("x = 1; y = 2", "x = 1\ny = 2")), "verified")
        Assertion(isinstance(quiet_parse("x", mode="eval"), ast.Expression), "eval mode")
    Assertion.eq([str(item.message) for item in caught], [], "no warning")
    try:
        quiet_parse("def f(:\n")
        raised: bool = False
    except SyntaxError:
        raised = True
    Assertion(raised, "syntax error raised")


def JT_fixers_remove_semicolon_safe() -> None:
    """
        remove_semicolon keeps the syntax tree: the verifier proves every split and trailing removal, refuses nothing it
        proposes, and a second pass proposes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str], ...] = (
        ("do_one(); do_two(); do_three()\n", 1, 9, "do_one()\ndo_two(); do_three()\n"),
        ("do_one();\n", 1, 9, "do_one()\n"),
        ("def f():\n    a = 1; return a\n", 2, 10, "def f():\n    a = 1\n    return a\n"),
        ("x = [1,\n     2]; y = 3\n", 2, 8, "x = [1,\n     2]\ny = 3\n"),
    )
    for text, line, column, expected in cases:
        fixed: str = _apply(RemoveSemicolon(), text, line, column)
        Assertion.eq(fixed, expected, repr(text))
        Assertion(_same_program(text, fixed), f"{text!r}: verified")
    Assertion.eq(_apply(RemoveSemicolon(), "do_one()\n", 1, 9), "do_one()\n", "idempotent")
    Assertion.eq(_apply(RemoveSemicolon(), "while x: a = 1; b = 2\n", 1, 15), "while x: a = 1; b = 2\n", "compound body refused")
    Assertion.eq(_apply(RemoveSemicolon(), "s = 'a;b'\n", 1, 7), "s = 'a;b'\n", "semicolon in a string")
    for path in ("pep8/statements/semicolon_compound.ini", "google/layout/semicolons.ini"):
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        parser.read(RULESETS_DIRECTORY / path, encoding="utf-8")
        check: Any = parser["check:semicolon"]
        Assertion.eq((check.get("fix"), check.get("fix.kind")), ("safe", "python:remove_semicolon"), f"{path}: safe fix")


def _safe_cases(fixer: Fixer, cases: tuple[tuple[str, int, int, str], ...], parameters: Mapping[str, Any] | None = None) -> None:
    """
        Assert the result of a safe fixer on each case, that the verifier proves it, and that a second pass at the same
        place proposes nothing (idempotence).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        cases : tuple[tuple[str, int, int, str], ...]
            (text, line, column, expected text); the expected text equals the text for a refused case.
        parameters : Mapping[str, Any] | None
            Check parameters.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, column, expected in cases:
        fixed: str = _apply(fixer, text, line, column, parameters)
        Assertion.eq(fixed, expected, f"{fixer.kind}: {text!r}")
        Assertion(_same_program(text, fixed), f"{fixer.kind}: {text!r} verified")
        Assertion.eq(_apply(fixer, fixed, line, column, parameters), fixed, f"{fixer.kind}: {text!r} idempotent")


def _declares(path: str, check: str, kind: str) -> None:
    """
        Assert that a check of a rule file declares a safe fix of a kind.

        Parameters
        ----------
        path : str
            Rule file, relative to the rulesets directory.
        check : str
            Check identifier.
        kind : str
            Fix kind, qualified.

        Returns
        ----------
        None
            Nothing.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.read(RULESETS_DIRECTORY / path, encoding="utf-8")
    section: Any = parser[f"check:{check}"]
    Assertion.eq((section.get("fix"), section.get("fix.kind")), ("safe", kind), f"{path}: safe fix")


def JT_fixers_precedence() -> None:
    """
        The precedence helpers rank expressions as the grammar does, and parenthesize_if_needed wraps only an
        expression that binds looser than its place.

        Returns
        ----------
        None
            Nothing.
    """
    def expression(text: str) -> ast.AST:
        """
            Expression node of a text.

            Parameters
            ----------
            text : str
                Python expression.

            Returns
            ----------
            ast.AST
                The node.
        """
        return quiet_parse(text, mode="eval").body

    Assertion.eq(precedence(expression("a or b")), PRECEDENCE_OR, "or")
    Assertion.eq(precedence(expression("not a")), PRECEDENCE_NOT, "not")
    Assertion.eq(precedence(expression("a if b else c")), PRECEDENCE_TEST, "conditional")
    Assertion.eq(precedence(expression("f(a)")), PRECEDENCE_ATOM, "call")
    Assertion(precedence(expression("a + b")) < precedence(expression("a * b")) < precedence(expression("a ** b")), "arithmetic order")
    Assertion(precedence(expression("(x := 1)")) < precedence(expression("(yield)")) < PRECEDENCE_TEST, "named and yield")
    Assertion.eq(parenthesize_if_needed("a or b", expression("a or b"), PRECEDENCE_NOT), "(a or b)", "wrapped")
    Assertion.eq(parenthesize_if_needed("a + b", expression("a + b"), PRECEDENCE_NOT), "a + b", "bare")


def JT_fixers_split_compound() -> None:
    """
        split_compound moves the body after a header colon onto its own lines, one level deeper, keeps the comment on
        the last line and drops a trailing semicolon; it refuses a body continued across lines, tab indentation, a new
        line over 79 columns and a new blank-line problem (E301); every rule of plan 28 P-01 declares it safe.

        Returns
        ----------
        None
            Nothing.
    """
    long_call: str = "call(" + "a" * 75 + ")"
    _safe_cases(SplitCompound(), (
        ("if foo == 'blah': do_blah_thing()\n", 1, 17, "if foo == 'blah':\n    do_blah_thing()\n"),
        ("if a: x = 3; y = 4  # c\n", 1, 5, "if a:\n    x = 3\n    y = 4  # c\n"),
        ("def f():\n    try: g()\n    finally: h()\n", 3, 12, "def f():\n    try: g()\n    finally:\n        h()\n"),
        ("if (a and\n        b): x\n", 2, 11, "if (a and\n        b):\n    x\n"),
        ("while t: t = f()\nelse: pass\n", 2, 5, "while t: t = f()\nelse:\n    pass\n"),
        ("if a: x;\n", 1, 5, "if a:\n    x\n"),
        ("if a:\r\n    pass\nelse: b\r\n", 3, 5, "if a:\r\n    pass\nelse:\r\n    b\r\n"),
        ("if a: f(1,\n        2)\n", 1, 5, "if a: f(1,\n        2)\n"),
        ("if a: s = 'x\\\n'\n", 1, 5, "if a: s = 'x\\\n'\n"),
        ("if x:\n\tif a: b\n", 2, 6, "if x:\n\tif a: b\n"),
        (f"if a: {long_call}\n", 1, 5, f"if a: {long_call}\n"),
        ("class A:\n    def f(self): return 1\n    def g(self): return 2\n", 2, 16, "class A:\n    def f(self): return 1\n    def g(self): return 2\n"),
        ("if a: x\n", 1, 3, "if a: x\n"),
    ))
    Assertion.eq(_apply(SplitCompound(), "if a: x\n", 1, 5, {"indent_size": 2}), "if a:\n  x\n", "indent_size")
    for path, check in (("pep8/statements/colon_compound.ini", "colon"), ("pep8/statements/multi_clause_one_line.ini", "clause"),
                        ("google/layout/one_statement_per_line.ini", "compound"), ("google/layout/one_line_clauses.ini", "clause")):
        _declares(path, check, "python:split_compound")


def JT_fixers_split_statements() -> None:
    """
        split_statements writes simple statements each on its own line and refuses a statement over several lines.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "a = 1; b = [2,\n 3]\n"
    layout: Any = file_layout(_context(text, 1, 1))
    body: list[ast.stmt] = parse(text).body
    Assertion.eq(split_statements(layout, body[:1], "  "), "\n  a = 1", "one statement")
    Assertion(split_statements(layout, body, "  ") is None, "continued statement refused")


def JT_fixers_remove_redundant_parens() -> None:
    """
        remove_redundant_parens removes the reported pair around a condition, a return value, a loop target or
        iterable, or the operand of not, with a space where a keyword touches it; it refuses an assignment expression
        outside a condition, a yield expression, a looser operand of not, a pair that is not the whole target, and a
        pair that spans lines.

        Returns
        ----------
        None
            Nothing.
    """
    _safe_cases(RemoveRedundantParens(), (
        ("if (x):\n    bar()\n", 1, 4, "if x:\n    bar()\n"),
        ("if not(x):\n    bar()\n", 1, 7, "if not x:\n    bar()\n"),
        ("while ( x ):\n    x = bar()\n", 1, 7, "while x:\n    x = bar()\n"),
        ("for (x, y) in d.items():\n    pass\n", 1, 5, "for x, y in d.items():\n    pass\n"),
        ("for x in (y):\n    pass\n", 1, 10, "for x in y:\n    pass\n"),
        ("def f():\n    return(foo)\n", 2, 11, "def f():\n    return foo\n"),
        ("if (x := 1):\n    pass\n", 1, 4, "if x := 1:\n    pass\n"),
        ("if ((x)):\n    pass\n", 1, 5, "if (x):\n    pass\n"),
        ("def f():\n    return (x := 1)\n", 2, 12, "def f():\n    return (x := 1)\n"),
        ("def f():\n    return (yield)\n", 2, 12, "def f():\n    return (yield)\n"),
        ("if not (a or b):\n    pass\n", 1, 8, "if not (a or b):\n    pass\n"),
        ("for (x, y), z in d:\n    pass\n", 1, 5, "for (x, y), z in d:\n    pass\n"),
        ("if (x <\n        y):\n    pass\n", 1, 4, "if (x <\n        y):\n    pass\n"),
        ("if f(x):\n    pass\n", 1, 5, "if f(x):\n    pass\n"),
    ))
    _declares("google/layout/parentheses.ini", "redundant", "python:remove_redundant_parens")


def JT_fixers_add_trailing_comma() -> None:
    """
        add_trailing_comma adds a comma after the last item before a closing bracket on its own line, before a trailing
        comment, and proposes nothing where the detection skips (comprehension, no comma in parentheses).

        Returns
        ----------
        None
            Nothing.
    """
    _safe_cases(AddTrailingComma(), (
        ("FILES = [\n    'setup.cfg',\n    'tox.ini'\n    ]\n", 4, 5, "FILES = [\n    'setup.cfg',\n    'tox.ini',\n    ]\n"),
        ("f(\n    a,\n    b  # c\n)\n", 4, 1, "f(\n    a,\n    b,  # c\n)\n"),
        ("f(\n    **kw\n)\n", 3, 1, "f(\n    **kw,\n)\n"),
        ("x = [\n    i for i in y\n]\n", 3, 1, "x = [\n    i for i in y\n]\n"),
        ("x = (\n    a + b\n)\n", 3, 1, "x = (\n    a + b\n)\n"),
        ("x = [1,\n     2,\n]\n", 3, 1, "x = [1,\n     2,\n]\n"),
    ), {"aspect": "multiline_missing"})
    _declares("pep8/trailing_commas/one_item_per_line.ini", "missing", "python:add_trailing_comma")
    _declares("google/layout/trailing_comma.ini", "missing", "python:add_trailing_comma")


def JT_fixers_fix_quotes() -> None:
    """
        fix_quotes writes a string with the quote of the file (consistent) or with the other quote and its escapes
        removed (avoid_escape); it skips a string inside an f-string field delimited by the new quote, a commented
        implicit concatenation, and an f-string whose fields hold a string when removing escapes.

        Returns
        ----------
        None
            Nothing.
    """
    _safe_cases(FixQuotes(), (
        ("name = 'circle'\nkind = 'shape'\ncolor = \"red\"\n", 3, 9, "name = 'circle'\nkind = 'shape'\ncolor = 'red'\n"),
        ("a = 'x'\nb = 'y'\nc = f\"{a}z\"\n", 3, 5, "a = 'x'\nb = 'y'\nc = f'{a}z'\n"),
        ("a = 'x'\nb = 'y'\nc = rb\"z\"\n", 3, 5, "a = 'x'\nb = 'y'\nc = rb'z'\n"),
        ("a = \"x\"\nb = \"y\"\nc = f\"{d['k']}\"\n", 3, 10, "a = \"x\"\nb = \"y\"\nc = f\"{d['k']}\"\n"),
        ("a = \"x\"\nb = \"y\"\nc = ('a'  # c\n     'b')\n", 3, 6, "a = \"x\"\nb = \"y\"\nc = ('a'  # c\n     'b')\n"),
    ), {"aspect": "consistent"})
    _safe_cases(FixQuotes(), (
        ("message = 'it\\'s done'\n", 1, 11, "message = \"it's done\"\n"),
        ("message = b'it\\'s'\n", 1, 11, "message = b\"it's\"\n"),
        ("message = 'a\\\\\\'s'\n", 1, 11, "message = \"a\\\\'s\"\n"),
        ("message = f'{x}\\'s'\n", 1, 11, "message = f\"{x}'s\"\n"),
        ("message = f'{g('a')}\\'s'\n", 1, 11, "message = f'{g('a')}\\'s'\n"),
        ("message = r'it\\'s'\n", 1, 11, "message = r'it\\'s'\n"),
    ), {"aspect": "avoid_escape"})
    Assertion.eq(unescape_quote("a\\'b\\\\'c", "'"), "a'b\\\\'c", "even backslash run kept")
    for path, check in (("pep8/strings/consistent_quotes.ini", "quotes"), ("pep8/strings/avoid_backslash_quotes.ini", "escape"),
                        ("google/strings/consistent_quotes.ini", "quotes")):
        _declares(path, check, "python:fix_quotes")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.fixers: each fixer edits, idempotence, verifier acceptance, refusals.
JTT_PYTHON_UNITS_Fixers: JarTest = JarTest()
JTT_PYTHON_UNITS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Fixers))
