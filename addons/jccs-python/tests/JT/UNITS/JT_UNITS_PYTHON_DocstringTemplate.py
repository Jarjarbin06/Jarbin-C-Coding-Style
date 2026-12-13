from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_python.fixers import FIXERS
from jccs_python.fixers.docstrings import DocstringTemplate
from jccs_python.fixers.proofs import code_dump
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.docstrings import Docstrings, definitions
from jccs_python.primitives.layout import with_defaults

from ..helpers import source, suite_exit_code


# Most fix rounds a test runs on one text (each round applies one edit, as a fix pass of JCCS does).
MAX_ROUNDS: int = 30

# Check parameters of the `present` rules of each ruleset (as their rule files set them, every item checked).
PRESENT: dict[str, dict[str, Any]] = {
    "pep257": {"aspect": "present", "style": "pep257", "public_only": False},
    "pep8": {"aspect": "present", "style": "pep8", "public_only": False},
    "google": {"aspect": "present", "style": "google", "public_only": False},
}

# Google section aspects, in the order a test applies them.
GOOGLE_SECTIONS: tuple[str, ...] = ("args_section", "returns_section", "yields_section", "raises_section", "attributes_section")


def _findings(text: str, parameters: Mapping[str, Any], path: str) -> list[Any]:
    """
        Findings of one `python:docstrings` check on a text.

        Parameters
        ----------
        text : str
            Python text.
        parameters : Mapping[str, Any]
            Check parameters, defaults included.
        path : str
            Relative path.

        Returns
        ----------
        list[Any]
            The findings.
    """
    unit: Any = PythonFrontend().analyse(source(text, path), {})
    if parameters["aspect"] == "mood_consistency":
        return list(Docstrings()._mood_consistency(unit, parameters))
    return [finding for definition in definitions(unit) if definition.category in parameters["scope"]
            for finding in Docstrings()._check(unit, definition, str(parameters["aspect"]), parameters, ())]


def _propose(text: str, parameters: Mapping[str, Any], finding: Any, path: str = "a.py") -> tuple[Edit, ...]:
    """
        Edits the fixer proposes for a finding.

        Parameters
        ----------
        text : str
            Python text.
        parameters : Mapping[str, Any]
            Check parameters.
        finding : Any
            The finding (its place and data make the diagnostic).
        path : str
            Relative path.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=finding.line, column=finding.column), data=finding.data)
    return DocstringTemplate().propose(FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters))))


def _fix(text: str, parameters: Mapping[str, Any], path: str = "a.py") -> tuple[str, int]:
    """
        Text after fixing every finding of one check, one edit per round, until no edit is proposed.

        Parameters
        ----------
        text : str
            Python text.
        parameters : Mapping[str, Any]
            Check parameters.
        path : str
            Relative path.

        Returns
        ----------
        tuple[str, int]
            The text, and the findings left.
    """
    complete: dict[str, Any] = with_defaults(parameters, Docstrings.parameters)
    for _ in range(MAX_ROUNDS):
        findings: list[Any] = _findings(text, complete, path)
        applied: bool = False
        for finding in findings:
            edits: tuple[Edit, ...] = _propose(text, complete, finding, path)
            if edits:
                for edit in sorted(edits, key=lambda item: -item.start):
                    text = text[:edit.start] + edit.replacement + text[edit.end:]
                applied = True
                break
        if not applied:
            return text, len(findings)
    return text, -1


def _google(text: str) -> str:
    """
        Text after the Google presence rules and every Google section rule.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        str
            The text.
    """
    text, _ = _fix(text, PRESENT["google"])
    for aspect in GOOGLE_SECTIONS:
        text, _ = _fix(text, {"aspect": aspect, "style": "google"})
    return text


def JT_docstring_template_declared() -> None:
    """
        The docstring template fixer is registered once, for the `python` language.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    Assertion.eq(kinds.count("docstring_template"), 1, "registered once")
    Assertion.eq(DocstringTemplate().languages, ("python",), "language")


def JT_docstring_template_pep257() -> None:
    """
        PEP 257 inserts a one-line imperative summary ending with a period under every header, after the leading
        comments of a module, with a blank line after a class docstring and none before or after a function one.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("#!/usr/bin/env python3\n# License.\n\nimport os\n\n\nclass Circle:\n    radius = 1\n\n    def area(self):\n\n        return 3\n\n"
                 "    @property\n    def diameter(self):\n        return 2\n\n\nasync def fetch(session):  # Fetch.\n    return await session.get()\n")
    fixed, left = _fix(text, PRESENT["pep257"], "shapes.py")
    Assertion.eq(fixed, ('#!/usr/bin/env python3\n# License.\n\n"""Describe the shapes module."""\nimport os\n\n\nclass Circle:\n'
                         '    """Describe Circle."""\n\n    radius = 1\n\n    def area(self):\n        """Describe area."""\n        return 3\n\n'
                         '    @property\n    def diameter(self):\n        """The diameter."""\n        return 2\n\n\n'
                         'async def fetch(session):  # Fetch.\n    """Describe fetch."""\n    return await session.get()\n'), "templates")
    Assertion.eq(left, 0, "no finding left")
    Assertion.eq(code_dump(fixed), code_dump(text), "same code")
    for aspect in ("blank_before", "blank_after", "summary_period", "summary_mood", "not_signature", "one_line", "triple_double", "closing_quotes"):
        Assertion.eq(_findings(fixed, with_defaults({"aspect": aspect, "style": "pep257"}, Docstrings.parameters), "shapes.py"), [], f"no {aspect} finding")
    Assertion.eq(_fix(fixed, PRESENT["pep257"], "shapes.py")[0], fixed, "idempotent")


def JT_docstring_template_files() -> None:
    """
        A package gets the name of its folder, an empty module and a module of comments get the docstring at the end,
        two blank lines separate a module docstring from the definition after it,
        a decorated first definition gets it above its decorators, and a blank docstring is replaced in place.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("from .circle import Circle\n", PRESENT["pep257"], "shapes/__init__.py")[0],
                 '"""Describe the shapes package."""\nfrom .circle import Circle\n', "package")
    Assertion.eq(_fix("", PRESENT["pep257"], "tools.py")[0], '"""Describe the tools module."""\n', "empty module")
    Assertion.eq(_fix("# Only a comment.", PRESENT["pep257"], "tools.py")[0], '# Only a comment.\n"""Describe the tools module."""\n', "comment only")
    Assertion.eq(_fix("@cache\ndef f():\n    pass\n", PRESENT["pep257"], "tools.py")[0],
                 '"""Describe the tools module."""\n\n\n@cache\ndef f():\n    """Describe f."""\n    pass\n', "blank lines before a definition")
    Assertion.eq(_fix('"""Tools."""\n@cache\ndef f():\n    pass\n', PRESENT["pep257"])[0], '"""Tools."""\n@cache\ndef f():\n    """Describe f."""\n    pass\n',
                 "decorated")
    Assertion.eq(_fix('"""Tools."""\n\n\ndef f():\n    """   """\n    return 1\n', PRESENT["pep257"])[0],
                 '"""Tools."""\n\n\ndef f():\n    """Describe f."""\n    return 1\n', "blank docstring replaced")
    Assertion.eq(_fix('"""Tools."""\r\ndef f():\r\n    pass\r\n', PRESENT["pep257"])[0], '"""Tools."""\r\ndef f():\r\n    """Describe f."""\r\n    pass\r\n',
                 "line breaks of the file")


def JT_docstring_template_refusals() -> None:
    """
        A body on the header line moves under the template (plan 28, P-51); no template for an overload, a file with
        a syntax error, another aspect, or a
        template that cannot fit the 80 columns of `google`; shorter wording within the 72 columns of `pep8`; no edit
        when a docstring is already there.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix('"""M."""\ndef f(): pass\n', PRESENT["pep257"]), ('"""M."""\ndef f():\n    """Describe f."""\n    pass\n', 0),
                 "body on the header line")
    overloads: str = '"""M."""\nfrom typing import overload\n\n\n@overload\ndef f(x: int) -> int: ...\n'
    Assertion.eq(_fix(overloads, PRESENT["pep257"]), (overloads, 0), "overload")
    finding: Any = SimpleNamespace(line=1, column=1, data={"category": "module"})
    Assertion.eq(_propose("def f(:\n", with_defaults(PRESENT["pep257"], Docstrings.parameters), finding), (), "syntax error")
    Assertion.eq(_propose("x = 1\n", with_defaults({"aspect": "summary_period"}, Docstrings.parameters), finding), (), "other aspect")
    deep: str = ('"""M."""\n\n\nclass A:\n    """A."""\n\n    class B:\n        """B."""\n\n        class C:\n            """C."""\n\n'
                 "            def method_with_a_name_that_is_far_too_long_to_fit_here(self):\n                return 1\n")
    Assertion('"""Describe the method."""' in _fix(deep, PRESENT["pep8"])[0], "shorter summary within 72 columns")
    wide: str = '"""M."""\n\n\ndef f(%s):\n    return 1\n' % ("a_parameter_" * 7)
    Assertion.eq(_fix(wide, PRESENT["google"]), (wide, 1), "an Args entry too long for 80 columns")
    Assertion('"""Describe f."""' in _fix(wide, PRESENT["pep257"])[0], "pep257 has no line limit")
    documented: str = '"""M."""\n\n\ndef f():\n    """Do it."""\n    return 1\n'
    Assertion.eq(_fix(documented, PRESENT["google"]), (documented, 0), "already documented")


def JT_docstring_template_google_function() -> None:
    """
        Google fills Args (no type for an annotated parameter, stars kept, no self), Returns, Raises and Yields from
        the code, in the guide's order, within 80 columns; a property is documented like an attribute.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ('"""Shapes."""\n\n\ndef area(radius: float, scale=1, *factors, **options) -> float:\n    if radius < 0:\n'
                 '        raise ValueError("negative")\n    return radius\n\n\nclass Walker:\n    """Walks."""\n\n    def walk(self, tree):\n'
                 "        yield from tree\n\n    @property\n    def size(self):\n        return 1\n\n    @staticmethod\n    def log(message):\n"
                 "        print(message)\n")
    fixed: str = _google(text)
    Assertion('    """Describe area.\n\n    Args:\n        radius: Describe radius.\n        scale: Describe scale and its type.\n'
              '        *factors: Describe factors and its type.\n        **options: Describe options and its type.\n\n    Returns:\n'
              '        Describe the return value.\n\n    Raises:\n        ValueError: Describe when it is raised.\n    """\n' in fixed, "function")
    Assertion('        """Describe walk.\n\n        Args:\n            tree: Describe tree and its type.\n\n        Yields:\n'
              '            Describe the yielded values.\n        """\n' in fixed, "generator method, no self")
    Assertion('        """The size."""\n' in fixed, "property")
    Assertion('        """Describe log.\n\n        Args:\n            message: Describe message and its type.\n        """\n' in fixed, "static method")
    Assertion.eq(code_dump(fixed), code_dump(text), "same code")
    Assertion(all(len(line) <= 80 for line in fixed.splitlines()), "80 columns")
    for aspect in ("summary_line", "summary_blank", "section_format", "mood_consistency", *GOOGLE_SECTIONS):
        Assertion.eq(_findings(fixed, with_defaults({"aspect": aspect, "style": "google", "max_summary": 80}, Docstrings.parameters), "a.py"), [],
                     f"no {aspect} finding")
    Assertion.eq(_google(fixed), fixed, "idempotent")


def JT_docstring_template_google_class_and_mood() -> None:
    """
        Google lists the public attributes of a class, and writes the summary in the mood of the file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ('"""Rows."""\n\n\nclass Table:\n    name = "t"\n\n    def __init__(self, size):\n        self.size = size\n        self._cache = {}\n\n'
                 '    def rows(self):\n        """Returns the rows."""\n        return []\n\n\ndef count(rows):\n    print(rows)\n')
    fixed: str = _google(text)
    Assertion('class Table:\n    """Describe Table.\n\n    Attributes:\n        name: Describe name.\n        size: Describe size.\n    """\n\n'
              '    name = "t"' in fixed, "attributes")
    Assertion('    """Describes count.\n' in fixed, "descriptive mood of the file")
    Assertion('        """Describes __init__.\n' in fixed, "descriptive __init__")
    Assertion.eq(_findings(fixed, with_defaults({"aspect": "mood_consistency", "style": "google"}, Docstrings.parameters), "a.py"), [], "mood kept")


def JT_docstring_template_google_sections() -> None:
    """
        Missing sections and Args entries are inserted into an existing docstring, the rest kept byte for byte: Args
        before Returns, Raises after Returns, entries in the order of the signature, the section indent of the file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ('"""Rows."""\n\n\ndef fetch(table, keys, limit):\n    """Fetch rows.\n\n    Read in one request.\n\n    Returns:\n      The rows.\n    """\n'
                 '    if not keys:\n        raise KeyError(keys)\n    return table\n\n\ndef cols(table, keys, limit):\n    """Fetch columns.\n\n    Args:\n'
                 '      keys: The keys,\n        on two lines.\n    """\n    return table\n')
    fixed: str = text
    for aspect in GOOGLE_SECTIONS:
        fixed, left = _fix(fixed, {"aspect": aspect, "style": "google"})
        Assertion.eq(left, 0, f"{aspect} fixed")
    Assertion('    """Fetch rows.\n\n    Read in one request.\n\n    Args:\n      table: Describe table and its type.\n'
              '      keys: Describe keys and its type.\n      limit: Describe limit and its type.\n\n    Returns:\n      The rows.\n\n'
              '    Raises:\n      KeyError: Describe when it is raised.\n    """\n' in fixed, "sections in order")
    Assertion('    Args:\n      table: Describe table and its type.\n      keys: The keys,\n        on two lines.\n'
              '      limit: Describe limit and its type.\n\n    Returns:\n      Describe the return value.\n    """\n' in fixed,
              "entries in signature order")
    Assertion.eq(_findings(fixed, with_defaults({"aspect": "section_format", "style": "google"}, Docstrings.parameters), "a.py"), [], "format kept")
    unknown: str = '"""M."""\n\n\ndef f(a):\n    """Do it.\n\n    Args:\n        z: Z.\n    """\n'
    complete: dict[str, Any] = with_defaults({"aspect": "args_section", "style": "google"}, Docstrings.parameters)
    wrong: list[Any] = [finding for finding in _findings(unknown, complete, "a.py") if "not a parameter" in finding.data["detail"]]
    Assertion.eq(_propose(unknown, complete, wrong[0]), (), "no fix for a name that is not a parameter")
    closing: str = '"""M."""\n\n\ndef f(a):\n    """Do it.\n\n    More."""\n    return a\n'
    Assertion.eq(_fix(closing, {"aspect": "returns_section", "style": "google"})[0],
                 '"""M."""\n\n\ndef f(a):\n    """Do it.\n\n    More.\n\n    Returns:\n        Describe the return value."""\n    return a\n',
                 "closing quotes on the text line")
    renamed: str = '"""M."""\n\n\ndef f(a):\n    """Do it.\n\n    Returns:\n        Rows.\n    """\n    yield a\n'
    Assertion.eq(_fix(renamed, {"aspect": "yields_section", "style": "google"}), (renamed.replace("Returns:", "Yields:"), 0),
                 "Returns: of a generator renamed (plan 28, P-50)")


def JT_docstring_template_unknown_entry() -> None:
    """
        No `Args:` entry is added to a section that documents a name the function does not take (a misspelt entry):
        the finding of the missing parameter is refused, the finding of the unknown name renames the entry when it is
        a misspelling of the one missing parameter (plan 28, P-49), and both are refused otherwise; a correct section
        still gets its entries.

        Returns
        ----------
        None
            Nothing.
    """
    misspelt: str = ('"""M."""\n\n\ndef join(first, second):\n    """Join two values.\n\n    Args:\n        frist: The first value.\n'
                     '        second: The second value.\n    """\n    return first + second\n')
    complete: dict[str, Any] = with_defaults({"aspect": "args_section", "style": "google"}, Docstrings.parameters)
    findings: list[Any] = _findings(misspelt, complete, "a.py")
    Assertion.eq(len(findings), 2, "unknown name and missing parameter reported")
    proposed: list[tuple[Edit, ...]] = [_propose(misspelt, complete, finding) for finding in findings]
    Assertion.eq([len(edits) for edits in proposed], [0, 1], "missing parameter refused, unknown name renamed")
    renamed: str = misspelt.replace("frist:", "first:")
    Assertion.eq(_fix(misspelt, complete), (renamed, 0), "entry renamed")
    Assertion.eq(_fix(renamed, complete), (renamed, 0), "idempotent")
    for label, text in (("far name", misspelt.replace("frist:", "value:")),
                        ("two unknown names", misspelt.replace("second: The second", "secnd: The second").replace("(first, second)", "(first, second, third)")),
                        ("two missing parameters", misspelt.replace("(first, second)", "(first, second, third)"))):
        Assertion.eq(_fix(text, complete)[0], text, f"{label}: refused")
    starred: str = ('"""M."""\n\n\ndef join(first, *rest):\n    """Join values.\n\n    Args:\n        *rest: The other values.\n    """\n'
                    '    return first\n')
    Assertion.eq(_fix(starred, complete)[0], starred.replace("    Args:\n", "    Args:\n        first: Describe first and its type.\n"),
                 "a starred entry is a known name")


def JT_docstring_template_code_dump() -> None:
    """
        code_dump ignores docstrings only: a changed statement, or a string that is not the first statement, is seen.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(code_dump('def f():\n    """Doc."""\n    return 1\n'), code_dump("def f():\n    return 1\n"), "docstring ignored")
    Assertion(code_dump("def f():\n    return 1\n") != code_dump("def f():\n    return 2\n"), "code seen")
    Assertion(code_dump('x = 1\n"""Not a docstring."""\n') != code_dump("x = 1\n"), "a string after code is code")
    Assertion.eq(code_dump("def f(:\n"), None, "syntax error")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.fixers.docstrings: templates of each guide, placement, sections, refusals, idempotence.
JTT_PYTHON_UNITS_DocstringTemplate: JarTest = JarTest()
JTT_PYTHON_UNITS_DocstringTemplate.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_DocstringTemplate.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_DocstringTemplate))
