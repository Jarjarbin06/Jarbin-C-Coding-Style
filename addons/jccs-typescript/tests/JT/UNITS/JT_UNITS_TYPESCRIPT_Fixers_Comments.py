from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_api.testing import run_fix
from jccs_typescript.addon import ADDON
from jccs_typescript.fixers.comments import FIXERS, JsdocLayout
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import analyse, source, suite_exit_code


def fix(text: str, line: int, column: int, parameters: Mapping[str, Any], path: str = "sample.ts") -> str:
    """
        Text after the edits `typescript:jsdoc_layout` proposes for a diagnostic at a position.

        Parameters
        ----------
        text : str
            The TypeScript text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        parameters : Mapping[str, Any]
            Parameters of the check (`check`, `wrap_indent`).
        path : str
            Relative path.

        Returns
        ----------
        str
            The fixed text (unchanged when the fixer proposes nothing).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters)))
    edits: tuple[Edit, ...] = JsdocLayout().propose(context)
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def proven(before: str, after: str) -> bool:
    """
        Whether the normalised-tree proof of the verifier accepts a fix.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when proven.
    """
    return TypeScriptVerifier().prove(analyse(before), analyse(after), "tree") is None


def JT_declared_fixer() -> None:
    """
        The family declares one safe fixer, `jsdoc_layout`, first, proven by the normalised tree; the others are the
        unsafe documentation fixers (JT_UNITS_TYPESCRIPT_Fixers_Documentation).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS if proof_of(fixer) == "tree"], ["jsdoc_layout"], "safe kinds")
    Assertion.eq((FIXERS[0].languages, proof_of(FIXERS[0])), (("typescript",), "tree"), "languages and proof")


def JT_multi_line_form() -> None:
    """
        A multi-line JSDoc gets `/**` and `*/` on their own lines and ` * ` everywhere, at the indentation of its
        line; the result is proven, idempotent, and a JSDoc already in form is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    parameters: dict[str, Any] = {"check": "jsdoc_multi_line_form"}
    before: str = "class A {\n  /** First line,\n      second line.\n\n   * @param x Value. */\n  m(x: number): void {}\n}\n"
    after: str = fix(before, 2, 3, parameters)
    Assertion.eq(after, "class A {\n  /**\n   * First line,\n   * second line.\n   *\n   * @param x Value.\n   */\n  m(x: number): void {}\n}\n", "rewritten")
    Assertion(proven(before, after), "proven")
    Assertion.eq(fix(after, 2, 3, parameters), after, "idempotent")
    Assertion.eq(fix("/** One line. */\nlet a;\n", 1, 1, parameters), "/** One line. */\nlet a;\n", "single line kept")
    Assertion.eq(fix("let a = 1; /** x\n */\n", 1, 12, parameters), "let a = 1; /**\n * x\n */\n", "trailing comment")
    Assertion.eq(fix("/** open\n", 1, 1, parameters), "/** open\n", "unterminated refused")


def JT_wrap_indent() -> None:
    """
        The indentation of one wrapped tag line becomes `wrap_indent` (default 4), or none for `@fileoverview`; the
        result is proven and idempotent; only the line of the diagnostic changes.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/**\n * @param a First\n *   wrapped.\n * @param b Second\n *  wrapped too.\n */\nfunction f(a: number, b: number): void {}\n"
    after: str = fix(before, 3, 6, {"check": "jsdoc_wrap_indent", "wrap_indent": 4})
    Assertion.eq(after, before.replace(" *   wrapped.", " *     wrapped."), "line 3 only")
    Assertion(proven(before, after), "proven")
    Assertion.eq(fix(after, 3, 8, {"check": "jsdoc_wrap_indent", "wrap_indent": 4}), after, "idempotent")
    Assertion.eq(fix(before, 5, 5, {"check": "jsdoc_wrap_indent"}), before.replace(" *  wrapped too.", " *     wrapped too."), "default indent")
    Assertion.eq(fix(before, 3, 6, {"check": "jsdoc_wrap_indent", "wrap_indent": 2}), before, "already right for 2")
    overview: str = "/**\n * @fileoverview Lines that\n *     wrap.\n */\n\nlet a;\n"
    fixed: str = fix(overview, 3, 8, {"check": "fileoverview_wrap"})
    Assertion.eq(fixed, "/**\n * @fileoverview Lines that\n * wrap.\n */\n\nlet a;\n", "fileoverview")
    Assertion(proven(overview, fixed), "fileoverview proven")
    Assertion.eq(fix(overview, 3, 8, {"check": "other"}), overview, "unknown check refused")


def JT_fix_run() -> None:
    """
        `jccs check --fix` applies the safe JSDoc layout fixes of the Google rules and reaches a clean file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("/**\n * @fileoverview Helpers for\n *   reports.\n */\n\n/** Sends a request\n * to the server.\n * @param url The address of\n *  the server. */\n"
                 "export function send(url: string): void {\n  void url;\n}\n")
    result: Any = run_fix({"send.ts": text}, "[rulesets]\ntypescript = google\n", (ADDON,), ("typescript",),
                          only=("TSGOOGLE-S4", "TSGOOGLE-J5", "TSGOOGLE-J10"))
    expected: str = ("/**\n * @fileoverview Helpers for\n * reports.\n */\n\n/**\n * Sends a request\n * to the server.\n * @param url The address of\n *     the server.\n */\n"
                     "export function send(url: string): void {\n  void url;\n}\n")
    Assertion.eq(result.files["send.ts"], expected, "fixed")
    Assertion(result.converged, "converged")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.comments (plan 27, section 8): JSDoc multi-line form, wrap indentation, fileoverview
# wrap, tree proof, idempotence and a `--fix` run.
JTT_TYPESCRIPT_UNITS_Fixers_Comments: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Comments.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Comments.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Comments))
