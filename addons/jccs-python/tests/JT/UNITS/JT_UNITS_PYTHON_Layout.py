from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_python.primitives import PRIMITIVES
from jccs_python.primitives.layout import (BlankLines, Comments, Continuation, FileLayout, Indentation, LineLength, Quotes, Spacing, TrailingCommas,
                                           expand_indent, mute_string, reindent_edits)

from ..helpers import analyse, suite_exit_code


def _layout(text: str) -> FileLayout:
    """
        Layout of a Python text.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        FileLayout
            The layout (tokens with their docstring flags).
    """
    return FileLayout(text, analyse(text).tokens)


def _found(primitive: Any, text: str, **parameters: Any) -> list[str]:
    """
        `line:column` of every issue of a primitive on a text.

        Parameters
        ----------
        primitive : Any
            Primitive instance.
        text : str
            Python text.
        **parameters : Any
            Check parameters (defaults completed).

        Returns
        ----------
        list[str]
            The positions, in order.
    """
    return [f"{issue.line}:{issue.column}" for issue in primitive.issues(_layout(text), parameters)]


def _fixed(primitive: Any, text: str, **parameters: Any) -> str:
    """
        Text after applying the edits of every issue of a primitive (non-overlapping edits only).

        Parameters
        ----------
        primitive : Any
            Primitive instance.
        text : str
            Python text.
        **parameters : Any
            Check parameters.

        Returns
        ----------
        str
            The fixed text.
    """
    edits: list[Any] = sorted({edit for issue in primitive.issues(_layout(text), parameters) for edit in issue.edits}, key=lambda edit: -edit.start)
    for edit in edits:
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def JT_layout_primitives_declared() -> None:
    """
        The layout family registers its eight primitives for the `python` language, on tokens, each with an `aspect`
        or its own parameters.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [primitive.kind for primitive in PRIMITIVES]
    for kind in ("indentation", "continuation", "line_length", "spacing", "blank_lines", "comments", "quotes", "trailing_commas"):
        Assertion(kind in kinds, f"{kind} registered")
    for primitive in (Indentation(), Continuation(), LineLength(), Spacing(), BlankLines(), Comments(), Quotes(), TrailingCommas()):
        Assertion.eq(primitive.languages, ("python",), f"{primitive.kind} language")
        Assertion.eq(primitive.layer.name, "TOKENS", f"{primitive.kind} layer")


def JT_layout_helpers() -> None:
    """
        Tab expansion, string muting and logical lines follow pycodestyle.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(expand_indent("\t  x"), 10, "tab to 8, then spaces")
    Assertion.eq(expand_indent("   x"), 3, "spaces")
    Assertion.eq(mute_string("'abc'"), "'xxx'", "muted")
    Assertion.eq(mute_string('"""a"""'), '"""x"""', "muted triple")
    Assertion.eq(mute_string("'open"), "'open", "unterminated left alone")
    lines = _layout("x = (1,\n     2)  # c\n\n# alone\ny = 'a  b'\n").logical
    Assertion.eq([line.text for line in lines], ["x = (1, 2)", "", "y = 'xxxx'"], "logical texts")
    Assertion.eq([line.blank_lines for line in lines], [0, 1, 0], "blank lines before")


def JT_layout_indentation() -> None:
    """
        Indentation aspects: tabs, mixed, multiple, comment levels, over-indented blocks.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Indentation = Indentation()
    Assertion.eq(_found(primitive, "if x:\n\ty = 1\n", aspect="tabs"), ["2:1"], "tabs")
    Assertion.eq(_found(primitive, "if x:\n    y = 1\n", aspect="tabs"), [], "spaces only")
    Assertion.eq(_found(primitive, "if x:\n    y = 1\nif z:\n\tw = 2\n", aspect="mixed"), ["4:1"], "mixed with the first indented line")
    Assertion.eq(_found(primitive, "if x:\n  y = 1\n", aspect="multiple"), ["2:3"], "multiple of 4")
    Assertion.eq(_found(primitive, "if x:\n  y = 1\n", aspect="multiple", indent_size=2), [], "indent_size 2")
    Assertion.eq(_found(primitive, "if x:\n   # c\n    y = 1\n", aspect="comment_multiple"), ["2:4"], "comment multiple")
    Assertion.eq(_found(primitive, "for a in b:\n# c\n    pass\n", aspect="comment_expected"), ["2:1"], "comment expected")
    Assertion.eq(_found(primitive, "a = 1\n    # c\nb = 2\n", aspect="comment_unexpected"), ["2:5"], "comment unexpected")
    Assertion.eq(_found(primitive, "if x:\n        y = 1\n", aspect="over_indented"), ["2:9"], "over-indented")
    Assertion.eq(_found(primitive, "if x:\n\t\ty = 1\n", aspect="over_indented"), ["2:3"], "over-indented with tabs (8 per tab)")
    Assertion.eq(_found(primitive, "s = '''\n\ttext\n'''\n", aspect="tabs"), ["2:1"], "tabs inside a string are reported like pycodestyle")


def JT_layout_reindent() -> None:
    """
        The reindentation keeps the blocks Python reads, moves continuation lines and comments with them, and leaves
        strings alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if x:\n\ty = (1,\n\t     2)\n\t# c\n\ts = '''\n\tkept'''\n"
    layout: FileLayout = _layout(text)
    for edit in sorted(reindent_edits(layout, 4), key=lambda edit: -edit.start):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    Assertion.eq(text, "if x:\n    y = (1,\n         2)\n    # c\n    s = '''\n\tkept'''\n", "reindented")
    Assertion.eq(reindent_edits(_layout(text), 4), (), "idempotent")


def JT_layout_continuation() -> None:
    """
        Continuation aspects follow pycodestyle (E122, E124, E125, E127, E128, E131, E502, W504) and Google 3.2 and
        3.4 (backslashes, aligned or hanging).

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Continuation = Continuation()
    Assertion.eq(_found(primitive, "rv = dict(\na=1)\n", aspect="missing"), ["2:1"], "E122")
    Assertion.eq(_found(primitive, "foo = f(a,\n          b)\n", aspect="over_visual"), ["2:11"], "E127")
    Assertion.eq(_found(primitive, "foo = f(a,\n    b)\n", aspect="under_visual"), ["2:5"], "E128")
    Assertion.eq(_found(primitive, "values = (\n    42,\n  24)\n", aspect="unaligned_hanging"), ["3:3"], "E131")
    Assertion.eq(_found(primitive, "def f(\n    a):\n    pass\n", aspect="same_as_next"), ["2:5"], "E125")
    Assertion.eq(_found(primitive, "x = f(a,\n      b,\n)\n", aspect="closing_bracket"), ["3:1"], "E124")
    Assertion.eq(_found(primitive, "x = [1, \\\n     2]\n", aspect="redundant_backslash"), ["1:9"], "E502")
    Assertion.eq(_found(primitive, "x = (a +\n     b)\n", aspect="break_after_operator"), ["1:8"], "W504")
    Assertion.eq(_found(primitive, "x = (a\n     + b)\n", aspect="break_after_operator"), [], "break before is fine")
    Assertion.eq(_found(primitive, "x = 1 + \\\n    2\n", aspect="backslash"), ["1:9"], "backslash")
    Assertion.eq(_found(primitive, "with a() as x, \\\n     b() as y, \\\n     c() as z:\n    pass\n", aspect="backslash"), [], "with of three managers")
    Assertion.eq(_found(primitive, "with a() as x, \\\n     b() as y:\n    pass\n", aspect="backslash", with_backslash_min=2), [], "with_backslash_min")
    Assertion.eq(_found(primitive, "foo = f(\n  a)\n", aspect="aligned_or_hanging"), ["2:3"], "2-space hanging indent")
    Assertion.eq(_fixed(primitive, "foo = f(a,\n    b)\n", aspect="under_visual"), "foo = f(a,\n        b)\n", "aligned by the fix")
    Assertion.eq(_fixed(primitive, "x = [1, \\\n     2]\n", aspect="redundant_backslash"), "x = [1,\n     2]\n", "backslash removed")


def JT_layout_line_length() -> None:
    """
        Code lines with the pycodestyle exemptions, doc lines (W505), and the Google exemptions.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: LineLength = LineLength()
    long_line: str = "x = '" + "a" * 80 + "'\n"
    Assertion.eq(_found(primitive, long_line), ["1:80"], "default 79")
    Assertion.eq(_found(primitive, long_line, max=99), [], "max 99")
    url: str = "# https://example.com/" + "a" * 80 + "\n"
    Assertion.eq(_found(primitive, url), ["1:80"], "url without exemption")
    Assertion.eq(_found(primitive, url, exempt=("url_comment",)), [], "url_comment")
    shebang: str = "#!/usr/bin/env " + "p" * 80 + "\n"
    Assertion.eq(_found(primitive, shebang, exempt=("shebang",)), [], "shebang")
    doc: str = "def f():\n    \"\"\"" + "word " * 15 + "\"\"\"\n    # " + "word " * 15 + "\n    x = 1  # " + "word " * 15 + "\n"
    Assertion.eq(_found(primitive, doc, max=72, scope="doc"), ["2:73", "3:73"], "doc lines, inline comments skipped")
    google: str = ("import " + "a" * 80 + "\n# see /path/" + "b" * 80 + "\n" + "URL = 'http://" + "c" * 80 + "'\n"
                   + "x = 1  # pylint: disable=" + "d" * 80 + "\n" + "y = f('" + "e" * 80 + "')\n")
    Assertion.eq(_found(primitive, google, max=80, exempt=("import", "url_or_path_comment", "long_string", "pylint_comment")), ["5:81"], "Google exemptions")


def JT_layout_spacing() -> None:
    """
        Spacing aspects: pycodestyle E201, E202, E203 (slices exempt), E211, E221 to E225, E251, E252, and the PEP 8
        and Google statements without a tool code.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Spacing = Spacing()
    Assertion.eq(_found(primitive, "spam( ham[1 ])\n", aspect="inside_brackets"), ["1:6", "1:12"], "brackets both sides")
    Assertion.eq(_found(primitive, "spam( ham[1 ])\n", aspect="inside_brackets", side="after"), ["1:6"], "after opening only")
    Assertion.eq(_found(primitive, "foo = (0, )\n", aspect="inside_brackets"), [], "after a trailing comma")
    Assertion.eq(_found(primitive, "x , y = 1 , 2\nz = ham[1 : 2]\n", aspect="before_punctuation"), ["1:2", "1:10"], "punctuation, slice exempt")
    Assertion.eq(_found(primitive, "f'{x :>4}'\n", aspect="before_punctuation"), [], "f-string format colon exempt")
    Assertion.eq(_found(primitive, "print(x,y)\nt = (1,)\nh = x[1:2]\n", aspect="after_punctuation"), ["1:8"], "after punctuation")
    Assertion.eq(_found(primitive, "spam (1)\nclass A (B):\n    pass\n", aspect="before_call_paren"), ["1:5"], "call paren, class bases exempt")
    Assertion.eq(_found(primitive, "i=i+1\nx = -1\nf(*args, **kw)\n", aspect="around_operator"), ["1:2"], "E225, unary operators fine")
    Assertion.eq(_found(primitive, "x  = 1\ny =  2\n", aspect="multiple_around_operator"), ["1:2", "2:4"], "E221, E222")
    Assertion.eq(_found(primitive, "x  = 1\ny =  2\n", aspect="multiple_around_operator", side="after"), ["2:4"], "E222 only")
    Assertion.eq(_found(primitive, "a = 1\nbb  = 2\n", aspect="multiple_around_operator", allow_alignment=True), ["2:3"], "not aligned")
    Assertion.eq(_found(primitive, "a   = 1\nbb  = 2\n", aspect="multiple_around_operator", allow_alignment=True), [], "aligned accepted")
    Assertion.eq(_found(primitive, "a = 4\t+ 5\n", aspect="tab_around_operator"), ["1:6"], "tab")
    Assertion.eq(_found(primitive, "x = a +  b\ny = a+b\n", aspect="operator_symmetry"), ["1:7"], "symmetry")
    Assertion.eq(_found(primitive, "if a in(b) and  c:\n    pass\nfor x in y:\n    pass\n", aspect="operator_keywords"), ["1:6", "1:12"], "keywords")
    Assertion.eq(_found(primitive, "f(a = 1)\ndef g(b: int=1):\n    pass\n", aspect="keyword_equals"), ["1:4", "1:6"], "E251")
    Assertion.eq(_found(primitive, "f(a = 1)\ndef g(b: int=1):\n    pass\n", aspect="annotated_equals"), ["2:13", "2:14"], "E252")
    Assertion.eq(_found(primitive, "x:int = 1\nif y: z = lambda a:a\n", aspect="annotation_colon"), ["1:2"], "annotation colon, lambda and block colons skipped")
    Assertion.eq(_found(primitive, "def f()->int:\n    pass\n", aspect="return_arrow"), ["1:8"], "return arrow")
    Assertion.eq(_found(primitive, "a[1: 2]\na[x + 1:y]\na[1:2]\na[lo + 1 : hi]\na[: 2]\n", aspect="slice_colon"), ["1:4", "2:8"], "slice colon")
    Assertion.eq(_fixed(primitive, "i=i+1\n", aspect="around_operator"), "i = i+1\n", "both sides of a needed operator")
    Assertion.eq(_fixed(primitive, "spam( ham[1 ])\n", aspect="inside_brackets"), "spam(ham[1])\n", "brackets fixed")


def JT_layout_blank_lines() -> None:
    """
        Blank line aspects: pycodestyle E301, E302, E303, E305 (with one-liners, decorators, comments) and Google 3.5
        (no blank line after a def line).

        Returns
        ----------
        None
            Nothing.
    """
    primitive: BlankLines = BlankLines()
    Assertion.eq(_found(primitive, "x = 1\n\ndef f():\n    pass\n", aspect="top_level"), ["3:1"], "E302")
    Assertion.eq(_found(primitive, "x = 1\n\n\n@dec\ndef f():\n    pass\n", aspect="top_level"), [], "decorated")
    Assertion.eq(_found(primitive, "def a(): pass\ndef b(): pass\n", aspect="top_level"), [], "one-liners")
    Assertion.eq(_found(primitive, "x = 1\n\n\n# about f\ndef f():\n    pass\n", aspect="top_level"), [], "comment before")
    Assertion.eq(_found(primitive, "def f():\n    pass\nx = 1\n", aspect="after_top_level"), ["3:1"], "E305")
    Assertion.eq(_found(primitive, "class A:\n    x = 1\n    def m(self):\n        pass\n", aspect="method", count=1), ["3:5"], "E301")
    Assertion.eq(_found(primitive, "class A:\n    \"\"\"Doc.\"\"\"\n    def m(self):\n        pass\n", aspect="method", count=1), [], "after a docstring")
    Assertion.eq(_found(primitive, "x = 1\n\n\n\ny = 2\n", aspect="consecutive"), ["5:1"], "E303 top level")
    Assertion.eq(_found(primitive, "def f():\n    x = 1\n\n\n    y = 2\n", aspect="consecutive"), ["5:5"], "E303 nested")
    Assertion.eq(_found(primitive, "def f():\n\n    return 1\n", aspect="after_def_line"), ["2:1"], "after def line")
    Assertion.eq(_fixed(primitive, "x = 1\n\n# c\ndef f():\n    pass\n", aspect="top_level"), "x = 1\n\n\n# c\ndef f():\n    pass\n", "blank before the comment")
    Assertion.eq(_fixed(primitive, "x = 1\r\ndef f():\r\n    pass\r\n", aspect="top_level"), "x = 1\r\n\r\n\r\ndef f():\r\n    pass\r\n", "CRLF kept")



def JT_layout_blank_lines_overloads() -> None:
    """
        Consecutive `@overload` stubs with `...` bodies need no blank line between them (plan 37, HARDEN-24), at the top
        level (E302, Google L9) and in a class (E301, Google L10), with the body on the def line or on its own line;
        the field case of requests (`auth.py`, `utils.py`). The implementation after them, a stub with a real body and a
        definition after a plain function are still reported.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: BlankLines = BlankLines()
    top: str = ("from typing import overload\n\n\n@overload\ndef f(x: int) -> int: ...\n@overload\ndef f(\n    x: str,\n) -> str: ...\n"
                "@typing.overload\ndef f(x: bytes) -> bytes:\n    ...\n@overload\ndef f(x: None) -> None: ...\n")
    Assertion.eq(_found(primitive, top, aspect="top_level"), [], "top-level stubs")
    method: str = ("class A:\n    \"\"\"A.\"\"\"\n\n    @overload\n    def __init__(self, username: str, password: str) -> None: ...\n"
                   "    @overload\n    def __init__(self, username: bytes, password: bytes) -> None: ...\n\n    def __init__(self, username, password):\n"
                   "        self.username = username\n")
    Assertion.eq(_found(primitive, method, aspect="method", count=1), [], "requests auth.py methods")
    Assertion.eq(_found(primitive, method.replace("password: bytes) -> None: ...\n\n", "password: bytes) -> None: ...\n"), aspect="method", count=1),
                 ["8:5"], "implementation right after the stubs")
    Assertion.eq(_found(primitive, "@overload\ndef f(x: int) -> int:\n    return x\n@overload\ndef f(x: str) -> str: ...\n", aspect="top_level"), ["4:1"],
                 "previous overload has a body")
    Assertion.eq(_found(primitive, "def g(x):\n    return x\n@overload\ndef f(x: str) -> str: ...\n", aspect="top_level"), ["3:1"], "after a plain function")
    Assertion.eq(_found(primitive, "@overload\ndef f(x: int) -> int: ...\n@cache\ndef f(x: str) -> str:\n    return x\n", aspect="top_level"), ["3:1"], "not an overload")


def JT_layout_comments() -> None:
    """
        Comment aspects: pycodestyle E261, E262, E265, E266, PEP 8 sentences and the Google TODO format.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Comments = Comments()
    Assertion.eq(_found(primitive, "x = 1 # c\n", aspect="inline_gap"), ["1:6"], "E261")
    Assertion.eq(_found(primitive, "x = 1 # c\n", aspect="inline_gap", min_gap=1), [], "min_gap 1")
    Assertion.eq(_found(primitive, "x = 1  #c\ny = 2  #  c\nz = 3  # c\n", aspect="inline_start"), ["1:8", "2:8"], "E262")
    Assertion.eq(_found(primitive, "#!/usr/bin/env python3\n#c\n#: ok\n#\n", aspect="block_start"), ["2:1"], "E265, shebang and #: fine")
    Assertion.eq(_found(primitive, "## c\n##\n", aspect="block_hashes"), ["1:1"], "E266")
    Assertion.eq(_found(primitive, "total = 1\n# total is set.\n# continued line.\nx = 2\n# done here.\n", aspect="sentence_case"), ["5:1"], "sentences")
    Assertion.eq(_found(primitive, "# noqa: E501\n# type: ignore\n", aspect="sentence_case"), [], "pragmas skipped")
    Assertion.eq(_found(primitive, "x = 1  # jccs: ignore[PYPEP8-E501] -- generated\n# jccs ignore-next-line[PYPEP8-E501]\nx = 2  # pylint: disable=C0103\n"
                                    "# jccsx is lower\n", aspect="sentence_case"), ["4:1"], "JCCS directives skipped (HARDEN-16)")
    Assertion.eq(_found(primitive, "# TODO: b/1 - Do it.\n# TODO(me): Do it.\n# TODO do it\n# Todo: later\n", aspect="todo_format"), ["3:1", "4:1"], "TODO")
    Assertion.eq(_fixed(primitive, "x = 1  #c\n", aspect="inline_start"), "x = 1  # c\n", "space inserted")
    Assertion.eq(_fixed(primitive, "x = 1 # c\n", aspect="inline_gap"), "x = 1  # c\n", "gap widened")


def JT_layout_quotes() -> None:
    """
        Quote aspects: consistency (with the escape exception), escaped quotes, triple double quotes.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Quotes = Quotes()
    Assertion.eq(_found(primitive, "a = 'x'\nb = 'y'\nc = \"z\"\nd = \"it's\"\n", aspect="consistent"), ["3:5"], "majority single")
    Assertion.eq(_found(primitive, "a = 'x'\n", aspect="consistent", prefer="double"), ["1:5"], "prefer double")
    Assertion.eq(_found(primitive, "a = 'it\\'s'\nb = r'\\''\nc = 'say \\'\"\\''\n", aspect="avoid_escape"), ["1:5"], "escaped quote")
    Assertion.eq(_found(primitive, "a = '''x'''\n", aspect="triple_double", prefer="double"), ["1:5"], "triple single")
    Assertion.eq(_found(primitive, "a = '''x'''\nb = 'y'\n", aspect="triple_double", prefer="consistent"), [], "Google: allowed with single quotes")
    Assertion.eq(_found(primitive, "def f():\n    '''Doc.'''\nb = 'y'\n", aspect="triple_double", prefer="consistent"), ["2:5"], "Google: never for a docstring")
    Assertion.eq(_fixed(primitive, "a = r'''x\\n'''\n", aspect="triple_double", prefer="double"), "a = r\"\"\"x\\n\"\"\"\n", "prefix kept")
    Assertion.eq(_fixed(primitive, "a = '''say \"hi\"'''\n", aspect="triple_double", prefer="double"), "a = '''say \"hi\"'''\n", "no fix before a closing \"")


def JT_layout_trailing_commas() -> None:
    """
        Trailing comma aspects: one-element tuples, missing commas before a closing bracket on its own line, redundant
        commas on the closing line (needed ones kept).

        Returns
        ----------
        None
            Nothing.
    """
    primitive: TrailingCommas = TrailingCommas()
    Assertion.eq(_found(primitive, "a = 1,\nb = (1,)\nc, = d\nreturn_value = 1, 2\n", aspect="singleton_parens"), ["1:6"], "singleton")
    text: str = "x = [\n    1\n]\ny = f(\n    a\n)\nz = (\n    a\n)\nw = [\n    i for i in a\n]\n"
    Assertion.eq(_found(primitive, text, aspect="multiline_missing"), ["3:1", "6:1"], "missing, grouping and comprehension skipped")
    text = "a = [1, 2,]\nb = (1,)\nc = d[1,]\nf(x,)\n"
    Assertion.eq(_found(primitive, text, aspect="same_line_redundant"), ["1:10", "4:4"], "redundant, tuples kept")
    Assertion.eq(_fixed(primitive, "f(x, )\n", aspect="same_line_redundant"), "f(x)\n", "comma removed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.primitives.layout: every aspect of the layout and lexical primitives, their edits and helpers.
JTT_PYTHON_UNITS_Layout: JarTest = JarTest()
JTT_PYTHON_UNITS_Layout.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Layout.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Layout))
