"""
    Self-test of the Python addon (plan 23, section 9, PYTHON-16): the cases `jccs addons --test python` runs as
    `addons/python/selftest/<id>`. They ship with the distribution (the `tests/` folder does not), so they check what an
    installed addon needs on the interpreter of the user: the tokenizer, the positions, the recovery, the verifier and
    the target version and the standard library names of the import groups.
"""
import sys
from typing import Any

from jccs_api.testing import SelfTestCase


__all__ = ["cases"]


# A Python file with the token traps of plan 23, section 4.2: `{{` in f-strings, CRLF, a form feed, tabs, non-ASCII.
LOSSLESS_TEXT: str = "x = f'a{{b}}{c!r:>{w}}'\r\n\x0cdef f():\r\n\tif x:\r\n\t\treturn 'é'  # ü\r\n"

# A t-string (Python 3.14 and newer only).
TSTRING_TEXT: str = "y = t'{{a}}{b}'\n"

# A line whose `ast` byte columns differ from its character columns.
UTF8_TEXT: str = "é = 1; x = 2\n"

# A file with an unterminated string and an unclosed bracket, then a healthy function.
BROKEN_TEXT: str = "s = 'abc\nx = (1,\ndef ok():\n    return 1\n"

# Imports and the group the import primitive gives them, with `mypkg` as a first-party module.
STDLIB_IMPORTS: tuple[tuple[str, str], ...] = (
    ("import os", "stdlib"),
    ("from json import loads", "stdlib"),
    ("import os.path", "stdlib"),
    ("import requests", "third_party"),
    ("import mypkg.core", "first_party"),
)


def _unit(text: str) -> Any:
    """
        Analyse a text as `a.py`.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        Any
            The PythonUnit.
    """
    from jccs_api.analysis import build_source_file
    from jccs_python.frontend import PythonFrontend

    return PythonFrontend().analyse(build_source_file("a.py", text.encode("utf-8"), kind="python:source", language="python"), {})


def _tokens_lossless() -> None:
    """
        Joining the tokens gives the text back, f-string parts keep every character, offsets are consistent.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The tokenizer lost or moved text.
    """
    texts: list[str] = [LOSSLESS_TEXT, *([TSTRING_TEXT] if sys.version_info >= (3, 14) else [])]
    for text in texts:
        unit: Any = _unit(text)
        assert "".join(token.text for token in unit.tokens) == text, f"joining the tokens does not give {text!r} back"
        assert all(text.startswith(token.text, token.offset) for token in unit.tokens), f"a token offset is wrong in {text!r}"
        assert not unit.errors, f"unexpected errors in {text!r}: {unit.errors}"
    tokens: list[Any] = list(_unit(LOSSLESS_TEXT).tokens)
    start: int = next(token.index for token in tokens if token.kind == "fstring_start")
    literal: list[Any] = [token for token in tokens[start + 1:] if token.offset < next(item.offset for item in tokens[start:] if item.text == "{")]
    assert all(token.kind == "fstring_middle" for token in literal), f"the literal part has the kinds {[token.kind for token in literal]}"
    assert "".join(token.text for token in literal) == "a{{b}}", f"the literal part is {''.join(token.text for token in literal)!r}, not 'a{{{{b}}}}'"


def _positions_utf8() -> None:
    """
        `ast` byte columns map to the right tokens on a non-ASCII line.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A node starts on the wrong token.
    """
    assigns: list[Any] = list(_unit(UTF8_TEXT).tree.descendants("assign"))
    assert [(node.first.text, node.column) for node in assigns] == [("é", 1), ("x", 8)], f"assignments at {[(node.first.text, node.column) for node in assigns]}"


def _broken_file() -> None:
    """
        A broken file is analysed without raising: error nodes, errors, and the healthy function parsed.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The recovery failed.
    """
    unit: Any = _unit(BROKEN_TEXT)
    assert "".join(token.text for token in unit.tokens) == BROKEN_TEXT, "the tokens of the broken file are not lossless"
    assert unit.errors, "no error recorded"
    kinds: list[str] = [node.kind for node in unit.tree.children]
    assert "error" in kinds and "function_definition" in kinds, f"top-level nodes are {kinds}"


def _verifier() -> None:
    """
        The verifier accepts a whitespace edit and refuses a docstring or a name edit.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The verifier accepted or refused the wrong edit.
    """
    from jccs_python.verifier import PythonVerifier

    verifier: PythonVerifier = PythonVerifier()
    before: Any = _unit("def f(a,b):\n    \"\"\"Doc.\"\"\"\n    return a+b  # sum\n")
    assert verifier.same_program(before, _unit("def f(a, b):\n    \"\"\"Doc.\"\"\"\n    return a + b  # sum\n")) is None, "a whitespace edit is refused"
    assert verifier.same_program(before, _unit("def f(a,b):\n    \"\"\"Doc. \"\"\"\n    return a+b  # sum\n")) is not None, "a docstring edit is accepted"
    assert verifier.same_program(before, _unit("def f(a,c):\n    \"\"\"Doc.\"\"\"\n    return a+c  # sum\n")) is not None, "a name edit is accepted"


def _target_version() -> None:
    """
        `python:E0001` for 2.7 and for a version newer than the interpreter; `requires-python` gives its lower bound.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A version is resolved wrongly.
    """
    from jccs_python.errors import TargetVersionError
    from jccs_python.settings import resolve_target_version

    running: tuple[int, int] = (sys.version_info.major, sys.version_info.minor)
    for value in ("2.7", f"3.{running[1] + 1}", "three"):
        try:
            resolve_target_version(value)
        except TargetVersionError as error:
            assert error.code == "python:E0001", f"unexpected code {error.code}"
            continue
        raise AssertionError(f"target_version = {value} is accepted")
    assert resolve_target_version("3.9") == (3, 9), "3.9 is not resolved to (3, 9)"
    for specifier in (">=3.10", "~=3.10.2", "==3.10.*", ">=3.10,<4"):
        resolved: tuple[int, int] = resolve_target_version("auto", f"[project]\nrequires-python = \"{specifier}\"\n", running=(3, 12))
        assert resolved == (3, 10), f"requires-python {specifier} gives {resolved}"
    assert resolve_target_version("auto") == running, "auto without pyproject.toml is not the running interpreter"


def _stdlib_names() -> None:
    """
        `sys.stdlib_module_names` is present and the import groups classify `os` and `json` as the standard library.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The interpreter has no standard library names, or an import is in the wrong group.
    """
    import ast

    from jccs_python.primitives.code import Imports

    names: Any = getattr(sys, "stdlib_module_names", None)
    assert isinstance(names, frozenset) and {"os", "json"} <= names, "sys.stdlib_module_names is missing or incomplete"
    context: dict[str, Any] = {"parties": (frozenset({"mypkg"}), frozenset(), frozenset())}
    group_of: Any = Imports()._classifier("a.py", context, {"groups": ("stdlib", "third_party", "first_party")})
    for text, expected in STDLIB_IMPORTS:
        group: str = group_of(ast.parse(text).body[0])
        assert group == expected, f"{text!r} is in the group {group}, not {expected}"


def cases() -> tuple[SelfTestCase, ...]:
    """
        Self-test cases of the addon (the manifest `selftest` reference).

        Returns
        ----------
        tuple[SelfTestCase, ...]
            The cases.
    """
    return (
        SelfTestCase("tokens-lossless", "The tokens keep every character: f-strings, CRLF, form feeds, tabs, non-ASCII.", _tokens_lossless),
        SelfTestCase("positions-utf8", "ast byte columns map to the right tokens on a non-ASCII line.", _positions_utf8),
        SelfTestCase("broken-file", "A broken file gives error nodes and keeps its healthy statements.", _broken_file),
        SelfTestCase("verifier", "The verifier accepts whitespace edits and refuses docstring and name edits.", _verifier),
        SelfTestCase("target-version", "target_version and requires-python resolve, or raise python:E0001.", _target_version),
        SelfTestCase("stdlib-names", "sys.stdlib_module_names is present and the import groups classify os and json.", _stdlib_names),
    )
