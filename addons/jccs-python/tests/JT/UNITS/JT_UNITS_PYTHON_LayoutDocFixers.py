import configparser
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.fixers import FIXERS
from jccs_python.fixers.docstrings import DocstringReindent, DocstringSectionIndent, DocstringTemplate
from jccs_python.fixers.layout import (BackslashToParens, BreakBeforeOperator, FixComment, ParenthesizeTuple, RemoveCodingCookie,
                                       TripleDoubleQuotes)
from jccs_python.fixers.proofs import code_dump, comments_only
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.docstrings import Docstrings, definitions
from jccs_python.primitives.layout import with_defaults
from jccs_python.verifier import PythonVerifier

from ..helpers import analyse, source, suite_exit_code
from .JT_UNITS_PYTHON_ProjectFixers import _target
from ..projects import RULESETS_DIRECTORY


# Check parameters of the docstring rules the fixers of this group serve, as their rule files set them.
OVER_PEP257: dict[str, Any] = {"aspect": "indentation", "direction": "over", "style": "pep257"}
UNDER_PEP257: dict[str, Any] = {"aspect": "indentation", "direction": "under", "style": "pep257"}
FORMAT_GOOGLE: dict[str, Any] = {"aspect": "section_format", "style": "google", "section_indent": [2, 4]}
COMMENT_PEP8: dict[str, Any] = {"aspect": "comment_after_def", "style": "pep8", "scope": ["method", "init", "magic"]}
PRESENT_PEP257: dict[str, Any] = {"aspect": "present", "style": "pep257", "public_only": False}
YIELDS_GOOGLE: dict[str, Any] = {"aspect": "yields_section", "style": "google"}
ARGS_GOOGLE: dict[str, Any] = {"aspect": "args_section", "style": "google"}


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


def _context(text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, data: Mapping[str, Any] | None = None) -> FixContext:
    """
        Fix context of a diagnostic at a position.

        Parameters
        ----------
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
        FixContext
            The context, without unit (as JCCS gives it for an addon language).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=data or {})
    return FixContext(source(text), None, diagnostic, MappingProxyType(dict(parameters or {})))


def _fix(fixer: Fixer, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None) -> str:
    """
        Text after the fix a fixer proposes for a diagnostic, once its own proof holds (the engine runs the proof on
        every unsafe fix and every safe fix of a fixer that declares one).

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
            The new text (the text itself when nothing is proposed or proven).
    """
    context: FixContext = _context(text, line, column, parameters)
    edits: tuple[Edit, ...] = fixer.propose(context)
    if not edits:
        return text
    after: str = _apply(text, edits)
    return after if not fixer.declared_proofs() or fixer.proof(context, after) else text


def _same_program(before: str, after: str) -> bool:
    """
        Whether the verifier of the frontend accepts a fix (the proof of a safe fix).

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


def _cases(fixer: Fixer, cases: tuple[tuple[str, int, int, str], ...], parameters: Mapping[str, Any] | None = None, safe: bool = False) -> None:
    """
        Assert the result of a fixer on each case, that a safe fix is proven by the verifier and an unsafe one keeps
        the tree, and that a second pass at the same place proposes nothing new (idempotence).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        cases : tuple[tuple[str, int, int, str], ...]
            (text, line, column, expected text); the expected text equals the text for a refused case.
        parameters : Mapping[str, Any] | None
            Check parameters.
        safe : bool
            Whether the verifier must prove the fix.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, column, expected in cases:
        fixed: str = _fix(fixer, text, line, column, parameters)
        Assertion.eq(fixed, expected, f"{fixer.kind}: {text!r}")
        if safe:
            Assertion(_same_program(text, fixed), f"{fixer.kind}: {text!r} verified")
        else:
            Assertion.eq(code_dump(fixed), code_dump(text), f"{fixer.kind}: {text!r} same code")
        Assertion.eq(_fix(fixer, fixed, line, column, parameters), fixed, f"{fixer.kind}: {text!r} idempotent")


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
    return [finding for definition in definitions(unit) if definition.category in parameters["scope"]
            for finding in Docstrings()._check(unit, definition, str(parameters["aspect"]), parameters, ())]


def _docstring_fix(fixer: Fixer, text: str, parameters: Mapping[str, Any]) -> str:
    """
        Text after the first fix a docstring fixer proposes for the findings of its check, once the `code_dump` proof
        holds.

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
            return after if fixer.proof(context, after) and code_dump(after) == code_dump(text) else text
    return text


def _docstring_cases(fixer: Fixer, parameters: Mapping[str, Any], cases: tuple[tuple[str, str, str], ...]) -> None:
    """
        Assert the result of a docstring fixer on each case, that the code is unchanged, that the check reports
        nothing on a fixed text, and that a second pass proposes nothing (idempotence).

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


def _declares(path: str, check: str, fix: str, kind: str) -> None:
    """
        Assert that a check of a rule file declares a fix of a kind.

        Parameters
        ----------
        path : str
            Rule file, relative to the rulesets directory.
        check : str
            Check identifier.
        fix : str
            `safe` or `unsafe`.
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
    Assertion.eq((section.get("fix"), section.get("fix.kind")), (fix, kind), f"{path}: {fix} fix")


def JT_layout_doc_fixers_declared() -> None:
    """
        The fixers of plan 28 M4 (layout and docstrings) are registered once for `python`, name their proof when they
        are unsafe, and are declared by the rules they serve.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    proofs: dict[str, tuple[str, ...]] = {
        "fix_comment": ("comments_only",), "remove_coding_cookie": ("comments_only",), "parenthesize_tuple": (), "break_before_operator": (),
        "backslash_to_parens": (), "docstring_reindent": ("code_dump",), "docstring_section_indent": ("code_dump",),
    }
    for fixer in FIXERS:
        if fixer.kind in proofs:
            Assertion.eq(kinds.count(fixer.kind), 1, f"{fixer.kind} once")
            Assertion.eq(fixer.declared_proofs(), proofs[fixer.kind], f"{fixer.kind} proof")
            Assertion.eq(fixer.languages, ("python",), f"{fixer.kind} language")
    _declares("pep8/comments/block_hashes.ini", "hashes", "unsafe", "python:fix_comment")
    _declares("pep8/encoding/no_declaration.ini", "cookie", "unsafe", "python:remove_coding_cookie")
    _declares("pep8/trailing_commas/singleton_parens.ini", "parens", "safe", "python:parenthesize_tuple")
    _declares("pep8/line_length/break_before_operator.ini", "break", "safe", "python:break_before_operator")
    _declares("google/layout/no_backslash.ini", "backslash", "safe", "python:backslash_to_parens")
    _declares("pep257/layout/over_indented.ini", "indent", "unsafe", "python:docstring_reindent")
    _declares("pep257/layout/under_indented.ini", "indent", "unsafe", "python:docstring_reindent")
    _declares("google/docstrings/section_format.ini", "format", "unsafe", "python:docstring_section_indent")
    _declares("pep8/docstrings/non_public_comment.ini", "comment", "unsafe", "python:docstring_template")


def JT_layout_doc_fixers_comments_only() -> None:
    """
        The `comments_only` proof: same tree and the same comments once normalised; a code change, a comment changed
        beyond the normalisation, and a text that does not parse fail it.

        Returns
        ----------
        None
            Nothing.
    """
    hashes: Any = lambda comment: comment.lstrip("#").strip()
    Assertion(comments_only("## a\nx = 1\n", "# a\nx = 1\n", hashes), "hashes collapsed")
    Assertion(not comments_only("## a\nx = 1\n", "# b\nx = 1\n", hashes), "comment text changed")
    Assertion(not comments_only("## a\nx = 1\n", "# a\nx = 2\n", hashes), "code changed")
    Assertion(not comments_only("x = (\n", "x = (\n", hashes), "syntax error")
    drop: Any = lambda comment: None if comment == "# drop" else comment
    Assertion(comments_only("# drop\nx = 1\n", "x = 1\n", drop), "comment dropped by the normalisation")
    Assertion(not comments_only("# keep\nx = 1\n", "x = 1\n", drop), "other comment removed")


def JT_layout_doc_fixers_block_hashes() -> None:
    """
        `fix_comment` on PYPEP8-E266 (plan 28, P-09): a run of `#` becomes one `#` and one space; a banner of `#` only,
        a shebang on line 1 and `#:` are not reported, so never rewritten. The inline `##` is the unsafe fallback of
        the safe E262 check.

        Returns
        ----------
        None
            Nothing.
    """
    hashes: dict[str, str] = {"aspect": "block_hashes"}
    _cases(FixComment(), (
        ("## Compute the area.\nx = 1\n", 1, 1, "# Compute the area.\nx = 1\n"),
        ("###   Banner text\nx = 1\n", 1, 1, "# Banner text\nx = 1\n"),
        ("if x:\n    ## Nested.\n    y = 1\n", 2, 5, "if x:\n    # Nested.\n    y = 1\n"),
        ("#####\nx = 1\n", 1, 1, "#####\nx = 1\n"),
        ("#!/usr/bin/env python3\nx = 1\n", 1, 1, "#!/usr/bin/env python3\nx = 1\n"),
        ("#: Attribute doc.\nx = 1\n", 1, 1, "#: Attribute doc.\nx = 1\n"),
        ("## Compute.\nx = 1\n", 2, 1, "## Compute.\nx = 1\n"),
    ), hashes)
    inline: FixContext = _context("x = 1  ## note\n", 1, 8, {"aspect": "inline_start"})
    fixer: FixComment = FixComment()
    Assertion.eq(fixer.propose(inline), (), "inline ##: no safe edit")
    fallback: tuple[Edit, ...] = fixer.fallback(inline)
    Assertion.eq(_apply("x = 1  ## note\n", fallback), "x = 1  # note\n", "inline ##: unsafe fallback")
    Assertion(fixer.fallback_proof(inline, "x = 1  # note\n"), "inline ##: fallback proven")
    Assertion(not fixer.fallback_proof(inline, "x = 1  # other\n"), "inline ##: another text fails the proof")
    Assertion.eq(fixer.fallback(_context("x = 1  ## note\n", 1, 8, {"aspect": "inline_gap"})), (), "fallback of another aspect")
    Assertion.eq(fixer.fallback(_context("x = 1  #note\n", 1, 8, {"aspect": "inline_start"})), (), "fallback of one #")
    safe: str = _fix(fixer, "x = 1  #note\n", 1, 8, {"aspect": "inline_start"})
    Assertion.eq(safe, "x = 1  # note\n", "safe aspect still proven by comments_only")


def JT_layout_doc_fixers_coding_cookie() -> None:
    """
        `remove_coding_cookie` on PYPEP8-P101 (plan 28, P-11): a UTF-8 cookie alone on its line goes, on line 1 or 2;
        another encoding, a modeline with other settings and a cookie after code stay.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(RemoveCodingCookie(), (
        ("# -*- coding: utf-8 -*-\nx = 1\n", 1, 1, "x = 1\n"),
        ("#!/usr/bin/env python3\n# coding=utf8\nx = 1\n", 1, 1, "#!/usr/bin/env python3\nx = 1\n"),
        ("# vim: set fileencoding=UTF_8 :\nx = 1\n", 1, 1, "x = 1\n"),
        ("# coding: Utf-8\r\nx = 1\r\n", 1, 1, "x = 1\r\n"),
        ("# -*- coding: latin-1 -*-\nx = 1\n", 1, 1, "# -*- coding: latin-1 -*-\nx = 1\n"),
        ("# vim: set fileencoding=utf-8 ts=4 :\nx = 1\n", 1, 1, "# vim: set fileencoding=utf-8 ts=4 :\nx = 1\n"),
        ("x = 1  # coding: utf-8\n", 1, 1, "x = 1  # coding: utf-8\n"),
        ("# a\n# b\n# coding: utf-8\nx = 1\n", 1, 1, "# a\n# b\n# coding: utf-8\nx = 1\n"),
    ))
    context: FixContext = _context("# coding: utf-8\n# keep\nx = 1\n", 1, 1)
    Assertion(not RemoveCodingCookie().proof(context, "# coding: utf-8\nx = 1\n"), "another comment removed: proof fails")


def JT_layout_doc_fixers_parenthesize_tuple() -> None:
    """
        `parenthesize_tuple` on PYPEP8-P501 (plan 28, P-04): the one-element tuple after `=`, `return`, `yield`, a
        block colon or at the start of a statement is wrapped from its first token to its comma; a statement
        continued with a backslash and a tuple holding a comment are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    parens: dict[str, str] = {"aspect": "singleton_parens"}
    _cases(ParenthesizeTuple(), (
        ("x = 1,\n", 1, 6, "x = (1,)\n"),
        ("x: tuple = 'a',\n", 1, 15, "x: tuple = ('a',)\n"),
        ("x = lambda: 1,\n", 1, 14, "x = (lambda: 1,)\n"),
        ("x = a if b else c,\n", 1, 18, "x = (a if b else c,)\n"),
        ("x = f(\n    1),\n", 2, 7, "x = (f(\n    1),)\n"),
        ("x = 1,  # note\n", 1, 6, "x = (1,)  # note\n"),
        ("def f():\n    return g(),\n", 2, 15, "def f():\n    return (g(),)\n"),
        ("def f():\n    yield 1,\n", 2, 12, "def f():\n    yield (1,)\n"),
        ("x = 1 + \\\n    2,\n", 2, 6, "x = 1 + \\\n    2,\n"),
        ("x = f(  # c\n    1),\n", 2, 7, "x = f(  # c\n    1),\n"),
    ), parens, safe=True)


def JT_layout_doc_fixers_break_before_operator() -> None:
    """
        `break_before_operator` on PYPEP8-W504 (plan 28, P-06): the operator moves to the start of the next line
        inside brackets; a backslash continuation and a comment after the operator are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    aspect: dict[str, str] = {"aspect": "break_after_operator"}
    _cases(BreakBeforeOperator(), (
        ("x = (a +\n     b)\n", 1, 8, "x = (a\n     + b)\n"),
        ("x = (a and\n     b)\n", 1, 8, "x = (a\n     and b)\n"),
        ("x = f(a -  \n      b)\n", 1, 9, "x = f(a\n      - b)\n"),
        ("x = (a +  # why\n     b)\n", 1, 8, "x = (a +  # why\n     b)\n"),
        ("x = a + \\\n    b\n", 1, 7, "x = a + \\\n    b\n"),
    ), aspect, safe=True)


def JT_layout_doc_fixers_backslash_to_parens() -> None:
    """
        `backslash_to_parens` on PYGOOGLE-L2 (plan 28, P-07): an assignment value, a return value, the condition of
        `if`, `elif`, `while` and `assert` are wrapped in parentheses and their backslashes removed; a backslash inside
        brackets is only removed; `with`, `import`, `del`, a decorator, an `assert` message, a block body on the
        header line and a line with a comment are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    aspect: dict[str, Any] = {"aspect": "backslash", "with_backslash_min": 3}
    _cases(BackslashToParens(), (
        ("x = a + \\\n    b\n", 1, 9, "x = (a +\n    b)\n"),
        ("x = \\\n    a\n", 1, 5, "x = (\n    a)\n"),
        ("x += a + \\\n    b\n", 1, 10, "x += (a +\n    b)\n"),
        ("def f():\n    return a + \\\n        b\n", 2, 16, "def f():\n    return (a +\n        b)\n"),
        ("if a and \\\n   b:\n    pass\n", 1, 10, "if (a and\n   b):\n    pass\n"),
        ("while a and \\\n      b:\n    pass\n", 1, 13, "while (a and\n      b):\n    pass\n"),
        ("assert a or \\\n    b, 'm'\n", 1, 13, "assert (a or\n    b), 'm'\n"),
        ("f(a, \\\n  b)\n", 1, 6, "f(a,\n  b)\n"),
        ("assert a, \\\n    'm'\n", 1, 11, "assert a, \\\n    'm'\n"),
        ("x = a + \\\n    b  # c\n", 1, 9, "x = a + \\\n    b  # c\n"),
        ("from os import path, \\\n    sep\n", 1, 22, "from os import path, \\\n    sep\n"),
        ("del a, \\\n    b\n", 1, 8, "del a, \\\n    b\n"),
        ("if a and \\\n   b: pass\n", 1, 10, "if a and \\\n   b: pass\n"),
        ("x, \\\n    y = 1, 2\n", 1, 4, "x, \\\n    y = 1, 2\n"),
    ), aspect, safe=True)


def JT_layout_doc_fixers_backslash_with() -> None:
    """
        `backslash_to_parens` on a `with` statement (plan 28, P-07): the context expression of one manager is wrapped
        in every version; several managers (or a backslash before `as`) are wrapped together only for a project that
        targets Python 3.9 or later, never without a project view.

        Returns
        ----------
        None
            Nothing.
    """
    parameters: dict[str, Any] = {"aspect": "backslash", "with_backslash_min": 3}
    one: str = "with a.b \\\n        .c() as f:\n    pass\n"
    one_fixed: str = "with (a.b\n        .c()) as f:\n    pass\n"
    two: str = "with open(a) as f, \\\n     open(b) as g:\n    pass\n"
    two_fixed: str = "with (open(a) as f,\n     open(b) as g):\n    pass\n"
    alias: str = "with open(a) \\\n        as f:\n    pass\n"
    alias_fixed: str = "with (open(a)\n        as f):\n    pass\n"
    cases: tuple[tuple[str, int, Any, str, str], ...] = (
        (one, 1, None, one_fixed, "one manager, no project view"),
        (one, 1, _target((3, 8)), one_fixed, "one manager, 3.8"),
        ("async def h():\n    async with a.b \\\n            .c() as f:\n        pass\n", 2, _target((3, 8)),
         "async def h():\n    async with (a.b\n            .c()) as f:\n        pass\n", "async with"),
        (two, 1, _target((3, 9)), two_fixed, "two managers, 3.9"),
        (two, 1, _target((3, 8)), two, "two managers, 3.8: refused"),
        (two, 1, None, two, "two managers, no project view: refused"),
        (alias, 1, _target((3, 12)), alias_fixed, "backslash before as, 3.12"),
        (alias, 1, _target((3, 8)), alias, "backslash before as, 3.8: refused"),
        ("with a as b, \\\n     c as d: pass\n", 1, _target((3, 12)), "with a as b, \\\n     c as d: pass\n", "body on the header line"),
        ("with a as b, \\\n     c as d:  # c\n    pass\n", 1, _target((3, 12)), "with a as b, \\\n     c as d:  # c\n    pass\n", "comment"),
    )
    for text, line, project, expected, label in cases:
        diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=1), data={})
        context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType(parameters), project=project) if project else _context(
            text, line, 1, parameters)
        fixed: str = _apply(text, BackslashToParens().propose(context))
        Assertion.eq(fixed, expected, label)
        Assertion(_same_program(text, fixed), f"{label}: verified")
        again: FixContext = FixContext(source(fixed), None, diagnostic, MappingProxyType(parameters), project=project) if project else _context(
            fixed, line, 1, parameters)
        Assertion.eq(_apply(fixed, BackslashToParens().propose(again)), fixed, f"{label}: idempotent")


def JT_layout_doc_fixers_triple_double_quotes() -> None:
    """
        `triple_double_quotes` with a final `"` (plan 28, P-48): the quote is escaped, which keeps the value; an
        escaped final quote is kept as is; a raw string or a docstring with an unescaped final quote (PYPEP257-D301
        would report the backslash) and a one-quote string ending with a backslash are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(TripleDoubleQuotes(), (
        ("a = '''say \"hi\"'''\n", 1, 5, 'a = """say "hi\\""""\n'),
        ("a = '''say \"\"'''\n", 1, 5, 'a = """say "\\""""\n'),
        ("a = '''a\\\"'''\n", 1, 5, 'a = """a\\""""\n'),
        ("a = r'''a\\\"'''\n", 1, 5, 'a = r"""a\\""""\n'),
        ("a = 'say \"hi\"'\n", 1, 5, 'a = """say "hi\\""""\n'),
        ("a = r'''say \"hi\"'''\n", 1, 5, "a = r'''say \"hi\"'''\n"),
        ("a = 'a\\\\'\n", 1, 5, "a = 'a\\\\'\n"),
        ("def f():\n    \'\'\'Say \"hi\"\'\'\'\n", 2, 5, "def f():\n    \'\'\'Say \"hi\"\'\'\'\n"),
        ("\'\'\'Say \"hi\"\'\'\'\n", 1, 1, "\'\'\'Say \"hi\"\'\'\'\n"),
        ("\'\'\'Say \"hi\\\"\'\'\'\n", 1, 1, '"""Say "hi\\""""\n'),
    ), safe=True)


def JT_layout_doc_fixers_docstring_reindent() -> None:
    """
        `docstring_reindent` on PYPEP257-D207 and D208 (plan 28, P-18): every line after the first moves by the same
        number of spaces, relative indentation (lists, doctests) kept, a closing-quotes line at the quotes; quotes
        after code, a backslash continuation and a last line of text that stays deeper are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    over: str = 'def f():\n    """Do it.\n\n        Text:\n            more.\n        """\n    return 1\n'
    under: str = 'def f():\n    """Do it.\n\n  Text.\n\n  >>> f()\n  1\n    """\n    return 1\n'
    _docstring_cases(DocstringReindent(), OVER_PEP257, (
        (over, 'def f():\n    """Do it.\n\n    Text:\n        more.\n    """\n    return 1\n', "over-indented"),
        ('def f():\n    """Do it.\n\n    Text.\n        """\n    return 1\n', 'def f():\n    """Do it.\n\n    Text.\n    """\n    return 1\n',
         "closing quotes only"),
        ('def f():\n    """Do it.\n\n        Text. \\\n        More.\n        """\n    return 1\n',
         'def f():\n    """Do it.\n\n        Text. \\\n        More.\n        """\n    return 1\n', "backslash continuation"),
        ('def f():\n    """Do it.\n\n    Text:\n      - item."""\n    return 1\n', 'def f():\n    """Do it.\n\n    Text:\n      - item."""\n    return 1\n',
         "last line of text deeper"),
        ('def f(): """Do it.\n\n        Text.\n        """\n', 'def f(): """Do it.\n\n        Text.\n        """\n', "quotes after code"),
    ))
    _docstring_cases(DocstringReindent(), UNDER_PEP257, (
        (under, 'def f():\n    """Do it.\n\n    Text.\n\n    >>> f()\n    1\n    """\n    return 1\n', "under-indented, doctest kept"),
    ))


def JT_layout_doc_fixers_section_indent() -> None:
    """
        `docstring_section_indent` on PYGOOGLE-D11 (plan 28, P-19): the content of a section moves to the item indent
        of the file (4 when the file has none), continuation lines with their item; other problems of the check and
        a line less indented than the first item are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    reference: str = 'def g(a):\n    """Do g.\n\n    Args:\n      a: A.\n    """\n\n\n'
    _docstring_cases(DocstringSectionIndent(), FORMAT_GOOGLE, (
        (reference + 'def f(a):\n    """Do it.\n\n    Args:\n            a: A,\n              more.\n    """\n',
         reference + 'def f(a):\n    """Do it.\n\n    Args:\n      a: A,\n        more.\n    """\n', "file indent 2"),
        ('def f(a):\n    """Do it.\n\n    Raises:\n            IOError: Bad.\n    """\n', 'def f(a):\n    """Do it.\n\n    Raises:\n        IOError: Bad.\n    """\n',
         "default indent 4"),
        ('def f(a):\n    """Do it.\n\n    Args\n        a: A.\n    """\n', 'def f(a):\n    """Do it.\n\n    Args\n        a: A.\n    """\n', "missing colon"),
        ('def f(a):\n    """Do it.\n\n    Args:\n            a: A.\n          b: B.\n    """\n',
         'def f(a):\n    """Do it.\n\n    Args:\n            a: A.\n          b: B.\n    """\n', "line less indented than the first item"),
    ))


def JT_layout_doc_fixers_template() -> None:
    """
        `docstring_template` gaps (plan 28, P-20, P-50, P-51, P-52): a non-public method without docstring nor comment
        gets the pep8 one-line template (not an `@overload`); a generator documenting `Returns:` gets `Yields:` (not
        when it also returns a value); a body on the header line moves under the template; a docstring holding a
        backslash gets its section.

        Returns
        ----------
        None
            Nothing.
    """
    method: str = 'class A:\n    """A."""\n\n    def _area(self):\n        return 1\n'
    _docstring_cases(DocstringTemplate(), COMMENT_PEP8, (
        (method, 'class A:\n    """A."""\n\n    def _area(self):\n        """Describe _area."""\n        return 1\n', "non-public method"),
        ('from typing import overload\n\n\nclass A:\n    """A."""\n\n    @overload\n    def _f(self, x: int) -> int: ...\n',
         'from typing import overload\n\n\nclass A:\n    """A."""\n\n    @overload\n    def _f(self, x: int) -> int: ...\n', "overload"),
        ('class A:\n    """A."""\n\n    def _area(self):\n        # Area.\n        return 1\n',
         'class A:\n    """A."""\n\n    def _area(self):\n        # Area.\n        return 1\n', "comment after the def line"),
    ))
    generator: str = 'def f(a):\n    """Do it.\n\n    Returns:\n        Rows.\n    """\n    yield a\n'
    _docstring_cases(DocstringTemplate(), YIELDS_GOOGLE, (
        (generator, generator.replace("Returns:", "Yields:"), "generator documenting Returns"),
        (generator + "    return 2\n", generator + "    return 2\n", "generator that returns a value"),
    ))
    _docstring_cases(DocstringTemplate(), PRESENT_PEP257, (
        ('"""M."""\n\n\ndef one(value: int) -> int: return value  # keep\n',
         '"""M."""\n\n\ndef one(value: int) -> int:\n    """Describe one."""\n    return value  # keep\n', "body on the header line"),
        ('"""M."""\n\n\ndef two(v): x = v; return x;\n', '"""M."""\n\n\ndef two(v):\n    """Describe two."""\n    x = v\n    return x\n', "two statements"),
        ('"""M."""\n\n\nclass Point: pass\n', '"""M."""\n\n\nclass Point:\n    """Describe Point."""\n\n    pass\n', "class"),
        ('"""M."""\n\n\ndef three(v): return (v +\n                      1)\n', '"""M."""\n\n\ndef three(v): return (v +\n                      1)\n',
         "body over several lines"),
    ))
    backslash: str = 'def f(a):\n    """Match \\\\d+.\n\n    Returns:\n        Rows.\n    """\n    return a\n'
    _docstring_cases(DocstringTemplate(), ARGS_GOOGLE, (
        (backslash, 'def f(a):\n    """Match \\\\d+.\n\n    Args:\n        a: Describe a and its type.\n\n    Returns:\n        Rows.\n    """\n    return a\n',
         "docstring holding a backslash"),
    ))


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the layout and docstring fixers of plan 28 M4: fix_comment (E266), remove_coding_cookie, parenthesize_tuple,
# break_before_operator, backslash_to_parens, triple_double_quotes (final quote), docstring_reindent,
# docstring_section_indent and the docstring_template gaps.
JTT_PYTHON_UNITS_LayoutDocFixers: JarTest = JarTest()
JTT_PYTHON_UNITS_LayoutDocFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_LayoutDocFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_LayoutDocFixers))
