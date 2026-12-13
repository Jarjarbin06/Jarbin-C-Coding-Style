from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.declarations import NamespaceKeyword, RemovePublic, SplitDeclarations
from jccs_typescript.verifier import TypeScriptVerifier, code_points, proof_of

from ..helpers import analyse, assert_fixed, preset_codes, suite_exit_code
from .run_primitive import apply_fix


# The verifier of the frontend.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()


def _tree_holds(before: str, after: str) -> bool:
    """
        Whether the normalised-tree proof of the verifier accepts a change.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when it holds.
    """
    return VERIFIER.prove(analyse(before), analyse(after), "tree") is None


# ---------------------------------------------------------------------------
# TS3 normalisations (plan 28, section 5.3)
# ---------------------------------------------------------------------------

def JT_ts3_module_keyword() -> None:
    """
        The tree proof equals `module Name` and `namespace Name` (dotted names and `declare` too), never a string name
        (an ambient module) or `declare global`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(_tree_holds("module Foo {\n  const x = 1;\n}\n", "namespace Foo {\n  const x = 1;\n}\n"), "module Foo equals namespace Foo")
    Assertion(_tree_holds("declare module A.B {}\n", "declare namespace A.B {}\n"), "dotted and declared")
    Assertion(not _tree_holds("declare module 'x' {}\n", "declare namespace x {}\n"), "a string name is an ambient module")
    Assertion(not _tree_holds("module Foo {}\n", "module Bar {}\n"), "the name still counts")


def JT_ts3_surrogate_pairs() -> None:
    """
        The tree proof compares strings and templates with UTF-16 surrogate pairs joined into one code point; a lone
        surrogate stays itself.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(code_points("a\ud83d\ude00b\ud83d"), "a\U0001F600b\ud83d", "joined pairs, lone surrogate kept")
    Assertion(_tree_holds("let s = '\\ud83d\\ude00';\n", "let s = '\U0001F600';\n"), "string pair")
    Assertion(_tree_holds("let s = `\\uD83D\\uDE00`;\n", "let s = `\\u{1F600}`;\n"), "template pair")
    Assertion(not _tree_holds("let s = '\\ud83d';\n", "let s = 'x';\n"), "a lone surrogate is not a character")


# ---------------------------------------------------------------------------
# namespace_keyword (plan 28, T-08)
# ---------------------------------------------------------------------------

def JT_namespace_keyword() -> None:
    """
        `typescript:namespace_keyword` writes `namespace` for `module` before an identifier name (`declare` and dotted
        names too); it is safe (tree proof with the TS3 normalisation), idempotent, refuses a string name and `declare
        global`, and brings no new finding of the Google set.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(proof_of(NamespaceKeyword()), "tree", "safe with the tree proof")
    before: str = "module Foo {\n  export const x = 1;\n}\n"
    once: str = apply_fix(NamespaceKeyword(), before, 1, 1)
    Assertion.eq(once, "namespace Foo {\n  export const x = 1;\n}\n", "module becomes namespace")
    Assertion(_tree_holds(before, once), "tree proof")
    Assertion.eq(apply_fix(NamespaceKeyword(), once, 1, 1), once, "idempotent")
    Assertion.eq(apply_fix(NamespaceKeyword(), "declare module A.B {\n}\n", 1, 1), "declare namespace A.B {\n}\n", "declared and dotted")
    for refused in ("declare module 'x' {\n}\n", "declare global {\n}\nexport {};\n"):
        Assertion.eq(apply_fix(NamespaceKeyword(), refused, 1, 1), refused, f"refused: {refused.splitlines()[0]}")
    assert_fixed("/** Holds x. */\nmodule Foo {\n  export const x = 1;\n}\n", "/** Holds x. */\nnamespace Foo {\n  export const x = 1;\n}\n", "TSGOOGLE-S22")


# ---------------------------------------------------------------------------
# split_declarations with comments (plan 28, T-85)
# ---------------------------------------------------------------------------

def JT_split_declarations_comments() -> None:
    """
        `typescript:split_declarations` keeps each comment with the declarator it follows; it refuses a comment before
        the first declarator (it would be repeated) and a `//` comment before the end of the statement; the result is
        idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = 1, /* one */ b = 2 /* two */, c = 3; // end\n"
    once: str = apply_fix(SplitDeclarations(), text, 1, 1)
    Assertion.eq(once, "let a = 1; /* one */\nlet b = 2; /* two */\nlet c = 3; // end\n", "block comments follow their declarator")
    Assertion.eq(apply_fix(SplitDeclarations(), once, 1, 1), once, "idempotent")
    lines: str = "function f(): void {\n  let a = 1, // first\n    b = 2; // second\n}\n"
    Assertion.eq(apply_fix(SplitDeclarations(), lines, 2, 3), "function f(): void {\n  let a = 1; // first\n  let b = 2; // second\n}\n", "line comment")
    for refused in ("let /* c */ a = 1, b = 2;\n", "let a = 1, b = 2 // two\n;\n"):
        Assertion.eq(apply_fix(SplitDeclarations(), refused, 1, 1), refused, f"refused: {refused.splitlines()[0]}")


# ---------------------------------------------------------------------------
# remove_public before a line break (plan 28, T-84)
# ---------------------------------------------------------------------------

def JT_public_before_line_break() -> None:
    """
        `public` followed by a line break is not a modifier (TypeScript reads a property named `public`, then automatic
        semicolon insertion): TSGOOGLE-C26 does not report it and `typescript:remove_public` refuses it, which keeps the
        property.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export class A {\n  public\n  x = 1;\n}\n"
    Assertion.eq(preset_codes(text).get("TSGOOGLE-C26", 0), 0, "not reported")
    Assertion.eq(apply_fix(RemovePublic(), text, 2, 3), text, "refused")
    Assertion.eq(apply_fix(RemovePublic(), "class A {\n  public /* c */ x = 1;\n}\n", 2, 3), "class A {\n  /* c */ x = 1;\n}\n", "comment on the same line")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the statement fixers of plan 28, milestone M4 (namespace keyword, split declarations with comments) and of
# the TS3 normalisations of the tree proof.
JTT_TYPESCRIPT_UNITS_Fixers_Statements: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Statements.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Statements.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Statements))
