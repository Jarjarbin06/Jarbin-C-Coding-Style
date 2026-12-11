from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON
from jccs_python.primitives.docstrings import (MOOD_DESCRIPTIVE, MOOD_IMPERATIVE, PRIMITIVES, Docstrings, definitions, docstring_body,
                                               is_test_file, mood_of, parse_sections)

from ..helpers import analyse, suite_exit_code


def _codes(files: dict[str, str], ruleset: str, *only: str) -> list[str]:
    """
        `path:line:column:code` of the findings of some rules on an in-memory project.

        Parameters
        ----------
        files : dict[str, str]
            Content by path.
        ruleset : str
            Python ruleset of the project.
        *only : str
            Rule selectors.

        Returns
        ----------
        list[str]
            The keys, in report order.
    """
    result: CheckResult = run_check(files, f"[rulesets]\npython = {ruleset}\n", addons=(ADDON,), only=only)
    return [f"{item.location.path}:{item.location.line}:{item.location.column}:{item.code}" for item in result.diagnostics]


def _categories(text: str, path: str = "a.py") -> list[tuple[str, str, bool]]:
    """
        Category, name and publicity of every documentable item of a text.

        Parameters
        ----------
        text : str
            Python source.
        path : str
            Relative path.

        Returns
        ----------
        list[tuple[str, str, bool]]
            The items, module first.
    """
    return [(item.category, item.name, item.public) for item in definitions(analyse(text, path))]


def JT_docstrings_primitive_declaration() -> None:
    """
        The family registers one primitive, `docstrings`, at the SYNTAX layer, for Python only, with its parameters.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([type(item) for item in PRIMITIVES], [Docstrings], "primitives")
    primitive: Docstrings = PRIMITIVES[0]
    Assertion.eq((primitive.kind, primitive.languages), ("docstrings", ("python",)), "kind and languages")
    names: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    Assertion.eq(sorted(names), sorted(["aspect", "style", "scope", "public_only", "min_lines", "skip_overrides", "skip_test_files", "max_summary",
                                        "section_indent", "direction"]), "parameters")
    Assertion.eq((names["style"], names["public_only"], names["min_lines"], names["section_indent"]), ("pep257", True, 0, (2, 4)), "defaults")


def JT_docstrings_definitions_categories() -> None:
    """
        Items get the categories of the `scope` parameter: module or package, class or nested class, function,
        nested function, method, `__init__` and magic methods (`__call__` stays a method, as for pydocstyle).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("class C:\n    class D:\n        pass\n    def __init__(self):\n        pass\n    def __eq__(self, o):\n        pass\n"
                 "    def __call__(self):\n        pass\n    def m(self):\n        def inner():\n            pass\n\ndef f():\n    pass\n")
    Assertion.eq([item[0] for item in _categories(text)], ["module", "class", "nested_class", "init", "magic", "method", "method", "nested_function", "function"],
                 "categories")
    Assertion.eq(_categories("", "pkg/__init__.py")[0][0], "package", "package")


def JT_docstrings_definitions_publicity() -> None:
    """
        Publicity follows pydocstyle: `__all__` decides for module-level items, private modules and folders, methods of
        private classes, property setters, `__call__`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("__all__ = ['f']\ndef f():\n    pass\ndef g():\n    pass\nclass _P:\n    def m(self):\n        pass\n"
                 "class Q:\n    @property\n    def x(self):\n        pass\n    @x.setter\n    def x(self, v):\n        pass\n    def __call__(self):\n        pass\n")
    Assertion.eq([(name, public) for _, name, public in _categories(text)[1:]],
                 [("f", True), ("g", False), ("_P", False), ("m", False), ("Q", False), ("x", False), ("x", False), ("__call__", False)],
                 "__all__ lists f only")
    plain: list[tuple[str, str, bool]] = _categories("class Q:\n    def x(self):\n        pass\n    def _y(self):\n        pass\n")
    Assertion.eq([public for _, _, public in plain], [True, True, True, False], "without __all__")
    Assertion.eq([_categories("", path)[0][2] for path in ("a.py", "_a.py", "_pkg/a.py", "pkg/__init__.py", "__main__.py")],
                 [True, False, False, True, True], "modules")


def JT_docstrings_definitions_text() -> None:
    """
        A definition holds the source text of its docstring and its value; `docstring_body` strips prefix and quotes.

        Returns
        ----------
        None
            Nothing.
    """
    items: list[Any] = list(definitions(analyse('r"""Doc \\d."""\ndef f():\n    \'\'\'One.\'\'\'\n')))
    Assertion.eq([(item.raw, item.value) for item in items], [('r"""Doc \\d."""', "Doc \\d."), ("'''One.'''", "One.")], "raw and value")
    Assertion.eq((docstring_body('r"""Doc."""'), docstring_body("'x'"), docstring_body('"""a\n  b\n"""')), ("Doc.", "x", "a\n  b\n"), "body")


def JT_docstrings_test_files() -> None:
    """
        `test_files` globs match the path or any of its suffixes.

        Returns
        ----------
        None
            Nothing.
    """
    patterns: tuple[str, ...] = ("test_*.py", "*_test.py", "tests/**")
    Assertion.eq([is_test_file(path, patterns) for path in ("test_a.py", "pkg/a_test.py", "tests/x/a.py", "pkg/tests/a.py", "pkg/a.py", "testing.py")],
                 [True, True, True, True, False, False], "matches")
    Assertion(not is_test_file("test_a.py", ()), "no pattern")


def JT_docstrings_mood() -> None:
    """
        The mood of a summary comes from its first word: a known verb, or the third person of one; other words give
        no mood.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([mood_of(text) for text in ("Return the path.", "Returns the path.", "Applies it.", "Fixes it.", "Process it.", "This is it.", "")],
                 [(MOOD_IMPERATIVE, "return"), (MOOD_DESCRIPTIVE, "return"), (MOOD_DESCRIPTIVE, "apply"), (MOOD_DESCRIPTIVE, "fix"),
                  (MOOD_IMPERATIVE, "process"), (None, ""), (None, "")], "moods")


def JT_docstrings_parse_sections() -> None:
    """
        Google sections: headers with a colon, items and their names, continuation lines, and the format problems
        (missing colon, wrong indent, malformed items, empty section, items on the header line).

        Returns
        ----------
        None
            Nothing.
    """
    value: str = ("Fetch.\n\n    Args:\n        table: An open table.\n        keys (list): Keys,\n            continued.\n        *args: More.\n\n"
                  "    Returns: The rows.\n\n    Raises:\n        IOError: Cannot read.\n    ")
    sections = parse_sections(value)
    Assertion.eq([(section.name, section.line, section.items, section.problems) for section in sections],
                 [("Args", 2, ("table", "keys", "*args"), ()), ("Returns", 8, (), ()), ("Raises", 10, ("IOError",), ())], "well formed")
    broken = parse_sections("Fetch.\n\n    Args\n         table: x.\n    Raises:\n    Attributes: a, b\n        a: x.\n    Raises:\n        not an item\n")
    problems: list[str] = [detail for section in broken for _, detail in section.problems]
    Assertion.eq(len(problems), 5, f"problems: {problems}")
    Assertion("must end with a colon" in problems[0] and "indented 5 spaces" in problems[1], "header and indent")
    Assertion(any("has no content" in item for item in problems) and any("alone on its line" in item for item in problems), "empty and inline")
    Assertion(problems[-1].startswith("'Raises:' item 'not an item'"), "malformed raises item")
    Assertion.eq(parse_sections("Args.\n\nArgs to pass.\n"), [], "the word Args in a sentence is not a header")


def JT_docstrings_presence_pep257() -> None:
    """
        `present` (pep257): a blank docstring counts as missing, `@overload` signatures need none, an `async def` is
        reported on its `def`, a module whose first chunk does not parse gets its syntax error only.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "a.py": '"""  """\nfrom typing import overload\n\n\n@overload\ndef f(x: int) -> int: ...\n\n\nasync def g():\n    pass\n',
        "broken.py": "def (:\n",
    }
    Assertion.eq(_codes(files, "pep257", "PYPEP257-D100", "PYPEP257-D103"), ["a.py:1:1:PYPEP257-D100", "a.py:9:7:PYPEP257-D103", "broken.py:1:1:jccs/syntax-error"],
                 "findings; the broken module gets only its syntax error")


def JT_docstrings_blank_lines() -> None:
    """
        `blank_after`: one blank line before an inner function is allowed after a function docstring; nothing after
        the docstring is not reported; a class docstring needs exactly one blank line, two are reported.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.py": ('def f():\n    """Doc."""\n\n    @dec\n    def g():\n        pass\n    return g\n\n\n'
                                      'def h():\n    """Doc."""\n\n\nclass C:\n    """Doc."""\n\n\n    x = 1\n\n\nclass D:\n    """Doc."""\n')}
    Assertion.eq(_codes(files, "pep257", "PYPEP257-D202", "PYPEP257-D204"), ["a.py:15:5:PYPEP257-D204"], "findings")


def JT_docstrings_quotes_and_indent() -> None:
    """
        `triple_double` (pep257) accepts `'''` around a docstring holding `\"\"\"`, google does not; `indentation`
        reports over-indentation only when every line is over-indented or the closing quotes are.

        Returns
        ----------
        None
            Nothing.
    """
    quotes: dict[str, str] = {"a.py": "'''Show \"\"\" quotes.'''\n"}
    Assertion.eq((_codes(quotes, "pep257", "PYPEP257-D300"), _codes(quotes, "google", "PYGOOGLE-D1")), ([], ["a.py:1:1:PYGOOGLE-D1"]), "quotes")
    indent: dict[str, str] = {"a.py": 'def f():\n    """Doc.\n\n        One line deeper.\n    Back.\n    """\n\n\ndef g():\n    """Doc.\n\n    Text.\n      """\n'}
    Assertion.eq(_codes(indent, "pep257", "PYPEP257-D207", "PYPEP257-D208"), ["a.py:10:5:PYPEP257-D208"], "indentation")


def JT_docstrings_google_sections() -> None:
    """
        Google sections: `self` is not a parameter to document, a static method documents all its parameters, a
        one-line docstring needs no section, and section items follow the indent of the file.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.py": ('class C:\n    """C."""\n\n    def m(self, a):\n        """Do.\n\n        Args:\n          a: A.\n        """\n\n'
                                      '    @staticmethod\n    def s(a):\n        """Do.\n\n        Args:\n            a: A.\n        """\n\n'
                                      '    def one(self, a):\n        """Do."""\n')}
    Assertion.eq(_codes(files, "google", "PYGOOGLE-D7", "PYGOOGLE-D11"), ["a.py:16:13:PYGOOGLE-D11"], "findings")


def JT_docstrings_google_returns_yields_raises() -> None:
    """
        Returns, Yields and Raises look at the function's own body only: a nested function's return or raise does not
        count, a property needs no Returns, NotImplementedError needs no Raises.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.py": ('def f():\n    """Do.\n\n    More.\n    """\n    def g():\n        raise ValueError\n        return 1\n    return None\n\n\n'
                                      'class C:\n    """C."""\n\n    @property\n    def p(self):\n        """The p.\n\n        More.\n        """\n        return 1\n\n'
                                      '    def q(self):\n        """Do.\n\n        More.\n        """\n        raise NotImplementedError()\n\n'
                                      '    def r(self):\n        """Do.\n\n        More.\n        """\n        raise KeyError("r")\n')}
    Assertion.eq(_codes(files, "google", "PYGOOGLE-D8", "PYGOOGLE-D9", "PYGOOGLE-D10"), ["a.py:31:9:PYGOOGLE-D10"], "findings")


def JT_docstrings_google_scope_options() -> None:
    """
        `skip_test_files` exempts the `[addon:python] test_files` of the project; `min_lines` makes a long private
        function need a docstring.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"checks/case_a.py": "X = 1\n", "b.py": '"""B."""\n'}
    Assertion.eq(_codes(files, "google", "PYGOOGLE-D4"), ["checks/case_a.py:1:1:PYGOOGLE-D4"], "default test files")
    configured: CheckResult = run_check(files, "[rulesets]\npython = google\n\n[addon:python]\ntest_files = checks/**\n", addons=(ADDON,), only=("PYGOOGLE-D4",))
    Assertion.eq(configured.diagnostics, (), "configured test files")
    long_private: dict[str, str] = {"a.py": '"""A."""\n\n\ndef _f():\n' + "    x = 1\n" * 4 + "    return x\n"}
    Assertion.eq(_codes(long_private, "google", "PYGOOGLE-D6"), ["a.py:4:1:PYGOOGLE-D6"], "min_lines")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.primitives.docstrings: items, publicity, sections, mood, and the aspects through jccs check.
JTT_PYTHON_UNITS_Docstrings: JarTest = JarTest()
JTT_PYTHON_UNITS_Docstrings.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Docstrings.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Docstrings))
