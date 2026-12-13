from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.jsonc import JsoncResult, read_jsonc

from ..helpers import suite_exit_code


# A tsconfig in the dialect `tsc` reads: BOM, line and block comments, trailing commas, single quotes.
TOLERANT_TEXT: str = (
    "\ufeff// leading comment\n"
    "{\n"
    "  /* block\n     comment */\n"
    "  \"compilerOptions\": {\n"
    "    \"baseUrl\": \".\", // trailing comment\n"
    "    'paths': {\"@app/*\": [\"src/app/*\",],},\n"
    "    \"strict\": true, \"target\": null, \"n\": -1.5e2, \"i\": 42,\n"
    "  },\n"
    "  \"url\": \"http://x/*not a comment*/\",\n"
    "}\n"
)


def JT_tolerant_dialect() -> None:
    """
        Comments, trailing commas, a byte order mark, single quotes and every JSON value are read; comment markers
        inside strings are text.

        Returns
        ----------
        None
            Nothing.
    """
    result: JsoncResult = read_jsonc(TOLERANT_TEXT)
    Assertion.eq(result.error, None, "no error")
    Assertion.eq(result.ok, True, "ok")
    Assertion.eq(result.value, {"compilerOptions": {"baseUrl": ".", "paths": {"@app/*": ["src/app/*"]}, "strict": True, "target": None, "n": -150.0, "i": 42},
                                "url": "http://x/*not a comment*/"}, "value")


def JT_values_and_escapes() -> None:
    """
        Scalars at the top level, string escapes (`\\n`, `\\u0041`, `\\/`), empty containers, and a repeated key that
        keeps its last value.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([read_jsonc(text).value for text in ("1", "\"a\\n\\u0041\\/\"", "[]", "{}", "false", " null ")],
                 [1, "a\nA/", [], {}, False, None], "scalars and containers")
    Assertion.eq(read_jsonc("{\"a\": 1, \"a\": 2}").value, {"a": 2}, "last key wins")


def JT_errors_are_located() -> None:
    """
        A text that cannot be read gives an error with its line and column, never an exception: missing values,
        unterminated strings and comments, bad escapes, text after the value, unquoted keys.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[int, int]] = {
        "{\n  \"a\": \n}": (3, 1),
        "{\"a\": \"x}": (1, 7),
        "/* never closed": (1, 1),
        "{\"a\": \"\\q\"}": (1, 8),
        "{} {}": (1, 4),
        "{a: 1}": (1, 2),
        "[1 2]": (1, 4),
        "": (1, 1),
    }
    for text, (line, column) in cases.items():
        result: JsoncResult = read_jsonc(text)
        Assertion(result.error is not None and result.value is None, f"{text!r}: an error")
        Assertion.eq((result.error.line, result.error.column), (line, column), f"{text!r}: position")
    Assertion(str(read_jsonc("{,}").error).startswith("line 1, column 2: "), "message form")


def JT_never_raises() -> None:
    """
        Hostile input never raises: deep nesting is refused with an error, non-text input is an error.

        Returns
        ----------
        None
            Nothing.
    """
    for text in ("[" * 10000, "{\"a\":" * 5000, "\x00\x01", "-", "1e999999", "\"\\u12\""):
        Assertion(isinstance(read_jsonc(text), JsoncResult), f"{text[:10]!r}: a result")
    Assertion(read_jsonc("[" * 10000).error is not None, "deep nesting refused")
    Assertion.eq(read_jsonc(b"{}").error.message, "not a text", "bytes refused")  # type: ignore[arg-type]
    Assertion.eq(read_jsonc("[" * 100 + "]" * 100).ok, True, "nesting under the limit")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.jsonc: the tolerant reader of tsconfig files (plan 27, section 5.7).
JTT_TYPESCRIPT_UNITS_Jsonc: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Jsonc.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Jsonc.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Jsonc))
