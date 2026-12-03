from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.ini import decode_code_line, parse_ini
from sources.errors.exceptions import IniSyntaxError
from tests.JT.helpers import expect_error, suite_exit_code


def JT_ini_sections_and_values() -> None:
    """
        Sections, keys, empty values, multi-line values and line numbers are read.

        Returns
        ----------
        None
            Nothing.
    """
    document = parse_ini("# comment\n[rule]\nid = a/b\nempty =\nlist =\n    one\n    ; skipped comment\n    two\n[check:x]\nwhere.name = ^f%d#;\n", "f.ini")
    rule = document.sections["rule"]
    Assertion.eq(rule.text("id"), "a/b", "invalid value")
    Assertion(rule.text("empty") is None and rule.get("empty").is_empty, "empty value not 'not set'")
    Assertion.eq(rule.text("list"), "one\ntwo", "invalid multi-line value")
    Assertion.eq(rule.get("list").line, 5, "invalid key line")
    Assertion.eq(document.sections["check:x"].text("where.name"), "^f%d#;", "inline comment or interpolation applied")


def JT_ini_code_lines() -> None:
    """
        `|` lines keep their content byte for byte (indentation, `#`, trailing spaces) and decode escapes.

        Returns
        ----------
        None
            Nothing.
    """
    document = parse_ini("[example:a:file:x.c]\ncode =\n    |#include <a.h>\n    |\n    |    if (a)\\s\n    |\\tb;\\\\\n", "f.ini")
    entry = document.sections["example:a:file:x.c"].get("code")
    Assertion(entry.is_code, "code block not detected")
    Assertion.eq(entry.code, "#include <a.h>\n\n    if (a) \n\tb;\\", "invalid code content")


def JT_ini_escapes() -> None:
    """
        Only \\t, \\r, \\s and \\\\ are escapes.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(decode_code_line("a\\tb\\rc\\sd\\\\e"), "a\tb\rc d\\e", "invalid escape decoding")
    expect_error(IniSyntaxError, decode_code_line, "a\\n")
    expect_error(IniSyntaxError, decode_code_line, "a\\")


def JT_ini_errors() -> None:
    """
        Duplicates, keys outside sections, stray lines and mixed code/plain values are errors with a line.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, int] = {
        "[a]\n[a]\n": 2,
        "[a]\nk = 1\nk = 2\n": 3,
        "k = 1\n": 1,
        "[a]\nnot a key\n": 2,
        "  indented\n": 1,
        "[a]\nk = x\n    |code\n": 2,
        "[a]\nKey = 1\n": 2,
    }
    for text, line in cases.items():
        error = expect_error(IniSyntaxError, parse_ini, text, "f.ini", message=f"{text!r} accepted")
        if error is not None:
            Assertion.eq(error.line, line, f"invalid error line for {text!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/configs/ini.py.
JTT_JCCS_RULES_Ini: JarTest = JarTest()
JTT_JCCS_RULES_Ini.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Ini.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Ini))
