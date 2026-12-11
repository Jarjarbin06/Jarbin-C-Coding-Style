from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.frontend import CppFrontend
from jccs_cpp.verifier import CppVerifier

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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.verifier (plan 24, section 5.8).
JTT_CPP_UNITS_Verifier: JarTest = JarTest()
JTT_CPP_UNITS_Verifier.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Verifier.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Verifier))
