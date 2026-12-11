import sys
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_python.constants import FLAG_DOCSTRING, TOKEN_KINDS, TRIVIA_KINDS
from jccs_python.tokens import FLAG_ERROR, FLAG_SOFT_KEYWORD, line_starts, tokenize_text

from ..helpers import analyse, corpus, source, suite_exit_code


def _kinds(text: str) -> list[tuple[str, str]]:
    """
        (kind, text) of every token of a text.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        list[tuple[str, str]]
            The pairs.
    """
    return [(token.kind, token.text) for token in tokenize_text(text)]


def JT_tokens_kinds() -> None:
    """
        Every `tokenize` type maps to its kind: keywords, identifiers, numbers, strings, punctuators, operators,
        comments, logical and non-logical line breaks, indentation, gaps.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_kinds("if x:  # c\n\n    y = a @ 2.5\n"),
                 [("keyword", "if"), ("whitespace", " "), ("identifier", "x"), ("punctuator", ":"), ("whitespace", "  "), ("comment", "# c"),
                  ("newline", "\n"), ("nl", "\n"), ("indent", "    "), ("identifier", "y"), ("whitespace", " "), ("operator", "="),
                  ("whitespace", " "), ("identifier", "a"), ("whitespace", " "), ("operator", "@"), ("whitespace", " "), ("number", "2.5"),
                  ("newline", "\n"), ("dedent", "")],
                 "kinds")
    Assertion.eq(TRIVIA_KINDS, frozenset({"whitespace", "comment", "nl", "continuation"}), "trivia kinds")
    Assertion(set(TRIVIA_KINDS) <= set(TOKEN_KINDS), "trivia kinds are token kinds")


def JT_tokens_punctuators_and_decorators() -> None:
    """
        Brackets, `,`, `;`, `:` and `.` are punctuators; `@` is a punctuator as a decorator and an operator as the
        matrix product; `->`, `:=` and `...` are operators.

        Returns
        ----------
        None
            Nothing.
    """
    tokens: list[tuple[str, str]] = _kinds("@dec\ndef f(a, b) -> int:\n    return (a @ b)[0].x; z = ...\n")
    Assertion.eq([kind for kind, text in tokens if text == "@"], ["punctuator", "operator"], "decorator then matrix product")
    Assertion.eq({text for kind, text in tokens if kind == "punctuator"}, {"@", "(", ")", ",", ":", "[", "]", ".", ";"}, "punctuators")
    Assertion.eq({text for kind, text in tokens if kind == "operator"}, {"->", "@", "=", "..."}, "operators")
    Assertion.eq([kind for kind, text in _kinds("if (n := 1):\n    pass\n") if text == ":="], ["operator"], "walrus")


def JT_tokens_soft_keywords() -> None:
    """
        Soft keywords stay identifiers with the flag `soft_keyword`; hard keywords have no flag.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize_text("match = 1\ntype X = int\nfor _ in x: pass\n")
    soft: list[str] = [token.text for token in tokens if FLAG_SOFT_KEYWORD in token.flags]
    Assertion.eq(soft, ["match", "type", "_"], "soft keywords")
    Assertion(all(token.kind == "identifier" for token in tokens if FLAG_SOFT_KEYWORD in token.flags), "soft keywords are identifiers")
    Assertion.eq([token.text for token in tokens if token.kind == "keyword"], ["for", "in", "pass"], "keywords")


def JT_tokens_fstring_text_from_source() -> None:
    """
        f-string parts keep every character: `tokenize` reports `a{` for the text `a{{`, the frontend slices the source.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "x = f'a{{b}}{c!r:>{w}}' rf'\\{{z}}' f'''{{\nq{{r\n}}{s}'''\n"
    tokens = tokenize_text(text)
    Assertion.eq("".join(token.text for token in tokens), text, "lossless")
    parts: list[str] = [token.text for token in tokens if token.kind == "fstring_middle"]
    brace: int = next(token.offset for token in tokens if token.kind == "punctuator" and token.text == "{")
    Assertion.eq("".join(token.text for token in tokens if token.kind == "fstring_middle" and token.offset < brace), "a{{b}}", "escaped braces of the first f-string")
    Assertion("\\{{z}}" in "".join(parts), "raw f-string part")
    Assertion("{{\nq{{r\n}}" in "".join(parts), "multi-line f-string part")
    Assertion.eq([token.text for token in tokens if token.kind == "fstring_start"], ["f'", "rf'", "f'''"], "starts")
    Assertion.eq([token.text for token in tokens if token.kind == "fstring_end"], ["'", "'", "'''"], "ends")
    nested: list[tuple[str, str]] = _kinds("f\"{'a' if x else f'{y}'}\"\n")
    Assertion.eq([kind for kind, _ in nested if kind.startswith("fstring") or kind == "string"],
                 ["fstring_start", "string", "fstring_start", "fstring_end", "fstring_end"], "nested quotes")


def JT_tokens_tstring() -> None:
    """
        t-strings (Python 3.14 and newer) give `tstring_*` tokens with the same slicing; on older interpreters the
        text stays lossless (an identifier and a string).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "y = t'{{a}}{b}'\n"
    tokens = tokenize_text(text)
    Assertion.eq("".join(token.text for token in tokens), text, "lossless")
    if sys.version_info >= (3, 14):
        Assertion.eq(sorted({token.kind for token in tokens if token.kind.startswith("tstring")}),
                     ["tstring_end", "tstring_middle", "tstring_start"], "t-string kinds")
        Assertion.eq("".join(token.text for token in tokens if token.kind == "tstring_middle"), "{{a}}", "t-string part")
    else:
        Assertion.eq([kind for kind, _ in _kinds(text)][4:6], ["identifier", "string"], "t prefix before 3.14")


def JT_tokens_line_breaks_and_form_feed() -> None:
    """
        CRLF, lone CR and form feeds keep their exact text; line break tokens end at the end of the line break.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([(kind, text) for kind, text in _kinds("a = 1\r\nb = 2\rc = 3\n") if kind in ("newline", "nl")],
                 [("newline", "\r\n"), ("newline", "\r"), ("newline", "\n")], "line breaks")
    Assertion.eq(_kinds("x = 1\n\x0cdef f(): pass\n")[6], ("whitespace", "\x0c"), "form feed")
    tokens = tokenize_text("x = 1")
    Assertion.eq((tokens[-1].kind, tokens[-1].text), ("newline", ""), "no final line break: empty newline token")
    Assertion.eq(_kinds("# only a comment"), [("comment", "# only a comment")], "comment without line break")


def JT_tokens_indentation() -> None:
    """
        `indent` spans the indentation of its line, `dedent` is empty; tabs and continuation lines are kept.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize_text("if a:\n\tif b:\n\t\tx = 1 + \\\n  2\ny = 3\n")
    Assertion.eq([token.text for token in tokens if token.kind == "indent"], ["\t", "\t\t"], "indents")
    Assertion.eq([(token.text, token.line) for token in tokens if token.kind == "dedent"], [("", 5), ("", 5)], "dedents")
    Assertion.eq([token.text for token in tokens if token.kind == "continuation"], ["\\\n"], "continuation")


def JT_tokens_comments_and_type_comments() -> None:
    """
        Comments, type comments included, are `comment` trivia tokens.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize_text("x = []  # type: list[int]\ndef f(a):  # type: (int) -> None\n    pass  # noqa\n")
    Assertion.eq([token.text for token in tokens if token.kind == "comment"], ["# type: list[int]", "# type: (int) -> None", "# noqa"], "comments")


def JT_tokens_positions() -> None:
    """
        Lines and columns follow `SourceFile` (code points, CR and CRLF line breaks); end positions are those of the
        last character.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "é = '''a\r\nbc'''\rx = 1\n"
    file = source(text)
    tokens = tokenize_text(text)
    for token in tokens:
        Assertion.eq(file.position(token.offset), (token.line, token.column), f"position of {token.text!r}")
    string = next(token for token in tokens if token.kind == "string")
    Assertion.eq((string.line, string.column, string.end_line, string.end_column), (1, 5, 2, 6), "multi-line string")
    Assertion.eq(line_starts(text), (0, 10, 16), "line starts")
    Assertion.eq(line_starts(""), (), "empty text")


def JT_tokens_lossless_corpus() -> None:
    """
        Every file of the corpus gives its text back, with offsets and positions of `SourceFile` and known kinds.

        Returns
        ----------
        None
            Nothing.
    """
    for name, raw in corpus().items():
        unit: Any = analyse(raw, name)
        text: str = unit.source.text
        Assertion.eq("".join(token.text for token in unit.tokens), text, f"{name}: lossless")
        Assertion(all(unit.source.position(token.offset) == (token.line, token.column) for token in unit.tokens), f"{name}: positions")
        Assertion(all(token.kind in TOKEN_KINDS for token in unit.tokens), f"{name}: kinds")
        Assertion.eq([token.index for token in unit.tokens], list(range(len(unit.tokens))), f"{name}: indexes")
        Assertion.eq(unit.errors, (), f"{name}: no error")


def JT_tokens_docstring_flag() -> None:
    """
        The string tokens of module, class and function docstrings carry the flag `docstring`; other strings do not.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("'''Module.'''\nx = 'no'\nclass A:\n    'Class.' 'more'\n    def f(self):\n        \"\"\"Function.\"\"\"\n        return 'no'\n")
    Assertion.eq([token.text for token in unit.tokens if FLAG_DOCSTRING in token.flags], ["'''Module.'''", "'Class.'", "'more'", '"""Function."""'], "docstrings")
    Assertion.eq([token.text for token in analyse("x = 1\n'''Not a docstring.'''\n").tokens if token.flags], [], "late string")


def JT_tokens_error_flag() -> None:
    """
        After a tokenizer error, the fallback lexer takes over from the line of the error; its first token that is not
        whitespace carries the flag `error`, and the stream stays lossless.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "a = 1\nb = 'open\nc = [2,\n"
    tokens = tokenize_text(text)
    Assertion.eq("".join(token.text for token in tokens), text, "lossless")
    Assertion.eq([(token.text, token.line) for token in tokens if FLAG_ERROR in token.flags], [("b", 2)], "error flag")
    Assertion.eq([(token.kind, token.text) for token in tokens if token.line == 3 and token.kind != "whitespace"],
                 [("identifier", "c"), ("operator", "="), ("punctuator", "["), ("number", "2"), ("punctuator", ","), ("nl", "\n")], "fallback kinds")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.tokens: kinds, flags, losslessness, positions, every tokenize quirk of plan 23, section 4.2.
JTT_PYTHON_UNITS_Tokens: JarTest = JarTest()
JTT_PYTHON_UNITS_Tokens.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Tokens.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Tokens))
