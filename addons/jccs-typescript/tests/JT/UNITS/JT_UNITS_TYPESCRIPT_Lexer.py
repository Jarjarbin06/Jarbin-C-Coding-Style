from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.lexer import TokenStream, TsToken, cook_string, tokenize
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, assert_lossless, significant, suite_exit_code


def _token(text: str, wanted: str, path: str = "sample.ts") -> TsToken:
    """
        The token of a text (from the parse) whose text is `wanted`.

        Parameters
        ----------
        text : str
            The text.
        wanted : str
            Text of the token.
        path : str
            Relative path.

        Returns
        ----------
        TsToken
            The token.
    """
    unit: TypeScriptUnit = analyse(text, path)
    found: list[TsToken] = [token for token in unit.tokens if token.text == wanted]
    Assertion.eq(len(found), 1, f"{wanted!r} is one token of {text!r}")
    return found[0]


def JT_regex_or_division() -> None:
    """
        `/` is a division after an expression and a `regex` token where an expression starts (rescan_slash), flags
        and classes holding `/` included; an unterminated regular expression stops at the line end.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([kind for kind, text in significant("a / b / c;") if "/" in text], ["punctuator", "punctuator"], "two divisions")
    Assertion.eq(_token("x = /ab+c/gi;", "/ab+c/gi").kind, "regex", "regex with flags")
    Assertion.eq(_token("if (x) /re/.test(y);", "/re/").kind, "regex", "regex after a parenthesised condition")
    Assertion.eq(_token("x = /[/\\]]+/u;", "/[/\\]]+/u").kind, "regex", "class holding / and ]")
    Assertion.eq(_token("x = /=/g;", "/=/g").kind, "regex", "regex starting with =")
    Assertion.eq(_token("x /= 2;", "/=").kind, "punctuator", "division assignment")
    Assertion.eq(_token("let r = (a) / 2;", "/").kind, "punctuator", "division after a parenthesised expression")
    token: TsToken = _token("x = /open\ny;", "/open")
    Assertion.eq((token.kind, token.terminated), ("regex", False), "unterminated regex")


def JT_templates() -> None:
    """
        Template literals: `template_string`, and `template_head` / `template_middle` / `template_tail` with the `}`
        of each substitution rescanned (rescan_template), nested without depth limit; `value` is cooked.

        Returns
        ----------
        None
            Nothing.
    """
    tokens: list[tuple[str, str]] = significant("t = `a${`b${c}d${`e${f}`}`}g`;")
    templates: list[tuple[str, str]] = [pair for pair in tokens if pair[0].startswith("template")]
    Assertion.eq(templates, [("template_head", "`a${"), ("template_head", "`b${"), ("template_middle", "}d${"), ("template_head", "`e${"),
                             ("template_tail", "}`"), ("template_tail", "}`"), ("template_tail", "}g`")], "nested templates")
    Assertion.eq(_token("t = `plain\\n`;", "`plain\\n`").kind, "template_string", "no substitution")
    Assertion.eq(_token("t = `plain\\n`;", "`plain\\n`").value, "plain\n", "cooked value")
    Assertion.eq(_token("t = `a\nb${c}`;", "`a\nb${").line, 1, "multi-line head")
    token: TsToken = _token("t = `open", "`open")
    Assertion.eq((token.kind, token.terminated), ("template_string", False), "unterminated template")
    Assertion.eq(significant("t = {a: `${ {b: 1}.b }`};")[-3:], [("template_tail", "}`"), ("punctuator", "}"), ("punctuator", ";")],
                 "object literal inside a substitution")


def JT_greater_than() -> None:
    """
        `>` is always one token in types (`Map<string, Set<number>>`) and joined in expressions (rescan_greater):
        `>>`, `>>>`, `>=`, `>>=`, `>>>=`, only when adjacent.

        Returns
        ----------
        None
            Nothing.
    """
    types: list[str] = [text for _, text in significant("let m: Map<string, Set<Array<number>>> = x;") if text.startswith(">")]
    Assertion.eq(types, [">", ">", ">"], "closing type arguments")
    for operator in (">>", ">>>", ">=", ">>=", ">>>="):
        Assertion.eq(_token(f"a {operator} b;", operator).kind, "punctuator", f"joined {operator}")
    Assertion.eq([text for _, text in significant("a > > b;") if text.startswith(">")], [">", ">"], "not joined across a space")
    Assertion.eq([text for _, text in significant("let g: Array<number>= [];") if text in (">", "=", ">=")], [">", "="], "type then =")


def JT_numbers() -> None:
    """
        Numbers keep separators, prefixes and legacy octal forms as written, with `radix`, `legacy_octal` and
        `value`; a final `n` gives a `bigint`.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[str, int, bool, object]] = {
        "1_000_000": ("number", 10, False, 1000000), "0x1F": ("number", 16, False, 31), "0o17": ("number", 8, False, 15),
        "0b1010": ("number", 2, False, 10), "1e-7": ("number", 10, False, 1e-7), ".5": ("number", 10, False, 0.5),
        "017": ("number", 8, True, 15), "08": ("number", 10, False, 8), "123n": ("bigint", 10, False, 123), "0xFFn": ("bigint", 16, False, 255),
    }
    for text, (kind, radix, legacy, value) in cases.items():
        token: TsToken = _token(f"x = {text};", text)
        Assertion.eq((token.kind, token.radix, token.legacy_octal, token.value), (kind, radix, legacy, value), text)
    Assertion.eq([text for _, text in significant("a?.5:b")], ["a", "?", ".5", ":", "b"], "?. not followed by a digit")


def JT_strings() -> None:
    """
        A string is one token with its `quote`, cooked `value` and `escapes` (special, hex, unicode, legacy octal,
        line continuation, identity); an unterminated string stops at the line end.

        Returns
        ----------
        None
            Nothing.
    """
    token: TsToken = _token("s = 'a\\'b\\x41\\u{1F600}\\0\\101\\q';", "'a\\'b\\x41\\u{1F600}\\0\\101\\q'")
    Assertion.eq((token.quote, token.value), ("'", "a'bA\U0001F600\0Aq"), "quote and value")
    Assertion.eq([kind for kind, _ in token.escapes], ["special", "hex", "unicode", "special", "legacy_octal", "identity"], "escape kinds")
    continued: TsToken = _token("s = \"a\\\nb\";", "\"a\\\nb\"")
    Assertion.eq((continued.value, continued.escapes[0][0], continued.end_line), ("ab", "line_continuation", 2), "line continuation")
    open_string: TsToken = _token("s = 'open\nx;", "'open")
    Assertion.eq((open_string.kind, open_string.terminated), ("string", False), "unterminated string")
    Assertion.eq(cook_string("\\u0041\\t"), "A\t", "cook_string")


def JT_identifiers_and_keywords() -> None:
    """
        Unicode identifiers, `$`, `_`, unicode escapes decoded in `name`, private names, reserved words as `keyword`
        and contextual keywords as `identifier` tokens whose role the parser records in `keyword`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(significant("größe $el _x #count"), [("identifier", "größe"), ("identifier", "$el"), ("identifier", "_x"), ("private_name", "#count")],
                 "identifier forms")
    Assertion.eq(_token("let \\u0061b = 1;", "\\u0061b").name, "ab", "unicode escape decoded")
    Assertion.eq([kind for kind, _ in significant("class const enum var with debugger null this typeof void")], ["keyword"] * 10, "reserved words")
    Assertion.eq({kind for kind, _ in significant("type interface declare abstract readonly satisfies using of as async get set")}, {"identifier"},
                 "contextual keywords are identifiers")
    Assertion.eq(_token("type A = string;", "type").keyword, "type", "role recorded by the parser")
    Assertion.eq(_token("let type = 1;", "type").keyword, "", "no role for a variable named type")


def JT_comments_and_directives() -> None:
    """
        `comment` (field `block`), `jsdoc` for `/**` but not `/**/`, `directive` tokens for triple-slash lines and
        `@ts-` comments (field `directive`), a `hashbang` on the first line only; an unterminated block comment runs
        to the end.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "#!/usr/bin/env node\n/// <reference path=\"x\" />\n// @ts-ignore\n/* @ts-expect-error */\n// @ts-nocheck\n/** doc */ /**/ // line\n/* open"
    tokens: list[TsToken] = [token for token in tokenize(text) if token.kind not in ("whitespace", "newline")]
    Assertion.eq([token.kind for token in tokens], ["hashbang", "directive", "directive", "directive", "directive", "jsdoc", "comment", "comment", "comment"],
                 "kinds")
    Assertion.eq([token.directive for token in tokens[1:5]], ["reference", "ts-ignore", "ts-expect-error", "ts-nocheck"], "directive names")
    Assertion.eq([token.block for token in tokens[5:8]], [True, True, False], "block field")
    Assertion.eq(tokens[-1].terminated, False, "unterminated block comment")
    Assertion.eq([token.kind for token in tokenize("x; #!not") if token.text.startswith("#")], ["punctuator"], "hashbang on the first line only")


def JT_punctuators_and_newlines() -> None:
    """
        Punctuators by longest match; every line terminator is a `newline` token with field `terminator` (U+2028 and
        U+2029 included), and the positions follow the lines of the file.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([text for _, text in significant("a ?. b ?? c ??= d **= e ... => @ ! === !== &&= ||= <<=")],
                 ["a", "?.", "b", "??", "c", "??=", "d", "**=", "e", "...", "=>", "@", "!", "===", "!==", "&&=", "||=", "<<="], "longest match")
    tokens: tuple[TsToken, ...] = tokenize("a\nb\r\nc\rd e f")
    Assertion.eq([token.terminator for token in tokens if token.kind == "newline"], ["lf", "crlf", "cr", "ls", "ps"], "terminators")
    Assertion.eq([(token.text, token.line) for token in tokens if token.kind == "identifier"], [("a", 1), ("b", 2), ("c", 3), ("d", 4), ("e", 4), ("f", 4)],
                 "U+2028 and U+2029 start no line of the file")
    assert_lossless(analyse("a\nb\r\nc\rd e f"), "line terminators")


def JT_stream_rescans() -> None:
    """
        The rescanning entry points of the stream replace the current token and drop the lookahead; `mark` and
        `reset` undo a speculative parse.

        Returns
        ----------
        None
            Nothing.
    """
    stream: TokenStream = TokenStream("x = /a b/; y")
    Assertion.eq([stream.at(index).text for index in range(4)], ["x", "=", "/", "a"], "normal mode")
    Assertion.eq(stream.rescan_slash(2).text, "/a b/", "rescan_slash")
    Assertion.eq(stream.at(3).text, ";", "lookahead lexed again")
    mark: tuple = stream.mark(3)
    stream.at(4)
    stream.reset(mark)
    Assertion.eq([token.text for token in stream.finish()], ["x", " ", "=", " ", "/a b/", ";", " ", "y"], "reset then finish")
    less: TokenStream = TokenStream("f<<T>() => void>")
    Assertion.eq((less.at(1).text, less.rescan_less(1).text, less.at(2).text), ("<<", "<", "<"), "rescan_less splits <<")


def JT_lossless_samples() -> None:
    """
        Every sample, even broken ones, gives its text back, with exact indexes and positions.

        Returns
        ----------
        None
            Nothing.
    """
    for sample in ("", "\n", "'", "\"", "`", "`${", "/", "/*", "\\", "#", "#!", "0x", "\x00\xff", "@", "<div>", "}", "a b", "﻿x"):
        Assertion.eq("".join(token.text for token in tokenize(sample)), sample, f"tokenize {sample!r}")
        assert_lossless(analyse(sample), f"analyse {sample!r}")
        assert_lossless(analyse(sample, "sample.tsx"), f"analyse tsx {sample!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.lexer: every row of plan 27 section 5.2.
JTT_TYPESCRIPT_UNITS_Lexer: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Lexer.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Lexer.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Lexer))
