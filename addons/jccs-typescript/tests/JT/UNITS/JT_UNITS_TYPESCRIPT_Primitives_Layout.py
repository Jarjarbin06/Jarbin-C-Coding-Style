from collections.abc import Callable, Mapping
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.primitives import Layer
from jccs_typescript.primitives import layout
from jccs_typescript.primitives.layout import (
    ArrowParens, BlankLines, BracePlacement, Characters, FileStructure, Indentation, Issue, NumberLiterals, Quotes, Semicolons, Spacing,
    StringEscapes,
)

from ..helpers import analyse, source, suite_exit_code


# Issue function of a primitive: `(unit, parameters) -> list[Issue]`.
IssueFunction = Callable[[Any, Mapping[str, Any]], list[Issue]]


def _issues(function: IssueFunction, primitive: Any, text: str, path: str = "sample.ts", **parameters: Any) -> list[Issue]:
    """
        Issues of a primitive on a text, with the defaults of the primitive for the parameters not given.

        Parameters
        ----------
        function : IssueFunction
            Issue function of the primitive.
        primitive : Any
            The primitive class (its parameter specs).
        text : str
            The text.
        path : str
            Relative path (its suffix gives the kind).
        **parameters : Any
            Parameters of the check.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    return function(analyse(text, path), layout.merged(primitive.parameters, parameters))


def _where(issues: list[Issue]) -> list[tuple[int, int, str]]:
    """
        (line, column, value) of issues.

        Parameters
        ----------
        issues : list[Issue]
            The issues.

        Returns
        ----------
        list[tuple[int, int, str]]
            The triples.
    """
    return [(issue.line, issue.column, issue.value) for issue in issues]


def _defaults(primitive: Any) -> dict[str, Any]:
    """
        Default values of the parameters of a primitive.

        Parameters
        ----------
        primitive : Any
            The primitive class.

        Returns
        ----------
        dict[str, Any]
            Defaults by name.
    """
    return {spec.name: spec.default for spec in primitive.parameters}


# ---------------------------------------------------------------------------
# Declarations
# ---------------------------------------------------------------------------

def JT_family_declarations() -> None:
    """
        Every primitive of the family is a `typescript` primitive with the layer and the defaults of plan 27, section
        7.2.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [primitive.kind for primitive in layout.PRIMITIVES]
    Assertion.eq(kinds, ["characters", "string_escapes", "quotes", "number_literals", "indentation", "brace_placement", "spacing", "blank_lines",
                         "semicolons", "file_structure", "arrow_parens"], "kinds in plan order")
    Assertion.eq({primitive.languages for primitive in layout.PRIMITIVES}, {("typescript",)}, "languages")
    Assertion.eq(Characters.layer, Layer.TEXT, "characters reads the text")
    Assertion.eq((StringEscapes.layer, Quotes.layer, NumberLiterals.layer), (Layer.TOKENS, Layer.TOKENS, Layer.TOKENS), "token primitives")
    Assertion.eq(_defaults(Quotes), {"style": "single", "avoid_escape": True, "skip_jsx_attributes": True}, "quotes defaults")
    Assertion.eq(_defaults(Indentation), {"width": "4", "use_tabs": False, "lines": "statements"}, "indentation defaults")
    Assertion.eq(_defaults(BracePlacement)["open"], "same_line", "brace default")
    Assertion.eq(_defaults(BracePlacement)["else"], "any", "else default")
    Assertion.eq(set(_defaults(Spacing).values()), {"ignore"}, "spacing checks nothing by default")
    Assertion.eq(_defaults(BlankLines)["max_consecutive_in_functions"], 0, "consecutive blank lines off by default")
    Assertion.eq(set(_defaults(Semicolons).values()), {"ignore"}, "semicolons check nothing by default")
    Assertion.eq(_defaults(FileStructure)["order"], ("license", "fileoverview", "imports", "code"), "file order")
    Assertion.eq(_defaults(ArrowParens)["single_parameter"], "as_needed", "arrow default")


def JT_indentation_refusals() -> None:
    """
        `width` must be `auto` or a number of spaces from 1 to 16.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Indentation = Indentation()
    refused: list[str] = []
    for width in ("0", "17", "two", "-4", "4.5"):
        try:
            primitive.validate({"width": width}, None)
        except ValueError:
            refused.append(width)
    Assertion.eq(refused, ["0", "17", "two", "-4", "4.5"], "refused widths")
    for width in ("auto", "2", "4", "16"):
        primitive.validate({"width": width}, None)


# ---------------------------------------------------------------------------
# typescript:characters
# ---------------------------------------------------------------------------

def JT_characters_encoding() -> None:
    """
        `encoding` reports the first invalid UTF-8 byte of a file; a valid file and a byte order mark are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    parameters: dict[str, Any] = layout.merged(Characters.parameters, {"check": ("encoding",)})
    found: list[Issue] = layout.character_issues(source(b"let a = 1;\nlet b = 'caf\xe9' + '\xff';\n"), parameters)
    Assertion.eq(_where(found), [(2, 13, "encoding")], "first invalid byte")
    Assertion.eq(found[0].data["character"], "byte 0xE9", "byte shown")
    Assertion.eq(layout.character_issues(source("let a = 'café';\n".encode()), parameters), [], "valid UTF-8")
    Assertion.eq(layout.character_issues(source(b"\xef\xbb\xbflet a = 1;\n"), parameters), [], "byte order mark")


def JT_characters_whitespace() -> None:
    """
        `whitespace` reports the first whitespace character other than the space of each line, in code, comments,
        strings and templates; `allowed_whitespace` allows more characters.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a =\t1;\t// x\n// \u00a0nbsp\nlet s = '\u3000';\nlet t = `\v`;\nlet ok = 1;\r\n"
    parameters: dict[str, Any] = layout.merged(Characters.parameters, {"check": ("whitespace",)})
    found: list[Issue] = layout.character_issues(source(text), parameters)
    Assertion.eq(_where(found), [(1, 8, "whitespace"), (2, 4, "whitespace"), (3, 10, "whitespace"), (4, 10, "whitespace")], "one per line")
    Assertion.eq([issue.data["character"] for issue in found], ["tab (U+0009)", "no break space (U+00A0)", "unicode space (U+3000)", "vertical tab (U+000B)"], "names")
    allowed: dict[str, Any] = layout.merged(Characters.parameters, {"check": ("whitespace",), "allowed_whitespace": ("space", "tab")})
    Assertion.eq([issue.line for issue in layout.character_issues(source(text), allowed)], [2, 3, 4], "tab allowed")
    Assertion.eq(layout.character_issues(source(text), layout.merged(Characters.parameters, {})), [], "default checks the encoding only")


# ---------------------------------------------------------------------------
# typescript:string_escapes
# ---------------------------------------------------------------------------

def JT_escapes_special() -> None:
    """
        `special`: hexadecimal and unicode escapes of characters that have a special escape, in strings and templates;
        the raw text of tagged templates is not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = '\\x0a\\u000D\\u{9}\\x27';\nlet t = `\\x5c${a}\\u0022`;\nlet r = String.raw`\\x0a`;\nlet ok = '\\n\\x41';\n"
    found: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, text)
    Assertion.eq(_where(found), [(1, 10, "special"), (1, 14, "special"), (1, 20, "special"), (1, 25, "special"), (2, 10, "special"), (2, 18, "special")],
                 "positions")
    Assertion.eq([issue.data["expected"] for issue in found], ["\\n", "\\r", "\\t", "\\'", "\\\\", '\\"'], "expected escapes")
    Assertion.eq(found[0].edits, ((9, 13, "\\n"),), "edit")


def JT_escapes_other_checks() -> None:
    """
        `legacy_octal`, `printable_non_ascii`, `non_printable_comment` (a comment on the line or the line above
        explains the escape) and `line_continuation`.

        Returns
        ----------
        None
            Nothing.
    """
    octal: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, "let a = '\\101\\0\\8';\n", check=("legacy_octal",))
    Assertion.eq(_where(octal), [(1, 10, "legacy_octal"), (1, 16, "legacy_octal")], "octal, \\0 allowed")
    text: str = "let a = '\\u221e\\u200b';\n// zero-width joiner\nlet b = '\\u200d';\nlet c = '\\xa0'; // nbsp\nlet d = '\\x01';\n"
    printable: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, text, check=("printable_non_ascii",))
    Assertion.eq(_where(printable), [(1, 10, "printable_non_ascii")], "printable")
    Assertion.eq(printable[0].data["expected"], "\u221e", "the character")
    hidden: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, text, check=("non_printable_comment",))
    Assertion.eq(_where(hidden), [(1, 16, "non_printable_comment")], "comment exemptions, ASCII controls not covered")
    continuation: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, "let a = 'x\\\ny';\nlet t = `x\\\ny`;\nlet r = String.raw`x\\\ny`;\n",
                                        check=("line_continuation",))
    Assertion.eq(_where(continuation), [(1, 11, "line_continuation"), (3, 11, "line_continuation"), (5, 21, "line_continuation")], "continuations")
    Assertion.eq(_issues(layout.string_escape_issues, StringEscapes, "let a = '\\101';\n"), [], "default checks special escapes only")


def JT_escapes_jsx_attributes() -> None:
    """
        JSX attribute strings have no escape sequences: a backslash there is text.

        Returns
        ----------
        None
            Nothing.
    """
    found: list[Issue] = _issues(layout.string_escape_issues, StringEscapes, "const v = <a title=\"\\x0a\\101\" />;\n", "a.tsx", check=layout.ESCAPE_CHECKS)
    Assertion.eq(found, [], "JSX attribute")


# ---------------------------------------------------------------------------
# typescript:quotes
# ---------------------------------------------------------------------------

def JT_quotes_single() -> None:
    """
        Google settings: double-quoted strings are reported, unless they hold a single quote; templates, JSX attribute
        strings and unterminated strings are not.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = \"x\";\nlet b = \"it's\";\nlet c = 'y';\nlet d = `z`;\ntype T = \"lit\";\nimport x from \"x\";\n"
    found: list[Issue] = _issues(layout.quote_issues, Quotes, text)
    Assertion.eq(_where(found), [(1, 9, "quote"), (5, 10, "quote"), (6, 15, "quote")], "reported")
    Assertion.eq(found[0].edits, ((8, 11, "'x'"),), "requote edit")
    jsx: list[Issue] = _issues(layout.quote_issues, Quotes, "const v = <a href=\"x\">{\"y\"}</a>;\n", "a.tsx")
    Assertion.eq(_where(jsx), [(1, 24, "quote")], "JSX attribute skipped, expression string reported")
    with_jsx: list[Issue] = _issues(layout.quote_issues, Quotes, "const v = <a href=\"x\" />;\n", "a.tsx", skip_jsx_attributes=False)
    Assertion.eq((_where(with_jsx), with_jsx[0].edits), ([(1, 19, "quote")], ((18, 21, "'x'"),)), "JSX attribute quotes swapped")
    holding: list[Issue] = _issues(layout.quote_issues, Quotes, "const v = <a title=\"it's\" />;\n", "a.tsx", skip_jsx_attributes=False, avoid_escape=False)
    Assertion.eq((_where(holding), holding[0].edits), ([(1, 20, "quote")], ()), "a JSX value that holds the wanted quote is reported without a fix")
    Assertion.eq(_issues(layout.quote_issues, Quotes, "let a = \"open\n"), [], "unterminated")


def JT_quotes_double() -> None:
    """
        Core settings (`style = double`, `avoid_escape = false`): every single-quoted string, re-escaped by the fix.

        Returns
        ----------
        None
            Nothing.
    """
    found: list[Issue] = _issues(layout.quote_issues, Quotes, "let a = 'say \"hi\"';\nlet b = \"ok\";\n", style="double", avoid_escape=False)
    Assertion.eq(_where(found), [(1, 9, "quote")], "reported")
    Assertion.eq(found[0].data["expected"], "double", "data")
    Assertion.eq(layout.requoted("'say \"hi\"'", '"'), '"say \\"hi\\""', "escape the new quote")
    Assertion.eq(layout.requoted("'it\\'s'", '"'), '"it\'s"', "unescape the old quote")
    Assertion.eq(layout.requoted("\"a\\\"b\\n\"", "'"), "'a\"b\\n'", "other escapes kept")
    Assertion.eq(layout.requoted("'\\\\'", '"'), '"\\\\"', "backslash kept")


# ---------------------------------------------------------------------------
# typescript:number_literals
# ---------------------------------------------------------------------------

def JT_number_literals() -> None:
    """
        `prefix_case` and `leading_zero`; `0`, `0.5`, `0e1`, `0n` and lower-case prefixes are fine (TS-27).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = [0X1F, 0O7, 0B1, 0XFFn, 017, 08, 09.5, 0, 0.5, 0e1, 0n, 0x1f, 0o7, 0b1, 10];\n"
    found: list[Issue] = _issues(layout.number_issues, NumberLiterals, text, check=layout.NUMBER_CHECKS)
    Assertion.eq([(issue.name, issue.value) for issue in found],
                 [("0X1F", "prefix_case"), ("0O7", "prefix_case"), ("0B1", "prefix_case"), ("0XFFn", "prefix_case"), ("017", "leading_zero"),
                  ("08", "leading_zero"), ("09.5", "leading_zero")], "reported")
    Assertion.eq(found[0].edits, ((10, 11, "x"),), "prefix edit")
    Assertion.eq([found[index].edits for index in (4, 5, 6)], [((32, 35, "0o17"),), ((37, 39, "8"),), ((41, 45, "9.5"),)], "leading zero edits")
    Assertion.eq(len(_issues(layout.number_issues, NumberLiterals, text)), 4, "default checks prefixes only")


# ---------------------------------------------------------------------------
# typescript:indentation
# ---------------------------------------------------------------------------

def JT_indentation_levels() -> None:
    """
        One step per block level for statements, members, `case` clauses and bodies without braces; continuation lines
        are not checked; a misplaced line is compared with the expected indentation of its owner.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = ("class A {\n    x = 1;\n    m(): void {\n        switch (this.x) {\n            case 1:\n                f(1,\n                  2);\n"
                 "            default: {\n                g();\n            }\n        }\n        if (a)\n            b();\n        else\n            c();\n"
                 "    }\n}\ninterface I {\n    a: string;\n}\nenum E {\n    A,\n}\ntype T = {\n    a: string;\n};\n")
    Assertion.eq(_issues(layout.indentation_issues, Indentation, good), [], "well indented")
    bad: str = "function f() {\n  if (a) {\n      b();\n  }\n  try {\n    c();\n  }\n  catch {\n  }\n}\n"
    found: list[Issue] = _issues(layout.indentation_issues, Indentation, bad)
    Assertion.eq(_where(found), [(2, 1, "indent"), (3, 1, "indent"), (4, 1, "indent"), (5, 1, "indent"), (6, 1, "indent"), (7, 1, "indent"),
                                 (8, 1, "indent"), (9, 1, "indent")], "relative to the expected owner")
    Assertion.eq(dict(found[1].data), {"expected": "8 spaces", "actual": "6 spaces"}, "data")
    Assertion.eq(dict(found[2].data), {"expected": "4 spaces", "actual": "2 spaces"}, "closing brace data")
    Assertion.eq(found[0].edits, ((15, 17, "    "),), "edit")


def JT_indentation_parameters() -> None:
    """
        `width` (a number or `auto`, measured per file) and `use_tabs`; a tab is reported when spaces are expected.

        Returns
        ----------
        None
            Nothing.
    """
    two: str = "function f() {\n  if (a) {\n    b();\n  }\n}\n"
    Assertion.eq(_issues(layout.indentation_issues, Indentation, two, width="2"), [], "width 2")
    Assertion.eq(_issues(layout.indentation_issues, Indentation, two, width="auto"), [], "auto measures 2")
    Assertion.eq(_where(_issues(layout.indentation_issues, Indentation, "function f() {\n  a();\n    b();\n}\n", width="auto")), [(3, 1, "indent")], "auto")
    tabs: str = "function f() {\n\tif (a) {\n\t\tb();\n\t}\n}\n"
    Assertion.eq(_issues(layout.indentation_issues, Indentation, tabs, use_tabs=True), [], "tabs")
    Assertion.eq(_where(_issues(layout.indentation_issues, Indentation, tabs)), [(2, 1, "indent"), (3, 1, "indent"), (4, 1, "indent")], "tabs with spaces expected")


def JT_indentation_closing_brackets() -> None:
    """
        A `}` or `]` that starts a line is indented like the line of its opening bracket: blocks, class, interface,
        enum, namespace and `switch` bodies, type, object and array literals; a closing bracket after code on its line,
        or on the line of its opening bracket, is not checked.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = ("namespace N {\n    export const o = {\n        a: [\n            1,\n        ],\n    };\n}\nfoo(() => {\n    bar();\n}).baz();\n"
                 "if (a) {\n    b();\n} else {\n    c();\n}\nconst x = cond\n    ? {\n        y: 1,\n    }\n    : null;\nconst z = {a: 1};\n"
                 "const w = [1,\n    2];\n")
    Assertion.eq(_issues(layout.indentation_issues, Indentation, good), [], "well indented")
    bad: str = ("class A {\n    m(): void {\n        if (a) {\n            b();\n    }\n      }\n  }\ninterface I {\n    a: string;\n  }\n"
                "enum E {\n    A,\n    }\nswitch (x) {\n    case 1:\n        break;\n  }\nconst o = {\n    a: [\n        1,\n    ],\n  };\n"
                "type T = {\n    a: string;\n    };\nnamespace N {\n }\n")
    found: list[Issue] = _issues(layout.indentation_issues, Indentation, bad)
    Assertion.eq(_where(found), [(5, 1, "indent"), (6, 1, "indent"), (7, 1, "indent"), (10, 1, "indent"), (13, 1, "indent"), (17, 1, "indent"),
                                 (22, 1, "indent"), (25, 1, "indent"), (27, 1, "indent")], "closing brackets")
    Assertion.eq([dict(issue.data)["expected"] for issue in found[:3]], ["8 spaces", "4 spaces", "none"], "like the opening line")
    nested: str = "function f() {\n  if (a) {\n  }\n}\n"
    Assertion.eq(_where(_issues(layout.indentation_issues, Indentation, nested)), [(2, 1, "indent"), (3, 1, "indent")], "after a misindented owner")


def JT_indentation_decorators_and_errors() -> None:
    """
        The line after the decorators of a member is checked too; lines in error nodes are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    decorated: str = "class A {\n    @Input()\n  name = '';\n}\n"
    Assertion.eq(_where(_issues(layout.indentation_issues, Indentation, decorated)), [(3, 1, "indent")], "decorated member")
    broken: str = "function f() {\n  let = = ;\n    g();\n}\n"
    found: list[Issue] = _issues(layout.indentation_issues, Indentation, broken)
    Assertion.eq(all(issue.line != 2 for issue in found), True, "error line skipped")


# ---------------------------------------------------------------------------
# typescript:brace_placement
# ---------------------------------------------------------------------------

def JT_brace_open() -> None:
    """
        `open = same_line` for functions, classes, interfaces, enums, namespaces, control statements and case blocks;
        object and type literals and standalone blocks are exempt; a comment between the header and the brace gives no
        fix; `targets` and `allow_hanging` narrow the check.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f()\n{\n}\nclass A\n{\n}\ninterface I\n{\n}\nenum E\n{\n}\nnamespace N\n{\n}\nif (a)\n{\n}\nswitch (a)\n{\n"
                 "    case 1:\n    {\n    }\n}\nconst o =\n{\n};\ntype T =\n{\n};\n{\n}\nif (b) // why\n{\n}\n")
    found: list[Issue] = _issues(layout.brace_placement_issues, BracePlacement, text)
    Assertion.eq([issue.line for issue in found], [2, 5, 8, 11, 14, 17, 20, 22, 34], "reported braces")
    Assertion.eq(found[0].edits, ((12, 13, " "),), "join edit")
    Assertion.eq(found[-1].edits, (), "no fix across a comment")
    only_functions: list[Issue] = _issues(layout.brace_placement_issues, BracePlacement, text, targets=("functions",))
    Assertion.eq([issue.line for issue in only_functions], [2], "targets")
    hanging: str = "function f(\n    a: number,\n)\n{\n}\n"
    Assertion.eq(_issues(layout.brace_placement_issues, BracePlacement, hanging, allow_hanging=True), [], "hanging allowed")
    Assertion.eq(len(_issues(layout.brace_placement_issues, BracePlacement, hanging)), 1, "hanging refused by default")
    Assertion.eq(_where(_issues(layout.brace_placement_issues, BracePlacement, "if (a) {\n}\n", open="next_line")), [(1, 8, "open_next_line")], "next_line")


def JT_brace_else() -> None:
    """
        `else = next_line` reports `} else`; `same_line` reports `else` on the line after `}`; `else` after a body
        without braces is not concerned.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if (a) {\n    b();\n} else {\n}\nif (c) d();\nelse e();\nif (f) {\n}\nelse {\n}\n"
    nextline: list[Issue] = _issues(layout.brace_placement_issues, BracePlacement, text, open="any", **{"else": "next_line"})
    Assertion.eq(_where(nextline), [(3, 3, "else_next_line")], "next_line")
    Assertion.eq(nextline[0].edits, ((19, 20, "\n"),), "edit keeps the indentation of '}'")
    sameline: list[Issue] = _issues(layout.brace_placement_issues, BracePlacement, text, open="any", **{"else": "same_line"})
    Assertion.eq(_where(sameline), [(9, 1, "else_same_line")], "same_line")


# ---------------------------------------------------------------------------
# typescript:spacing
# ---------------------------------------------------------------------------

def JT_spacing_parentheses() -> None:
    """
        `inside_parens = none`: spaces after `(` and before `)` on the same line; line breaks and a line comment after
        `(` are fine; empty parentheses with a space are reported once.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "f( a, b );\ng(\n    a,\n);\nh( // c\n    x);\nk( );\nconst t = `( ${ a } )`;\n"
    found: list[Issue] = _issues(layout.spacing_issues, Spacing, text, inside_parens="none")
    Assertion.eq(_where(found), [(1, 3, "inside_parens"), (1, 8, "inside_parens"), (7, 3, "inside_parens")], "reported")
    Assertion.eq(found[0].edits, ((2, 3, ""),), "edit")
    Assertion.eq(_issues(layout.spacing_issues, Spacing, "const v = <p>( a )</p>;\n", "a.tsx", inside_parens="none"), [], "JSX text")


def JT_spacing_separators() -> None:
    """
        `after_separators = one`: `,` and `:` of parameter and argument lists and `;` of `for` headers; array and
        object commas, the conditional `:`, trailing commas and empty `for` clauses are not concerned.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f(a:number,b?:string,  c = x ? y:z) {}\nf(1,2,);\nnew A(1,2);\nconst arr = [1,2];\nconst o = {a:1,b:2};\n"
                 "for (let i = 0,n = 1;i < n;i++) {}\nfor (;;) {}\nconst g = (p:number) => p;\n")
    found: list[Issue] = _issues(layout.spacing_issues, Spacing, text, after_separators="one")
    Assertion.eq(_where(found), [(1, 13, "after_separator"), (1, 20, "after_separator"), (1, 23, "after_separator"), (1, 30, "after_separator"),
                                 (2, 4, "after_separator"), (3, 8, "after_separator"), (6, 15, "after_separator"), (6, 21, "after_separator"),
                                 (6, 27, "after_separator"), (8, 13, "after_separator")], "reported")
    Assertion.eq(found[3].edits, ((30, 32, " "),), "two spaces become one")


def JT_spacing_spread_and_star() -> None:
    """
        `spread = attached` and `generator_star = keyword` (`function*` and `yield*`; generator methods have no keyword).

        Returns
        ----------
        None
            Nothing.
    """
    spread: list[Issue] = _issues(layout.spacing_issues, Spacing, "f(... a);\nfunction g(... r: T[]) {}\nconst [x, ... y] = z;\nf(...b);\n",
                                  spread="attached")
    Assertion.eq(_where(spread), [(1, 3, "spread"), (2, 12, "spread"), (3, 11, "spread")], "spread")
    text: str = "function *a() {}\nfunction* b() { yield *c; yield* d; }\nconst e = function * () {};\nclass K { *m() {} }\nasync function *f() {}\n"
    star: list[Issue] = _issues(layout.spacing_issues, Spacing, text, generator_star="keyword")
    Assertion.eq(_where(star), [(1, 10, "generator_star"), (2, 23, "generator_star"), (3, 20, "generator_star"), (5, 16, "generator_star")], "star")
    Assertion.eq(star[0].edits, ((8, 9, ""), (10, 10, " ")), "attach and keep a space before the name")
    Assertion.eq(star[2].edits, ((73, 74, ""),), "anonymous generator")


# ---------------------------------------------------------------------------
# typescript:blank_lines
# ---------------------------------------------------------------------------

def JT_blank_lines_sections() -> None:
    """
        `file_sections = one`: exactly one blank line between license, `@fileoverview`, imports and code; comments
        belong to the section after them; blank lines between imports are free.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = "/**\n * @license MIT\n */\n\n/** @fileoverview F. */\n\nimport {a} from './a';\n\nimport {b} from './b';\n\n// Code.\nconst c = a + b;\n"
    Assertion.eq(_issues(layout.blank_line_issues, BlankLines, good, file_sections="one"), [], "good")
    bad: str = "/* Copyright 2026 Example. */\n/** @fileoverview F. */\n\n\nimport {a} from './a';\n// Code.\nconst c = a;\n"
    found: list[Issue] = _issues(layout.blank_line_issues, BlankLines, bad, file_sections="one")
    Assertion.eq(_where(found), [(2, 1, "file_sections"), (5, 1, "file_sections"), (6, 1, "file_sections")], "bad")
    Assertion.eq(found[1].edits, ((53, 56, "\n\n"),), "edit")


def JT_blank_lines_class_members() -> None:
    """
        `between_methods` and `around_constructor`: one blank line around methods (with their comments and decorators)
        and the constructor; fields among themselves, lines next to the braces, overloads and one-line classes are free.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = ("class A {\n  a = 1;\n  b = 2;\n\n  constructor() {}\n\n  // Doc.\n  @D()\n  m(): void;\n  m(x?: number): void {}\n\n"
                 "  get n() { return 1; }\n}\nclass B { a() {} b() {} }\n")
    Assertion.eq(_issues(layout.blank_line_issues, BlankLines, good, between_methods="one", around_constructor="one"), [], "good")
    bad: str = "class A {\n  a = 1;\n  constructor() {}\n  /** Doc. */\n  m() {}\n\n\n  n = 2;\n}\n"
    Assertion.eq(_where(_issues(layout.blank_line_issues, BlankLines, bad, between_methods="one", around_constructor="one")),
                 [(3, 3, "class_members"), (4, 3, "class_members"), (8, 3, "class_members")], "bad")
    Assertion.eq(_where(_issues(layout.blank_line_issues, BlankLines, bad, around_constructor="one")), [(3, 3, "class_members"), (4, 3, "class_members")],
                 "constructor only")
    ambient: str = ("declare class E {\n  on(): this;\n  off(): this;\n  static max: number;\n}\nabstract class F {\n  abstract a(): void;\n  abstract b(): void;\n"
                    "  x = 1;\n  m(a: string): void;\n  m(a: unknown): void {}\n}\n")
    Assertion.eq(_where(_issues(layout.blank_line_issues, BlankLines, ambient, between_methods="one", around_constructor="one")), [(10, 3, "class_members")],
                 "bodiless signatures are not methods, an overload group with an implementation is")


def JT_blank_lines_functions_and_decorators() -> None:
    """
        `function_edges = forbid`, `max_consecutive_in_functions` (nested bodies once, blank lines outside functions
        and inside templates are free) and `after_decorator = forbid` (comments between included).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "\n\n\nfunction f() {\n\n  const g = () => {\n\n    a();\n  };\n\n\n  const t = `\n\n\n`;\n\n}\nconst h = function () {};\n"
    found: list[Issue] = _issues(layout.blank_line_issues, BlankLines, text, function_edges="forbid", max_consecutive_in_functions=1)
    Assertion.eq(_where(found), [(5, 1, "function_start"), (7, 1, "function_start"), (10, 1, "consecutive"), (16, 1, "function_end")], "functions")
    Assertion.eq(_where(_issues(layout.blank_line_issues, BlankLines, text, max_consecutive_in_functions=1)), [(10, 1, "consecutive")], "consecutive only")
    decorated: str = "@A()\n\n// note\n\n@B()\nclass K {\n  @C()\n  x = 1;\n}\n"
    Assertion.eq(_where(_issues(layout.blank_line_issues, BlankLines, decorated, after_decorator="forbid")),
                 [(2, 1, "after_decorator"), (4, 1, "after_decorator")], "decorators")


# ---------------------------------------------------------------------------
# typescript:semicolons
# ---------------------------------------------------------------------------

def JT_semicolons_asi() -> None:
    """
        `asi = forbid`: statements, imports, exports, type aliases and `do ... while` ended by automatic semicolon
        insertion, at the insertion point; class, interface and type-literal members are not statements.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("import x from 'x'\nexport {x}\ntype T = {a: string}\nlet a = 1 // c\ndo a++; while (a < 3)\nfunction f() { return 1 }\n"
                 "class C {\n  p = 1\n}\ninterface I {\n  a: string\n}\nthrow a")
    found: list[Issue] = _issues(layout.semicolon_issues, Semicolons, text, asi="forbid")
    Assertion.eq(_where(found), [(1, 18, "asi"), (2, 11, "asi"), (3, 21, "asi"), (4, 10, "asi"), (5, 22, "asi"), (6, 24, "asi"), (13, 8, "asi")], "reported")
    Assertion.eq(found[0].edits, ((17, 17, ";"),), "insertion")
    Assertion.eq(_issues(layout.semicolon_issues, Semicolons, "let a = b\n(c)\n", asi="forbid")[0].line, 2, "a call over two lines is one statement")


def JT_semicolons_classes() -> None:
    """
        `after_class_declaration`, `after_class_expression_statement` and `between_methods`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A {\n  m() {};\n  n() {}\n  p = 1;;\n};\nexport class B {}\n;\nconst C = class {}\nconst D = class {};\nlet e = 1\n"
    found: list[Issue] = _issues(layout.semicolon_issues, Semicolons, text, after_class_declaration="forbid", after_class_expression_statement="require",
                                 between_methods="forbid")
    Assertion.eq(_where(found), [(2, 9, "between_methods"), (5, 2, "class_declaration"), (7, 1, "class_declaration"), (8, 19, "class_expression")], "reported")
    Assertion.eq(found[2].edits, ((60, 62, ""),), "a ';' alone on its line takes the line")
    Assertion.eq(found[3].edits, ((80, 80, ";"),), "insertion")


# ---------------------------------------------------------------------------
# typescript:file_structure
# ---------------------------------------------------------------------------

def JT_file_structure() -> None:
    """
        Imports after code, a `@fileoverview` or license JSDoc after what follows it; other comments and directives are
        not sections; `order` changes the order.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = ("/** @license MIT */\n/// <reference types=\"x\" />\n/** @fileoverview F. */\n// note\nimport a from './a';\nimport B = A.B;\n"
                 "import c = require('c');\nexport * from './b';\n")
    Assertion.eq(_issues(layout.file_structure_issues, FileStructure, good), [], "good")
    bad: str = "import a from './a';\n/** @fileoverview F. */\nconst b = a;\nimport c from './c';\n/** @license MIT */\n"
    found: list[Issue] = _issues(layout.file_structure_issues, FileStructure, bad)
    Assertion.eq(_where(found), [(2, 1, "fileoverview"), (4, 1, "imports"), (5, 1, "license")], "bad")
    Assertion.eq(dict(found[1].data), {"section": "an import", "after": "code"}, "data")
    Assertion.eq(_issues(layout.file_structure_issues, FileStructure, bad, order=("imports", "fileoverview", "code"))[0].line, 4, "custom order")


# ---------------------------------------------------------------------------
# typescript:arrow_parens
# ---------------------------------------------------------------------------

def JT_arrow_parens() -> None:
    """
        `as_needed`: parentheses around a single plain parameter; types, defaults, rest, destructuring, `?`, type
        parameters and return types need them. `always`: a bare parameter. `ignore`: nothing.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("const a = (x) => x;\nconst b = async(y) => y;\nconst c = (x: number) => x;\nconst d = (x = 1) => x;\nconst e = (...x) => x;\n"
                 "const f = ({x}) => x;\nconst g = (x?) => x;\nconst h = <T>(x) => x;\nconst i = (x): number => x;\nconst j = (x, y) => x;\n"
                 "const k = z => z;\nconst l = (/* c */ x) => x;\n")
    found: list[Issue] = _issues(layout.arrow_paren_issues, ArrowParens, text)
    Assertion.eq(_where(found), [(1, 11, "remove_parens"), (2, 16, "remove_parens"), (12, 11, "remove_parens")], "as_needed")
    Assertion.eq(found[0].edits, ((10, 11, ""), (12, 13, "")), "remove edits")
    Assertion.eq(found[1].edits, ((35, 36, " "), (37, 38, "")), "a space after async")
    Assertion.eq(found[2].edits, (), "no fix across a comment")
    always: list[Issue] = _issues(layout.arrow_paren_issues, ArrowParens, text, single_parameter="always")
    Assertion.eq(_where(always), [(11, 11, "add_parens")], "always")
    Assertion.eq(_issues(layout.arrow_paren_issues, ArrowParens, text, single_parameter="ignore"), [], "ignore")


# ---------------------------------------------------------------------------
# Models and robustness
# ---------------------------------------------------------------------------

def JT_models_memoised() -> None:
    """
        The models of the family are built once per unit and shared by every check (plan 27, section 5.10).

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("function f() {\n  return (a);\n}\n")
    Assertion.eq(layout.line_firsts(unit) is layout.line_firsts(unit), True, "line starts")
    Assertion.eq(layout._brackets(unit) is layout._brackets(unit), True, "brackets")
    Assertion.eq(layout.line_firsts(unit)[2].text, "return", "first token of a line")


def JT_error_tolerance() -> None:
    """
        Every primitive of the family runs on broken files without raising, and reports nothing inside error regions.

        Returns
        ----------
        None
            Nothing.
    """
    samples: tuple[tuple[str, str], ...] = (
        ("class A { m( { let x = `a${b\n}}} /re\n", "a.ts"),
        ("const v = <div a=\"x\"><span>{y</div>\n", "a.tsx"),
        ("function f( a ,b ) {\n  if ( = ) {\n    return\n  }\n", "a.ts"),
        ("", "a.ts"),
    )
    functions: tuple[tuple[IssueFunction, Any, dict[str, Any]], ...] = (
        (layout.string_escape_issues, StringEscapes, {"check": layout.ESCAPE_CHECKS}),
        (layout.quote_issues, Quotes, {}),
        (layout.number_issues, NumberLiterals, {"check": layout.NUMBER_CHECKS}),
        (layout.indentation_issues, Indentation, {"width": "auto"}),
        (layout.brace_placement_issues, BracePlacement, {"else": "next_line"}),
        (layout.spacing_issues, Spacing, {"inside_parens": "none", "after_separators": "one", "spread": "attached", "generator_star": "keyword"}),
        (layout.blank_line_issues, BlankLines, {"file_sections": "one", "between_methods": "one", "around_constructor": "one", "function_edges": "forbid",
                                                "max_consecutive_in_functions": 1, "after_decorator": "forbid"}),
        (layout.semicolon_issues, Semicolons, {"asi": "forbid", "after_class_declaration": "forbid", "after_class_expression_statement": "require",
                                               "between_methods": "forbid"}),
        (layout.file_structure_issues, FileStructure, {}),
        (layout.arrow_paren_issues, ArrowParens, {}),
    )
    count: int = 0
    for text, path in samples:
        unit: Any = analyse(text, path)
        for function, primitive, parameters in functions:
            for issue in function(unit, layout.merged(primitive.parameters, parameters)):
                for start, _end, _replacement in issue.edits:
                    Assertion.eq(layout.in_error(unit, start), False, f"{primitive.kind} edit outside error regions")
            count += 1
    Assertion.eq(count, len(samples) * len(functions), "every primitive ran")
    Assertion.eq(_where(_issues(layout.spacing_issues, Spacing, "function f( a ,b ) {\n  if ( = ) {\n  }\n}\n", inside_parens="none")),
                 [(1, 12, "inside_parens"), (1, 17, "inside_parens")], "only the valid header is reported")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the layout and lexical primitives (plan 27, section 7.2).
JTT_TYPESCRIPT_UNITS_Primitives_Layout: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Layout.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Layout.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Layout))
