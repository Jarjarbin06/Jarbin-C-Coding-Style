from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_python.tokens import FLAG_ERROR

from ..helpers import analyse, suite_exit_code


# Broken inputs that every analysis survives: truncated code, invalid syntax, random bytes, deep nesting, mixed tabs
# and spaces, invalid UTF-8, lone backslashes, unclosed f-strings.
BROKEN_INPUTS: tuple[str | bytes, ...] = (
    "def f(:\n", "class\n", "x = = 1\n", "if x\n    pass\n", "return (\n", "f'{\n", "f'{x\n", "'''open\n", "\\", "x = 1 \\",
    b"\x00\x01\x02\xff", b"\xff\xfe\xfd", b"x = '\xff'\n", "(((([[[{{{", "}}}])))", "\t \r\r\n\x0c", "\"'`", "(" * 500,
    "if a:\n\tif b:\n        pass\n", "if a:\n        x = 1\n\ty = 2\n", "@\n", "@dec\n", "lambda:", "match x:\n  case\n",
    "def f():\n    return 1\n  x = 2\n", "x = [\n" * 50, "async\n", "f'{x!z}'\n", "0x\n", "1__0\n", "é = 'ü\n",
)


# Message prefix of the safety net of `analyse` (a frontend bug turned into one error node): it must never be reached,
# since it also gives lossless tokens and nodes with tokens.
INTERNAL_ERROR: str = "internal error of the Python frontend"


def _top(unit: Any) -> list[str]:
    """
        Kinds of the top-level nodes of a unit.

        Parameters
        ----------
        unit : Any
            The PythonUnit.

        Returns
        ----------
        list[str]
            The kinds.
    """
    return [node.kind for node in unit.tree.children]


def JT_recovery_never_raises() -> None:
    """
        `analyse` handles broken input without its safety net (no internal error, which would also be lossless); the
        tokens stay lossless and every node spans tokens.

        Returns
        ----------
        None
            Nothing.
    """
    for text in BROKEN_INPUTS:
        unit: Any = analyse(text)
        Assertion.eq("".join(token.text for token in unit.tokens), unit.source.text, f"lossless {text!r}")
        Assertion(all(node.first is not None for node in unit.tree.walk() if node is not unit.tree), f"spans {text!r}")
        Assertion.eq([issue.message for issue in unit.errors if issue.message.startswith(INTERNAL_ERROR)], [], f"no internal error {text!r}")


def JT_recovery_token_error() -> None:
    """
        A `TokenError` keeps the tokens produced before it, hands the rest to the fallback lexer, and is listed in
        `unit.errors` as a `token` error next to the `syntax` error of its chunk.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("a = 1\ns = 'abc\nx = 2\n")
    Assertion.eq([(issue.kind, issue.line) for issue in unit.errors], [("syntax", 2), ("token", 2)], "errors")
    Assertion.eq([token.text for token in unit.tokens if FLAG_ERROR in token.flags], ["s"], "error flag")
    Assertion.eq(_top(unit), ["assign", "error", "assign"], "chunks")
    error: Any = unit.tree.children[1]
    Assertion.eq((error.first.text, error.last.text, error.fields["line"]), ("s", "'abc", 2), "error node")
    Assertion("unterminated string" in error.fields["message"], "message")


def JT_recovery_chunks() -> None:
    """
        After a `SyntaxError` each top-level chunk is parsed alone: the healthy ones give their subtree, the broken ones
        an `error` node; `else`, `except` and closing brackets at column 0 stay with the statement above.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("def bad(:\n    pass\n\ndef good():\n    return 1\n\nif x:\n    y = [\n1,\n]\nelse:\n    pass\n")
    Assertion.eq(_top(unit), ["error", "function_definition", "if"], "chunks")
    Assertion.eq([issue.line for issue in unit.errors if issue.kind == "syntax"], [1], "syntax error line")
    Assertion.eq([issue.line for issue in unit.errors if issue.kind == "token"], [12], "the tokenizer sees the open bracket up to the end")
    Assertion.eq(unit.tree.children[1].fields["name"], "good", "healthy function")
    try_unit: Any = analyse("try:\n    pass\nexcept E:\n    pass\nfinally:\n    pass\nx = (\n")
    Assertion.eq(_top(try_unit), ["try", "error"], "try stays whole")


def JT_recovery_decorators_stay() -> None:
    """
        Decorators stay in the chunk of the definition below them.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("@first\n@second\ndef f(:\n    pass\n@ok\ndef g():\n    pass\n")
    Assertion.eq(_top(unit), ["error", "function_definition"], "chunks")
    Assertion.eq((unit.tree.children[0].first.text, unit.tree.children[0].line), ("@", 1), "error node starts on the decorator")
    Assertion.eq(unit.tree.children[1].fields["decorators"], ("ok",), "healthy decorated function")


def JT_recovery_unclosed_bracket() -> None:
    """
        An unclosed bracket does not hide what follows: a statement keyword at column 0 starts a chunk, and inside the
        broken chunk the lines at column 0 are parsed alone.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("x = (1,\ny = 2\ndef f():\n    return 1\n")
    Assertion.eq(_top(unit), ["error", "assign", "function_definition"], "chunks")
    data: Any = analyse("table = {\n'a': 1,\n'b': 2,\n}\nz = 3\n")
    Assertion.eq((_top(data), data.errors), (["assign", "assign"], ()), "flush-left brackets of a healthy file")


def JT_recovery_indentation_error() -> None:
    """
        An `IndentationError` (from the tokenizer and the parser) gives an error node over its block; the next
        statements are parsed.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("if x:\n    a = 1\n  b = 2\nc = 3\n")
    Assertion.eq(_top(unit), ["error", "assign"], "chunks")
    Assertion.eq(sorted({issue.kind for issue in unit.errors}), ["syntax", "token"], "error kinds")
    Assertion("indent" in unit.errors[0].message, "message")


def JT_recovery_invalid_utf8() -> None:
    """
        Text decoded with `surrogateescape` cannot be parsed: only its chunk becomes an error node.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse(b"a = 1\nb = '\xff'\nc = 3\n")
    Assertion(unit.source.decode_error, "decode error")
    Assertion.eq(_top(unit), ["assign", "error", "assign"], "chunks")


def JT_recovery_target_version() -> None:
    """
        The tree follows the target version of the hints: a `match` statement is a syntax error for 3.9.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "match x:\n    case 1:\n        pass\ny = 2\n"
    Assertion.eq((_top(analyse(text)), analyse(text).errors), (["match", "assign"], ()), "running interpreter")
    old: Any = analyse(text, hints={"target_version": (3, 9)})
    Assertion.eq((_top(old), old.target), (["error", "assign"], (3, 9)), "target 3.9")
    Assertion("3.10" in old.errors[0].message, "message names the version")


def JT_recovery_errors_positions() -> None:
    """
        `unit.errors` are sorted by position and carry valid lines and columns.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("x = 1\ny = )\nz = 2\nw = (\n")
    Assertion.eq([(issue.kind, issue.line) for issue in unit.errors], [("syntax", 2), ("token", 4), ("syntax", 4)], "errors")
    for issue in unit.errors:
        Assertion(1 <= issue.column <= len(unit.source.lines[issue.line - 1].text) + 1, f"column of {issue}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the error tolerance (plan 23, section 4.3): fallback lexer, chunked parse, error nodes, unit.errors.
JTT_PYTHON_UNITS_Recovery: JarTest = JarTest()
JTT_PYTHON_UNITS_Recovery.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Recovery.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Recovery))
