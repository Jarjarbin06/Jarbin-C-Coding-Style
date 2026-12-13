from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.frontend import CppFrontend
from jccs_cpp.verifier import CppVerifier, literal_value, same_tree_except, string_value, token_changes

from ..helpers import analyse, suite_exit_code


# A file with a raw string, a macro, a line comment and a directive.
BEFORE: str = "#define F(x) ((x) + 1)\nint f() {\n  // note\n  return F(R\"(a\tb)\".size());\n}\n"


def _same(before: str, after: str) -> str | None:
    """
        Decision of the verifier on a fix from one text to another.

        Parameters
        ----------
        before : str
            Text before the fix.
        after : str
            Text after the fix.

        Returns
        ----------
        str | None
            None when accepted, else the reason.
    """
    return CppVerifier().same_program(analyse(before), analyse(after))


def JT_accepts_layout() -> None:
    """
        Whitespace and newline changes outside tokens are accepted (reindent, spaces, blank lines).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_same(BEFORE, BEFORE.replace("  return", "    return")), None, "reindent")
    Assertion.eq(_same(BEFORE, BEFORE.replace("int f() {", "int f()\n{")), None, "brace on its own line")
    Assertion.eq(_same(BEFORE, BEFORE.replace("((x) + 1)", "((x)+1)")), None, "spaces in a macro body")
    Assertion.eq(_same(BEFORE, BEFORE), None, "unchanged")


def JT_refuses_token_changes() -> None:
    """
        A changed token (inside a raw string too), a macro that becomes object-like, a `//` comment or a directive that
        swallows the next line, and a new error node are refused.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(_same(BEFORE, BEFORE.replace("a\tb", "a b")) is not None, "edit inside a raw string")
    Assertion(_same(BEFORE, BEFORE.replace(".size()", ".length()")) is not None, "token change")
    Assertion(_same(BEFORE, BEFORE.replace("F(x)", "F (x)", 1)) is not None, "function-like macro becomes object-like")
    Assertion(_same(BEFORE, BEFORE.replace("// note\n  ", "// note ")) is not None, "comment swallows a line")
    Assertion(_same(BEFORE, BEFORE.replace("1)\nint", "1) int")) is not None, "directive swallows a line")
    Assertion(_same("int a = b + +c;\n", "int a = b ++c;\n") is not None, "tokens merged")


def JT_comment_trailing_whitespace() -> None:
    """
        Comments are compared without the spaces and tabs at the end of their lines (CPPGOOGLE-L13 strips them): the
        strip is accepted in a `//` comment and on every line of a `/* */` comment, a line ending style change inside a
        comment too; other changes of a comment and a strip that turns a backslash into a line splice are refused.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int f() {\n  // note \t\n  /* a  \n   * b\t\n   */\n  return 0;\n}\n"
    stripped: str = "int f() {\n  // note\n  /* a\n   * b\n   */\n  return 0;\n}\n"
    Assertion.eq(_same(text, stripped), None, "trailing whitespace of comments")
    Assertion.eq(_same(text, text.replace("/* a  \n", "/* a  \r\n")), None, "line ending inside a comment")
    Assertion(_same(text, text.replace("// note", "// Note")) is not None, "comment text")
    Assertion(_same(text, text.replace("// note \t", "// note \t.")) is not None, "text after the whitespace")
    Assertion(_same(text, text.replace("/* a  \n", "/* a  b\n")) is not None, "text inside a block comment")
    spliced: str = "// tail \\  \nint x;\n"
    Assertion(_same(spliced, spliced.replace("\\  \n", "\\\n")) is not None, "strip that makes a line splice")


def JT_health() -> None:
    """
        Health counts error nodes and top-level items without comments and directives; a fix that adds an error node
        is refused by `same_program` and `structure`.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: CppVerifier = CppVerifier()
    health = verifier.health(analyse("#include <x>\n// c\nint a;\nint b = ;\nvoid f() {}\n"))
    Assertion.eq((health.errors, health.items), (1, 3), "health")
    Assertion(verifier.structure(analyse("int a;\n"), analyse("int a = ;\n")) is not None, "structure")
    Assertion(isinstance(CppFrontend().verifier(), CppVerifier), "frontend verifier")


def JT_literal_values() -> None:
    """
        `literal_value` gives every spelling of one value and type the same text (plan 28, CPP2), keeps the radix class
        and the suffix of integers, and reads no hexadecimal float or user-defined literal.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(literal_value("1."), literal_value("1.0"), "1. and 1.0")
    Assertion.eq(literal_value(".5f"), literal_value("0.5f"), ".5f and 0.5f")
    Assertion.eq(literal_value("1.e3"), literal_value("1000.0"), "exponent")
    Assertion.eq(literal_value("1000000"), literal_value("1'000'000"), "digit separators")
    Assertion.eq(literal_value("1ul"), literal_value("1LU"), "suffix order and case")
    Assertion(literal_value("1.0f") != literal_value("1.0"), "float and double differ")
    Assertion(literal_value("16") != literal_value("0x10"), "decimal and hexadecimal differ (types)")
    Assertion(literal_value("1.") != literal_value("1.5"), "values differ")
    Assertion(literal_value("0x1.8p3") is None and literal_value("1._km") is None, "unread literals")


def JT_named_proofs() -> None:
    """
        `same_program` accepts what its named proofs normalise (`alternative_tokens`, `same_literal_values`) and
        nothing more; `token_changes` lists the code tokens an edit removed and inserted.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: CppVerifier = CppVerifier()
    words: tuple[str, str] = ("bool f(bool a, bool b) { return a and not b; }\n", "bool f(bool a, bool b) { return a && !b; }\n")
    Assertion(verifier.same_program(analyse(words[0]), analyse(words[1])) is not None, "refused without the proof")
    Assertion(verifier.same_program(analyse(words[0]), analyse(words[1]), proofs=("alternative_tokens",)) is None, "alternative tokens")
    Assertion(verifier.same_program(analyse("int a = x bitand&y;\n"), analyse("int a = x &&y;\n"), proofs=("alternative_tokens",)) is not None, "glued punctuators")
    Assertion(verifier.same_program(analyse("double d = 1.;\n"), analyse("double d = 1.0;\n"), proofs=("same_literal_values",)) is None, "literal value")
    Assertion(verifier.same_program(analyse("double d = 1.;\n"), analyse("double d = 1.5;\n"), proofs=("same_literal_values",)) is not None, "other value")
    Assertion(verifier.same_program(analyse("double d = 1.;\n"), analyse("double d = 1.0;\n"), proofs=("unknown",)) is not None, "unknown proof")
    Assertion.eq(token_changes(analyse("int* p = 0;\n"), analyse("int* p = nullptr;  // c\n")), (["0"], ["nullptr"]), "token changes")
    Assertion(token_changes(analyse("int a;\n"), analyse("int a = ;\n")) is None, "parse error")



def JT_decoded_strings_and_trees() -> None:
    """
        CPP2: `same_literal_values` reads a string or character literal as its decoded value (a tab and `\\t`, not `A`
        and `\\x41`); `same_tree_except` compares two trees outside the nodes of some kinds.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(string_value('"x\ty"'), string_value('"x\\ty"'), "tab and escape")
    Assertion.eq(string_value("'\\''"), string_value("'\''"), "quote escape")
    Assertion.eq(string_value('"\\101"'), string_value('"\\x41"'), "octal and hexadecimal")
    Assertion(string_value('"A"') != string_value('"\\x41"'), "a code unit is not a character")
    Assertion(string_value('u8"a"') != string_value('"a"'), "prefix kept")
    Assertion(string_value('"a\\q"') is None, "unknown escape")
    verifier: CppVerifier = CppVerifier()
    Assertion(verifier.same_program(analyse('auto s = "x\ty";\n'), analyse('auto s = "x\\ty";\n'), proofs=("same_literal_values",)) is None, "decoded string")
    Assertion(verifier.same_program(analyse('auto s = "x\ty";\n'), analyse('auto s = "x y";\n'), proofs=("same_literal_values",)) is not None, "other string")
    before: str = "enum C { kA = 0, kB = 1 };\nint x = 1;\n"
    Assertion(same_tree_except(analyse(before), analyse("enum C { kA = 0, kB };\nint x = 1;\n"), ("enumerator",)) is None, "enumerators rewritten")
    Assertion(same_tree_except(analyse(before), analyse("enum C { kA = 0, kB };\nint x = 2;\n"), ("enumerator",)) is not None, "token outside changed")
    Assertion(same_tree_except(analyse(before), analyse("enum C { kA = 0, kB = 1 };\nint y = 1;\n"), ("enumerator",)) is not None, "tree outside changed")

# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.verifier (plan 24, section 5.8; plan 28, CPP2).
JTT_CPP_UNITS_Verifier: JarTest = JarTest()
JTT_CPP_UNITS_Verifier.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Verifier.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Verifier))
