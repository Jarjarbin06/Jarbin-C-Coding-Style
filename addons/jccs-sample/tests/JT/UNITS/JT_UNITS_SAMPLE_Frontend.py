from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import build_source_file
from jccs_sample.frontend import KEYWORDS, SampleFrontend, SampleUnit, SampleVerifier, statements, tokenize

from ..helpers import suite_exit_code


def JT_tokens_kinds() -> None:
    """
        The tokenizer gives every token kind, keywords in any case, and positions that follow lines and columns.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize("# hi\nLET x = \"a\" 42\r\n")
    Assertion.eq([token.kind for token in tokens],
                 ["comment", "newline", "keyword", "whitespace", "word", "whitespace", "symbol", "whitespace", "string", "whitespace", "number", "newline"],
                 "kinds")
    Assertion.eq([(token.line, token.column) for token in tokens if token.kind == "keyword"], [(2, 1)], "keyword position")
    Assertion.eq([token.index for token in tokens], list(range(len(tokens))), "indexes")
    Assertion.eq(KEYWORDS, frozenset({"end", "if", "let", "print"}), "keywords")


def JT_tokens_lossless_and_tolerant() -> None:
    """
        Joining the tokens gives the text back, also for broken input (unterminated string, odd characters, empty).

        Returns
        ----------
        None
            Nothing.
    """
    for text in ("", "\n\n", "\"open\nlet", "@@\x00\t\r", "print \"x\"\rend"):
        Assertion.eq("".join(token.text for token in tokenize(text)), text, f"lossless {text!r}")


def JT_statements() -> None:
    """
        Statements are the lines with a token that is not trivia; comments and blank lines do not count.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(statements(tokenize("# c\nlet x = 1\n\n  \nprint x # c\n")), (2, 5), "statement lines")
    Assertion.eq(statements(tokenize("")), (), "empty file")


def JT_frontend_analyse() -> None:
    """
        `analyse` returns a SampleUnit of the file, without a tree; the frontend declares the TOKENS layer.

        Returns
        ----------
        None
            Nothing.
    """
    source = build_source_file("main.smp", b"let x = 1\n", kind="sample:source", language="sample")
    unit = SampleFrontend().analyse(source, {})
    Assertion(isinstance(unit, SampleUnit) and unit.source is source and unit.tree is None, "unit")
    Assertion.eq(len(unit.tokens), 8, "tokens")
    Assertion.eq(SampleFrontend.name, "sample", "name")


def JT_verifier() -> None:
    """
        The verifier accepts a change of keyword case or layout, refuses any other change, and counts unterminated
        strings as errors.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: SampleFrontend = SampleFrontend()
    verifier = frontend.verifier()
    Assertion(isinstance(verifier, SampleVerifier), "verifier")

    def unit(text: str) -> SampleUnit:
        return frontend.analyse(build_source_file("a.smp", text.encode("utf-8"), kind="sample:source", language="sample"), {})

    Assertion.eq(verifier.same_program(unit("LET x = 1\n"), unit("let  x = 1\n")), None, "case and spaces")
    Assertion(verifier.same_program(unit("let x = 1\n"), unit("let y = 1\n")) is not None, "renamed variable accepted")
    Assertion(verifier.same_program(unit("let s = \"A\"\n"), unit("let s = \"a\"\n")) is not None, "string case accepted")
    Assertion.eq((verifier.health(unit("let s = \"x\nprint s\n")).errors, verifier.health(unit("let s = \"x\nprint s\n")).items), (1, 2), "health")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_sample.frontend: tokenizer, statements, frontend and verifier.
JTT_SAMPLE_UNITS_Frontend: JarTest = JarTest()
JTT_SAMPLE_UNITS_Frontend.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_UNITS_Frontend.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_UNITS_Frontend))
