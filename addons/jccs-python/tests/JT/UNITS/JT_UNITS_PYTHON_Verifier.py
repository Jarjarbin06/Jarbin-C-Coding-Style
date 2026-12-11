from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.frontend import Health
from jccs_python.frontend import PythonFrontend
from jccs_python.verifier import PythonVerifier, comment_texts

from ..helpers import analyse, suite_exit_code


# A healthy file with a docstring, comments, strings and operators.
ORIGINAL: str = "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return a+b\n"

# Edits of ORIGINAL that keep the program: spaces, blank lines, comment spacing, continuation, quotes of a string.
EQUIVALENT: tuple[str, ...] = (
    "def f(a, b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return a + b\n",
    "def f(a,b):\n\n    \"\"\"Sum.\"\"\"\n    s = 'x  y' #  the  sum\n    return a+b\n",
    "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return (a+\n            b)\n",
    "def f(a,b):\n    '''Sum.'''\n    s = \"x  y\"  # the sum\n    return a+b\n",
    "def f(a,b):\n\t\"\"\"Sum.\"\"\"\n\ts = 'x  y'  # the sum\n\treturn a+b\n",
)

# Edits of ORIGINAL that change the program, with what changed.
DIFFERENT: tuple[tuple[str, str], ...] = (
    ("name", "def f(a,c):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return a+c\n"),
    ("docstring whitespace", "def f(a,b):\n    \"\"\"Sum. \"\"\"\n    s = 'x  y'  # the sum\n    return a+b\n"),
    ("string whitespace", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x y'  # the sum\n    return a+b\n"),
    ("operator", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return a-b\n"),
    ("comment text", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the total\n    return a+b\n"),
    ("comment removed", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'\n    return a+b\n"),
    ("structure", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\nreturn a+b\n"),
    ("syntax error", "def f(a,b):\n    \"\"\"Sum.\"\"\"\n    s = 'x  y'  # the sum\n    return a+\n"),
)


def JT_verifier_accepts_layout() -> None:
    """
        Whitespace, blank lines, comment spacing, brackets and quote style keep the program.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: PythonVerifier = PythonVerifier()
    before: Any = analyse(ORIGINAL)
    for after in EQUIVALENT:
        Assertion.eq(verifier.same_program(before, analyse(after)), None, f"accepted: {after!r}")


def JT_verifier_refuses_changes() -> None:
    """
        Names, docstrings, string values, operators, comments, structure and syntax errors are refused, with a reason.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: PythonVerifier = PythonVerifier()
    before: Any = analyse(ORIGINAL)
    for what, after in DIFFERENT:
        reason: str | None = verifier.same_program(before, analyse(after))
        Assertion(isinstance(reason, str) and reason, f"refused: {what}")
    Assertion.eq(verifier.same_program(before, analyse(DIFFERENT[-1][1])), "the fix introduces a syntax error", "syntax error reason")


def JT_verifier_broken_files() -> None:
    """
        No fix is verified on a broken file, but an unchanged broken file is the same program.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: PythonVerifier = PythonVerifier()
    broken: Any = analyse("x = (\n")
    Assertion.eq(verifier.same_program(broken, analyse("x  = (\n")), "the file has a syntax error: no fix is verified on it", "broken before")
    Assertion.eq(verifier.same_program(broken, analyse("x = (\n")), None, "unchanged")


def JT_verifier_health() -> None:
    """
        Health counts the errors and the top-level statements (error nodes included).

        Returns
        ----------
        None
            Nothing.
    """
    verifier: PythonVerifier = PythonVerifier()
    Assertion.eq(verifier.health(analyse(ORIGINAL + "x = 1\n")), Health(0, 2), "healthy")
    Assertion.eq(verifier.health(analyse("a = 1\nb = )\nc = 3\n")), Health(1, 3), "broken")
    Assertion.eq(verifier.structure(analyse("a = 1\n"), analyse("a = 1\nb = )\n")), "parse errors went from 0 to 1", "structure")
    Assertion(isinstance(PythonFrontend().verifier(), PythonVerifier), "frontend verifier")


def JT_verifier_comment_texts() -> None:
    """
        Comments are compared without any whitespace.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(comment_texts(analyse("x = 1  #  a  b\n#c\n")), ("#ab", "#c"), "comments")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.verifier: accepted and refused edits, broken files, health.
JTT_PYTHON_UNITS_Verifier: JarTest = JarTest()
JTT_PYTHON_UNITS_Verifier.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Verifier.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Verifier))
