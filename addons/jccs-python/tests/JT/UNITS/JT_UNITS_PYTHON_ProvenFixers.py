import configparser
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.fixers import FIXERS
from jccs_python.fixers.code import DropIterationCall, ExplicitExcept
from jccs_python.fixers.docstrings import (DocstringClosingQuotes, DocstringOneLine, DocstringSummaryBlank, DocstringSummaryMood, DocstringSummaryPeriod,
                                           docstring_literal, rewrite_docstring)
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.proofs import code_dump, same_code, same_tree, parse
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.docstrings import IMPERATIVE_VERBS, Docstrings, _verb_base, definitions, third_person
from jccs_python.primitives.layout import with_defaults

from ..helpers import source, suite_exit_code
from ..projects import RULESETS_DIRECTORY


# Check parameters of each docstring rule a fixer of this group serves, as its rule file sets them.
PERIOD_PEP257: dict[str, Any] = {"aspect": "summary_period", "style": "pep257"}
PERIOD_GOOGLE: dict[str, Any] = {"aspect": "summary_line", "style": "google", "max_summary": 80}
MOOD_PEP257: dict[str, Any] = {"aspect": "summary_mood", "style": "pep257", "scope": ["function", "nested_function", "method", "init", "magic"]}
MOOD_GOOGLE: dict[str, Any] = {"aspect": "mood_consistency", "style": "google", "scope": ["function", "nested_function", "method", "init", "magic"]}
BLANK_PEP257: dict[str, Any] = {"aspect": "summary_blank", "style": "pep257"}
BLANK_GOOGLE: dict[str, Any] = {"aspect": "summary_blank", "style": "google"}
ONE_LINE_PEP257: dict[str, Any] = {"aspect": "one_line", "style": "pep257"}
ONE_LINE_PEP8: dict[str, Any] = {"aspect": "one_line", "style": "pep8"}
CLOSING_PEP257: dict[str, Any] = {"aspect": "closing_quotes", "style": "pep257"}
CLOSING_PEP8: dict[str, Any] = {"aspect": "closing_quotes", "style": "pep8"}


def _apply(text: str, edits: tuple[Edit, ...]) -> str:
    """
        Text after edits.

        Parameters
        ----------
        text : str
            The text.
        edits : tuple[Edit, ...]
            The edits.

        Returns
        ----------
        str
            The new text.
    """
    for edit in sorted(edits, key=lambda item: -item.start):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _findings(text: str, parameters: Mapping[str, Any]) -> list[Any]:
    """
        Findings of one `python:docstrings` check on a text.

        Parameters
        ----------
        text : str
            Python text.
        parameters : Mapping[str, Any]
            Check parameters, defaults included.

        Returns
        ----------
        list[Any]
            The findings.
    """
    unit: Any = PythonFrontend().analyse(source(text), {})
    if parameters["aspect"] == "mood_consistency":
        return list(Docstrings()._mood_consistency(unit, parameters))
    return [finding for definition in definitions(unit) if definition.category in parameters["scope"]
            for finding in Docstrings()._check(unit, definition, str(parameters["aspect"]), parameters, ())]


def _docstring_fix(fixer: Fixer, text: str, parameters: Mapping[str, Any]) -> str:
    """
        Text after the first fix a docstring fixer proposes for the findings of its check, once its proof holds.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            Python text.
        parameters : Mapping[str, Any]
            Check parameters.

        Returns
        ----------
        str
            The new text (the text itself when no fix is proposed or proven).
    """
    complete: dict[str, Any] = with_defaults(parameters, Docstrings.parameters)
    for finding in _findings(text, complete):
        diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=finding.line, column=finding.column), data=finding.data)
        context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType(complete))
        edits: tuple[Edit, ...] = fixer.propose(context)
        if edits:
            after: str = _apply(text, edits)
            return after if fixer.proof(context, after) else text
    return text


def _docstring_cases(fixer: Fixer, parameters: Mapping[str, Any], cases: tuple[tuple[str, str, str], ...]) -> None:
    """
        Assert the result of a docstring fixer on each case, that the check reports nothing on a fixed text, that the
        code is unchanged, and that a second pass proposes nothing (idempotence).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        parameters : Mapping[str, Any]
            Check parameters.
        cases : tuple[tuple[str, str, str], ...]
            (text, expected text, label); the expected text equals the text for a refused case.

        Returns
        ----------
        None
            Nothing.
    """
    complete: dict[str, Any] = with_defaults(parameters, Docstrings.parameters)
    for text, expected, label in cases:
        fixed: str = _docstring_fix(fixer, text, parameters)
        Assertion.eq(fixed, expected, f"{fixer.kind}: {label}")
        Assertion.eq(code_dump(fixed), code_dump(text), f"{fixer.kind}: {label}: same code")
        if fixed != text:
            Assertion.eq(_findings(fixed, complete), [], f"{fixer.kind}: {label}: no finding left")
        Assertion.eq(_docstring_fix(fixer, fixed, parameters), fixed, f"{fixer.kind}: {label}: idempotent")


def _code_fix(fixer: Fixer, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None) -> str:
    """
        Text after the fix a code fixer proposes for a diagnostic, once its proof holds.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            Python text.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        parameters : Mapping[str, Any] | None
            Check parameters.

        Returns
        ----------
        str
            The new text (the text itself when no fix is proposed or proven).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data={})
    context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType(dict(parameters or {})))
    edits: tuple[Edit, ...] = fixer.propose(context)
    if not edits:
        return text
    after: str = _apply(text, edits)
    return after if fixer.proof(context, after) else text


def _declares(path: str, checks: tuple[str, ...], kind: str) -> None:
    """
        Assert that checks of a rule file declare an unsafe fix of a kind.

        Parameters
        ----------
        path : str
            Rule file, relative to the rulesets directory.
        checks : tuple[str, ...]
            Check identifiers.
        kind : str
            Fix kind, qualified.

        Returns
        ----------
        None
            Nothing.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.read(RULESETS_DIRECTORY / path, encoding="utf-8")
    for check in checks:
        section: Any = parser[f"check:{check}"]
        Assertion.eq((section.get("fix"), section.get("fix.kind")), ("unsafe", kind), f"{path}: {check}: unsafe fix")


def JT_proven_fixers_declared() -> None:
    """
        The fixers of plan 28 M2 are registered once for `python`, name their proof, and are declared unsafe by the
        rules they serve (E722 in pep8 only).

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    expected: dict[str, str] = {
        "docstring_summary_period": "code_dump", "docstring_summary_mood": "code_dump", "docstring_summary_blank": "code_dump",
        "docstring_one_line": "code_dump", "docstring_closing_quotes": "code_dump", "explicit_except": "expected_tree",
        "drop_iteration_call": "expected_tree",
    }
    for fixer in FIXERS:
        if fixer.kind in expected:
            Assertion.eq(kinds.count(fixer.kind), 1, f"{fixer.kind} once")
            Assertion.eq(fixer.declared_proofs(), (expected[fixer.kind],), f"{fixer.kind} proof")
            Assertion.eq(fixer.languages, ("python",), f"{fixer.kind} language")
    _declares("pep257/content/summary_period.ini", ("period",), "python:docstring_summary_period")
    _declares("google/docstrings/summary_line.ini", ("summary",), "python:docstring_summary_period")
    _declares("pep257/content/imperative_mood.ini", ("mood",), "python:docstring_summary_mood")
    _declares("google/docstrings/mood_consistency.ini", ("mood",), "python:docstring_summary_mood")
    _declares("pep257/layout/summary_blank.ini", ("blank",), "python:docstring_summary_blank")
    _declares("google/docstrings/summary_blank.ini", ("blank",), "python:docstring_summary_blank")
    _declares("pep257/layout/one_line_fits.ini", ("one_line",), "python:docstring_one_line")
    _declares("pep8/docstrings/one_line_closing.ini", ("closing",), "python:docstring_one_line")
    _declares("pep257/layout/closing_quotes.ini", ("closing",), "python:docstring_closing_quotes")
    _declares("pep8/docstrings/multiline_closing.ini", ("closing",), "python:docstring_closing_quotes")
    _declares("pep8/programming/bare_except.ini", ("bare",), "python:explicit_except")
    _declares("google/expressions/default_iterators.ini", ("keys", "readlines"), "python:drop_iteration_call")
    google_kinds: list[str] = [line for path in RULESETS_DIRECTORY.joinpath("google").rglob("*.ini")
                               for line in path.read_text(encoding="utf-8").splitlines() if "explicit_except" in line]
    Assertion.eq(google_kinds, [], "explicit_except never wired in google")


def JT_proven_fixers_proofs() -> None:
    """
        The proof helpers: same_code ignores docstrings only, same_tree ignores layout only, and a text that does not
        parse fails both.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(same_code('def f():\n    """Doc"""\n    return 1\n', 'def f():\n    """Doc."""\n    return 1\n'), "docstring change")
    Assertion(not same_code("def f():\n    return 1\n", "def f():\n    return 2\n"), "code change")
    Assertion(not same_code("def f(:\n", "def f(:\n"), "syntax error before")
    Assertion(not same_code("x = 1\n", "x = (\n"), "syntax error after")
    tree: Any = parse("x = (1 +\n     2)\n")
    Assertion(same_tree(tree, "x = 1 + 2\n"), "layout only")
    Assertion(not same_tree(tree, "x = 1 + 3\n"), "value changed")
    Assertion(not same_tree(tree, "x = (\n"), "syntax error")


def JT_proven_fixers_docstring_editor() -> None:
    """
        The docstring editor keeps the prefix, quotes, line breaks and escapes, refuses a docstring whose value lines
        are not its source lines, and refuses a change that would give another value than the transform.

        Returns
        ----------
        None
            Nothing.
    """
    def literal(text: str) -> Any:
        """
            Docstring of the first function of a text, read by the editor.

            Parameters
            ----------
            text : str
                Python text.

            Returns
            ----------
            Any
                The DocstringLiteral, or None.
        """
        context: Any = SimpleNamespace(source=source(text))
        unit: Any = PythonFrontend().analyse(source(text), {})
        return docstring_literal(file_layout(context), definitions(unit)[1])

    found: Any = literal('def f():\r\n    r"""Do \\d.\r\n    Then."""\r\n')
    Assertion.eq((found.prefix, found.quotes, found.eol, found.lines, found.indent, found.alone),
                 ("r", '"""', "\r\n", ("Do \\d.", "    Then."), "    ", True), "raw docstring, CRLF")
    edit: Edit | None = rewrite_docstring(found, lambda lines: [*lines[:-1], lines[-1].upper()])
    Assertion(edit is not None and edit.replacement == 'r"""Do \\d.\r\n    THEN."""', "rewritten as written")
    Assertion.eq(literal('def f():\n    """One\\nTwo."""\n'), None, "escaped line break refused")
    Assertion.eq(literal('def f():\n    "One." "Two."\n'), None, "implicit concatenation refused")
    quoted: Any = literal('def f():\n    """Say "hi" """\n')
    Assertion.eq(rewrite_docstring(quoted, lambda lines: [lines[0].rstrip()]), None, "a quote closing the literal is refused")
    Assertion.eq(rewrite_docstring(quoted, lambda lines: lines), None, "no change, no edit")
    Assertion.eq(rewrite_docstring(quoted, lambda lines: None), None, "skipped")
    Assertion(not literal('def f(): """One.\n    Two."""\n').alone, "docstring on the header line")


def JT_proven_fixers_summary_period() -> None:
    """
        docstring_summary_period appends a period to the summary (PYPEP257-D400, PYGOOGLE-D2 `summary`) and skips a
        summary that continues, ends with `:`, `,`, `;`, `?`, `!` or `\\`, a doctest, and the length part of D2.

        Returns
        ----------
        None
            Nothing.
    """
    _docstring_cases(DocstringSummaryPeriod(), PERIOD_PEP257, (
        ('def f():\n    """Return x"""\n', 'def f():\n    """Return x."""\n', "one line"),
        ('def f():\n    """Return x  \n\n    More.\n    """\n', 'def f():\n    """Return x.\n\n    More.\n    """\n', "trailing spaces dropped"),
        ('def f():\n    """\n    Return x\n    """\n', 'def f():\n    """\n    Return x.\n    """\n', "summary on the second line"),
        ("def f():\n    r'''Match \\d'''\n", "def f():\n    r'''Match \\d.'''\n", "raw, single quotes"),
        ('def f():\n    """Return the\n    area."""\n', 'def f():\n    """Return the\n    area."""\n', "continues: refused"),
        ('def f():\n    """Return x:"""\n', 'def f():\n    """Return x:"""\n', "colon: refused"),
        ('def f():\n    """Return x,"""\n', 'def f():\n    """Return x,"""\n', "comma: refused"),
        ('def f():\n    """Is it x?"""\n', 'def f():\n    """Is it x?"""\n', "question: refused"),
        ('def f():\n    """Run!"""\n', 'def f():\n    """Run!"""\n', "exclamation: refused"),
        ('def f():\n    """>>> f()"""\n', 'def f():\n    """>>> f()"""\n', "doctest: refused"),
    ))
    _docstring_cases(DocstringSummaryPeriod(), PERIOD_GOOGLE, (
        ('def f():\n    """Return x"""\n', 'def f():\n    """Return x."""\n', "google"),
    ))
    long_summary: str = 'def f():\n    """' + "Word " * 16 + 'end."""\n'
    Assertion.eq(_docstring_fix(DocstringSummaryPeriod(), long_summary, PERIOD_GOOGLE), long_summary, "D2 length part not fixed")
    Assertion.eq(_docstring_fix(DocstringSummaryPeriod(), 'def f():\n    """Return x"""\n', MOOD_PEP257), 'def f():\n    """Return x"""\n',
                 "another aspect")


def JT_proven_fixers_summary_mood() -> None:
    """
        docstring_summary_mood rewrites the first verb in the imperative (PYPEP257-D401) or in the mood of the file
        (PYGOOGLE-D12), keeps its case, and skips properties, accessors, tests and words in capitals.

        Returns
        ----------
        None
            Nothing.
    """
    _docstring_cases(DocstringSummaryMood(), MOOD_PEP257, (
        ('def f():\n    """Returns the path."""\n', 'def f():\n    """Return the path."""\n', "imperative"),
        ('def f():\n    """Applies it."""\n', 'def f():\n    """Apply it."""\n', "ies"),
        ('def f():\n    """\n    fixes it.\n    """\n', 'def f():\n    """\n    fix it.\n    """\n', "lower case kept"),
        ('class A:\n    @property\n    def p(self):\n        """Returns p."""\n', 'class A:\n    @property\n    def p(self):\n        """Returns p."""\n',
         "property: refused"),
        ('class A:\n    @p.setter\n    def p(self, v):\n        """Sets p."""\n', 'class A:\n    @p.setter\n    def p(self, v):\n        """Sets p."""\n',
         "setter: refused"),
        ('def test_f():\n    """Checks f."""\n', 'def test_f():\n    """Checks f."""\n', "test: refused"),
        ('def f():\n    """RETURNS it."""\n', 'def f():\n    """RETURNS it."""\n', "capitals: refused"),
        ('def f():\n    """`Returns` it."""\n', 'def f():\n    """`Returns` it."""\n', "punctuation first: refused"),
    ))
    descriptive: str = 'def f():\n    """Fetches rows."""\n\n\ndef g():\n    """Apply it."""\n\n\ndef h():\n    """Push it."""\n'
    first: str = _docstring_fix(DocstringSummaryMood(), descriptive, MOOD_GOOGLE)
    Assertion.eq(first, descriptive.replace("Apply it", "Applies it"), "descriptive file: ies")
    second: str = _docstring_fix(DocstringSummaryMood(), first, MOOD_GOOGLE)
    Assertion.eq(second, first.replace("Push it", "Pushes it"), "descriptive file: es")
    Assertion.eq(_docstring_fix(DocstringSummaryMood(), second, MOOD_GOOGLE), second, "idempotent")
    imperative: str = 'def f():\n    """Fetch rows."""\n\n\ndef g():\n    """Applies it."""\n'
    Assertion.eq(_docstring_fix(DocstringSummaryMood(), imperative, MOOD_GOOGLE), imperative.replace("Applies", "Apply"), "imperative file")


def JT_proven_fixers_third_person() -> None:
    """
        third_person conjugates every verb of the list so that the mood check reads it back as the same verb, and the
        Google mood finding suggests it.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([third_person(verb) for verb in ("return", "apply", "fix", "push", "catch", "do", "play", "pass")],
                 ["returns", "applies", "fixes", "pushes", "catches", "does", "plays", "passes"], "forms")
    Assertion.eq([verb for verb in sorted(IMPERATIVE_VERBS) if _verb_base(third_person(verb)) != verb], [], "every verb reads back")
    finding: Any = _findings('def f():\n    """Fetches rows."""\n\n\ndef g():\n    """Apply it."""\n', with_defaults(MOOD_GOOGLE, Docstrings.parameters))[0]
    Assertion.eq(finding.data["expected"], "Applies", "D12 suggestion")


def JT_proven_fixers_summary_blank() -> None:
    """
        docstring_summary_blank inserts one blank line after the summary (PYPEP257-D205, PYGOOGLE-D3), removes the
        extra ones for pep257 only, and skips a summary that does not end a sentence.

        Returns
        ----------
        None
            Nothing.
    """
    _docstring_cases(DocstringSummaryBlank(), BLANK_PEP257, (
        ('def f():\n    """Do x.\n    More.\n    """\n', 'def f():\n    """Do x.\n\n    More.\n    """\n', "inserted"),
        ('def f():\n    """Do x.\n\n\n    More.\n    """\n', 'def f():\n    """Do x.\n\n    More.\n    """\n', "extra removed"),
        ('def f():\n    """Is it x?\n    More."""\n', 'def f():\n    """Is it x?\n\n    More."""\n', "question"),
        ('def f():\n    """Do x and\n    more.\n    """\n', 'def f():\n    """Do x and\n    more.\n    """\n', "wrapped summary: refused"),
    ))
    _docstring_cases(DocstringSummaryBlank(), BLANK_GOOGLE, (
        ('def f():\n    """Do x.\n    More.\n    """\n', 'def f():\n    """Do x.\n\n    More.\n    """\n', "google inserted"),
    ))
    extra: str = 'def f():\n    """Do x.\n\n\n    More.\n    """\n'
    Assertion.eq(_findings(extra, with_defaults(BLANK_GOOGLE, Docstrings.parameters)), [], "google accepts extra blank lines")


def JT_proven_fixers_one_line() -> None:
    """
        docstring_one_line joins a one-line docstring with its quotes (PYPEP257-D200, PYPEP8-P804), and skips a text
        ending with a quote or a backslash and a joined line wider than 72 columns.

        Returns
        ----------
        None
            Nothing.
    """
    _docstring_cases(DocstringOneLine(), ONE_LINE_PEP257, (
        ('def f():\n    """\n    Return x.\n    """\n', 'def f():\n    """Return x."""\n', "pep257"),
        ("def f():\n    u'''\n    Return x.\n    '''\n", "def f():\n    u'''Return x.'''\n", "prefix and quotes kept"),
        ('def f():\n    """\n    Say "hi"\n    """\n', 'def f():\n    """\n    Say "hi"\n    """\n', "ending quote: refused"),
    ))
    _docstring_cases(DocstringOneLine(), ONE_LINE_PEP8, (
        ('def f():\n    """Return x.\n    """\n', 'def f():\n    """Return x."""\n', "pep8"),
    ))
    wide: str = 'def f():\n    """\n    ' + "w" * 63 + '.\n    """\n'
    Assertion.eq(_docstring_fix(DocstringOneLine(), wide, ONE_LINE_PEP257), wide, "wider than 72: refused")


def JT_proven_fixers_closing_quotes() -> None:
    """
        docstring_closing_quotes moves the closing quotes of a multi-line docstring onto their own line at the
        indentation of the opening quotes (PYPEP257-D209, PYPEP8-P803), drops the trailing spaces of the last line, and
        skips a docstring that starts on its header line.

        Returns
        ----------
        None
            Nothing.
    """
    _docstring_cases(DocstringClosingQuotes(), CLOSING_PEP257, (
        ('def f():\n    """Do x.\n\n    More.  """\n', 'def f():\n    """Do x.\n\n    More.\n    """\n', "moved"),
        ('class A:\n    def f(self):\n        """Do x.\n        More."""\n', 'class A:\n    def f(self):\n        """Do x.\n        More.\n        """\n',
         "nested indentation"),
        ('def f(): """Do x.\n    More."""\n', 'def f(): """Do x.\n    More."""\n', "header line: refused"),
    ))
    _docstring_cases(DocstringClosingQuotes(), CLOSING_PEP8, (
        ('def f():\n    """Do x.\n\n    More."""\n', 'def f():\n    """Do x.\n\n    More.\n    """\n', "pep8"),
    ))


def JT_proven_fixers_explicit_except() -> None:
    """
        explicit_except writes `except BaseException:` (PYPEP8-E722), proven by its expected tree, and refuses a
        module that may rebind `BaseException`; a second pass finds no bare handler.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str, str], ...] = (
        ("try:\n    x()\nexcept:\n    pass\n", 3, 1, "try:\n    x()\nexcept BaseException:\n    pass\n", "bare"),
        ("def f():\n    try:\n        x()\n    except ValueError:\n        pass\n    except :\n        pass\n", 6, 5,
         "def f():\n    try:\n        x()\n    except ValueError:\n        pass\n    except BaseException:\n        pass\n", "last handler, space"),
        ("BaseException = Exception\ntry:\n    x()\nexcept:\n    pass\n", 4, 1, "BaseException = Exception\ntry:\n    x()\nexcept:\n    pass\n",
         "rebound: refused"),
        ("from m import *\ntry:\n    x()\nexcept:\n    pass\n", 4, 1, "from m import *\ntry:\n    x()\nexcept:\n    pass\n", "star import: refused"),
        ("try:\n    x()\nexcept:\n    pass\n", 2, 1, "try:\n    x()\nexcept:\n    pass\n", "no handler there"),
        ("try:\n    x(\nexcept:\n    pass\n", 3, 1, "try:\n    x(\nexcept:\n    pass\n", "syntax error"),
    )
    for text, line, column, expected, label in cases:
        fixed: str = _code_fix(ExplicitExcept(), text, line, column)
        Assertion.eq(fixed, expected, label)
        Assertion.eq(_code_fix(ExplicitExcept(), fixed, line, column), fixed, f"{label}: idempotent")
    text = "try:\n    x()\nexcept:\n    pass\n"
    context: FixContext = FixContext(source(text), None, SimpleNamespace(location=SimpleNamespace(line=3, column=1), data={}), {})
    Assertion(not ExplicitExcept().proof(context, "try:\n    x()\nexcept Exception:\n    pass\n"), "another class fails the proof")


def JT_proven_fixers_drop_iteration_call() -> None:
    """
        drop_iteration_call drops `.keys()` and `.readlines()` from an iteration (PYGOOGLE-X1), keeps the parentheses
        of the receiver, and refuses a comment in the call, an `async` comprehension and a call with arguments.

        Returns
        ----------
        None
            Nothing.
    """
    keys: dict[str, str] = {"aspect": "dict_keys_iteration"}
    lines: dict[str, str] = {"aspect": "readlines_iteration"}
    cases: tuple[tuple[str, int, int, dict[str, str], str, str], ...] = (
        ("for k in d.keys():\n    pass\n", 1, 10, keys, "for k in d:\n    pass\n", "for loop"),
        ("x = [k for k in (a or b) .keys()]\n", 1, 17, keys, "x = [k for k in (a or b)]\n", "comprehension, parentheses kept"),
        ("ok = k in self.table.keys()\n", 1, 11, keys, "ok = k in self.table\n", "in test"),
        ("for line in f.readlines():\n    pass\n", 1, 13, lines, "for line in f:\n    pass\n", "readlines"),
        ("for k in d.keys(  # c\n):\n    pass\n", 1, 10, keys, "for k in d.keys(  # c\n):\n    pass\n", "comment: refused"),
        ("async def f():\n    return [k async for k in d.keys()]\n", 2, 30, keys, "async def f():\n    return [k async for k in d.keys()]\n",
         "async: refused"),
        ("for k in d.keys(1):\n    pass\n", 1, 10, keys, "for k in d.keys(1):\n    pass\n", "argument: refused"),
        ("for k in d.keys():\n    pass\n", 1, 10, lines, "for k in d.keys():\n    pass\n", "other aspect"),
    )
    for text, line, column, parameters, expected, label in cases:
        fixed: str = _code_fix(DropIterationCall(), text, line, column, parameters)
        Assertion.eq(fixed, expected, label)
        Assertion.eq(_code_fix(DropIterationCall(), fixed, line, column, parameters), fixed, f"{label}: idempotent")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the unsafe fixers that prove their own edits (plan 28 M2): proofs, docstring editor, docstring fixers,
# explicit_except and drop_iteration_call.
JTT_PYTHON_UNITS_ProvenFixers: JarTest = JarTest()
JTT_PYTHON_UNITS_ProvenFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_ProvenFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_ProvenFixers))
