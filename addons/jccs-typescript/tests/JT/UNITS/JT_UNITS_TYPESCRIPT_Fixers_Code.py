from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_typescript.fixers.code import (FIXERS, AddBraces, AddSwitchDefault, ErrorNew, Parens, RemoveDoubleNegation, RemoveStatement, SplitBlockLine, StrictEquality,
                                         WrapError)
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import analyse, assert_fixed, fix_text, source, suite_exit_code


def _fix(fixer: Any, text: str, line: int, column: int, **parameters: Any) -> str:
    """
        Text after the edits a fixer proposes for a diagnostic at a position (unchanged when it proposes none).

        Parameters
        ----------
        fixer : Any
            The fixer.
        text : str
            The TypeScript text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        **parameters : Any
            Parameters of the check that reported it.

        Returns
        ----------
        str
            The fixed text.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    values: Mapping[str, Any] = MappingProxyType(dict(parameters))
    context: FixContext = FixContext(source(text), None, diagnostic, values)
    edits: tuple[Edit, ...] = fixer.propose(context)
    for edit in sorted(edits, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _proven(fixer: Any, before: str, after: str) -> bool:
    """
        Whether the verifier proves a fix with the proof the fixer declares.

        Parameters
        ----------
        fixer : Any
            The fixer.
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when the declared proof holds.
    """
    return TypeScriptVerifier().prove(analyse(before), analyse(after), proof_of(fixer)) is None


def JT_fixers_declared() -> None:
    """
        The fixers of this family exist for `typescript`, the safe ones with their proof (`whitespace` for
        split_block_line, `tree` for parens).

        Returns
        ----------
        None
            Nothing.
    """
    names: list[str] = [fixer.kind for fixer in FIXERS]
    Assertion.eq(names, ["split_block_line", "parens", "add_braces", "add_switch_default", "strict_equality", "error_new", "remove_double_negation",
                         "wrap_error", "remove_statement", "spread_call", "explicit_coercion", "concat_to_template", "plain_enum", "assertion_to_annotation",
                         "drop_new", "constructor_to_literal", "omit_destructured", "number_parse", "error_cause", "move_default_last",
                         "for_in_to_keys"], "kinds")
    Assertion(all(tuple(fixer.languages) == ("typescript",) for fixer in FIXERS), "typescript only")
    Assertion.eq(proof_of(SplitBlockLine()), "whitespace", "split_block_line proof")
    Assertion.eq(proof_of(Parens()), "tree", "parens proof")
    Assertion.eq(proof_of(AddSwitchDefault()), "tree", "add_switch_default proof")


def JT_split_block_line() -> None:
    """
        typescript:split_block_line breaks the line after the `{`, indents two spaces more than the block's line, moves
        the `}` too, keeps the `}` of a statement ended by the brace (ASI), is proven by whitespace and idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: SplitBlockLine = SplitBlockLine()
    before: str = "  if (a) { b(); c(); }\n"
    after: str = _fix(fixer, before, 1, 12)
    Assertion.eq(after, "  if (a) {\n    b(); c();\n  }\n", "split")
    Assertion(_proven(fixer, before, after), "whitespace proof")
    Assertion.eq(_fix(fixer, after, 2, 5), after, "idempotent")
    Assertion.eq(_fix(fixer, "if (a) { b() }\n", 1, 10), "if (a) {\n  b() }\n", "an ASI before the brace keeps the brace")
    Assertion.eq(_fix(fixer, "function f() { return 1; }\n", 1, 16), "function f() { return 1; }\n", "function bodies are not touched")


def JT_parens() -> None:
    """
        typescript:parens removes unnecessary parentheses (a space is kept where tokens would merge) or adds a second
        pair around an assignment used as a condition, as the check parameters say; both are proven by the tree.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: Parens = Parens()
    cases: list[tuple[str, int, int, dict[str, str], str]] = [
        ("function f() { return (a + b); }\n", 1, 23, {"unnecessary_parens": "forbid"}, "function f() { return a + b; }\n"),
        ("typeof(x);\n", 1, 7, {"unnecessary_parens": "forbid"}, "typeof x;\n"),
        ("if (x = f()) {}\n", 1, 5, {"assignment_in_condition": "double_parens"}, "if ((x = f())) {}\n"),
    ]
    for before, line, column, parameters, expected in cases:
        after: str = _fix(fixer, before, line, column, **parameters)
        Assertion.eq(after, expected, f"{before.strip()}")
        Assertion(_proven(fixer, before, after), f"tree proof of {before.strip()}")
    Assertion.eq(_fix(fixer, "typeof (a + b);\n", 1, 8, unnecessary_parens="forbid"), "typeof (a + b);\n", "needed parentheses kept")
    kept: str = "function f() { return (\n  a); }\n"
    Assertion.eq(_fix(fixer, kept, 1, 23, unnecessary_parens="forbid"), kept, "a return value on the next line keeps its parentheses")


def JT_add_switch_default() -> None:
    """
        typescript:add_switch_default appends an empty `default:` before the closing brace, indented like the first
        `case`, with the end of line of the file; the tree proof accepts it (an empty trailing default is dropped) and a
        second pass proposes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: AddSwitchDefault = AddSwitchDefault()
    before: str = "function f(x: number): string {\n  switch (x) {\n    case 1:\n      return 'one';\n  }\n  return 'many';\n}\n"
    after: str = _fix(fixer, before, 2, 3)
    Assertion.eq(after, "function f(x: number): string {\n  switch (x) {\n    case 1:\n      return 'one';\n    default:\n  }\n  return 'many';\n}\n", "added")
    Assertion(_proven(fixer, before, after), "tree proof")
    Assertion(TypeScriptVerifier().prove(analyse(before), analyse(after), "whitespace") is not None, "not a whitespace edit")
    Assertion.eq(_fix(fixer, after, 2, 3), after, "idempotent")
    crlf: str = "switch (x) {\r\ncase 1:\r\n  break;\r\ncase 2:\r\n}\r\n"
    Assertion.eq(_fix(fixer, crlf, 1, 1), "switch (x) {\r\ncase 1:\r\n  break;\r\ncase 2:\r\ndefault:\r\n}\r\n", "an empty last case, CRLF kept")
    breaking: str = "switch (x) {\n  case 1:\n    f();\n    break;\n  // nothing else\n}\n"
    Assertion.eq(_fix(fixer, breaking, 1, 1), "switch (x) {\n  case 1:\n    f();\n    break;\n  // nothing else\n  default:\n}\n", "after a break and a comment")


def JT_add_switch_default_refusals() -> None:
    """
        typescript:add_switch_default proposes nothing for a switch that has a default anywhere, has no clause, would
        fall through from a non-empty last clause into the new one (`TSGOOGLE-K19`), has its first `case` or its `}`
        after other code on the line, or holds an error; and nothing at a position without a switch.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: AddSwitchDefault = AddSwitchDefault()
    refused: list[tuple[str, str]] = [
        ("switch (x) {\n  default:\n    f();\n  case 1:\n    g();\n}\n", "a default exists"),
        ("switch (x) {\n}\n", "no clause"),
        ("switch (x) {\n  case 1:\n    f();\n}\n", "the last clause falls through"),
        ("switch (x) { case 1:\n    break;\n}\n", "the case does not start its line"),
        ("switch (x) {\n  case 1:\n    break; }\n", "the brace does not start its line"),
        ("switch (x) {\n  case 1:\n    break;\n  /* end */ }\n", "a comment before the brace"),
    ]
    for text, label in refused:
        Assertion.eq(_fix(fixer, text, 1, 1), text, label)
    Assertion.eq(_fix(fixer, "let a = 1;\n", 1, 1), "let a = 1;\n", "no switch at the position")


def _context(text: str, line: int, column: int) -> FixContext:
    """
        Fix context of a diagnostic at a position.

        Parameters
        ----------
        text : str
            The TypeScript text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.

        Returns
        ----------
        FixContext
            The context.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    return FixContext(source(text), None, diagnostic, MappingProxyType({}))


def _apply(text: str, edits: tuple[Edit, ...]) -> str:
    """
        Text after some edits.

        Parameters
        ----------
        text : str
            The text.
        edits : tuple[Edit, ...]
            The edits.

        Returns
        ----------
        str
            The edited text.
    """
    for edit in sorted(edits, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def JT_strict_equality() -> None:
    """
        typescript:strict_equality (plan 28, T-80) is safe when both operands have one provable primitive type
        (`typeof x`, literals of one type): the tree proof accepts it and a second pass proposes nothing. Any other
        comparison gets no safe edit but an unsafe fallback (C4) whose own proof accepts only the operator change.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: StrictEquality = StrictEquality()
    safe: list[tuple[str, int, int, str]] = [
        ("if (typeof a == 'string') {}\n", 1, 14, "if (typeof a === 'string') {}\n"),
        ("if (typeof a != typeof b) {}\n", 1, 14, "if (typeof a !== typeof b) {}\n"),
        ("const c = 1 == -2;\n", 1, 13, "const c = 1 === -2;\n"),
        ("const c = ('a') != `b${d}`;\n", 1, 17, "const c = ('a') !== `b${d}`;\n"),
    ]
    for before, line, column, expected in safe:
        after: str = _fix(fixer, before, line, column)
        Assertion.eq(after, expected, f"safe: {before.strip()}")
        Assertion(_proven(fixer, before, after), f"tree proof of {before.strip()}")
        Assertion.eq(fixer.fallback(_context(before, line, column)), (), f"no fallback for {before.strip()}")
        Assertion.eq(_fix(fixer, after, line, column), after, f"idempotent: {before.strip()}")
    unsafe: list[tuple[str, int, int, str]] = [
        ("if (a == b && c != d) {}\n", 1, 7, "if (a === b && c != d) {}\n"),
        ("if (a == b && c != d) {}\n", 1, 17, "if (a == b && c !== d) {}\n"),
        ("const c = 1 == '1';\n", 1, 13, "const c = 1 === '1';\n"),
        ("const c = typeof a == b;\n", 1, 20, "const c = typeof a === b;\n"),
    ]
    for before, line, column, expected in unsafe:
        context: FixContext = _context(before, line, column)
        Assertion.eq(fixer.propose(context), (), f"no safe edit: {before.strip()}")
        after = _apply(before, fixer.fallback(context))
        Assertion.eq(after, expected, f"fallback: {before.strip()}")
        Assertion(fixer.fallback_proof(context, after), f"fallback proof: {before.strip()}")
    context = _context("if (a == b) {}\n", 1, 7)
    Assertion(not fixer.fallback_proof(context, "if (a === c) {}\n"), "the proof refuses another change")
    Assertion(not fixer.fallback_proof(context, "if (a === b {}\n"), "the proof refuses a new error")
    Assertion.eq(fixer.fallback(_context("if (a == b) {}\n", 1, 1)), (), "no operator at the position")


def JT_unsafe_fixers() -> None:
    """
        The unsafe fixers: braces around a body (same line and next line), `new` before an error class, and the
        removal of `!!`; each, and strict equality, proposes nothing where its construct is absent.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix(AddBraces(), "if (a)\n  b();\n", 2, 3), "if (a) {\n  b();\n}\n", "body on the next line")
    Assertion.eq(_fix(AddBraces(), "for (;;) x();\n", 1, 10), "for (;;) { x(); }\n", "body on the header line")
    Assertion.eq(_fix(AddBraces(), "do x(); while (a);\n", 1, 4), "do { x(); } while (a);\n", "do")
    Assertion.eq(_fix(ErrorNew(), "throw Error('x');\n", 1, 7), "throw new Error('x');\n", "new")
    Assertion.eq(_fix(RemoveDoubleNegation(), "if (!!x) {}\n", 1, 5), "if (x) {}\n", "!!")
    for fixer in (AddBraces(), StrictEquality(), ErrorNew(), RemoveDoubleNegation()):
        Assertion.eq(_fix(fixer, "const a = 1;\n", 1, 7), "const a = 1;\n", f"{fixer.kind}: nothing to fix")

def JT_add_braces_trailing_comments() -> None:
    """
        `add_braces` puts the closing brace after the comments that end the body's last line (`//` and one-line block
        comments), before a block comment that runs over a line break, and the result is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "function f(x: number): void {\n  if (x > 1)\n    console.log(x);  // big\n}\n"
    once: str = _fix(AddBraces(), text, 3, 5)
    Assertion.eq(once, "function f(x: number): void {\n  if (x > 1) {\n    console.log(x);  // big\n  }\n}\n", "line comment")
    Assertion.eq(_fix(AddBraces(), once, 3, 5), once, "idempotent")
    Assertion.eq(_fix(AddBraces(), "if (a)\n  b(); /* x */ // y\nc();\n", 2, 3), "if (a) {\n  b(); /* x */ // y\n}\nc();\n", "block then line comment")
    Assertion.eq(_fix(AddBraces(), "if (a)\n  b(); /* x\n  y */\n", 2, 3), "if (a) {\n  b();\n} /* x\n  y */\n", "block comment over two lines")
    Assertion.eq(_fix(AddBraces(), "if (a)\n  b() // why\nelse\n  c();\n", 2, 3), "if (a) {\n  b() // why\n}\nelse\n  c();\n", "no semicolon, else")


def JT_wrap_error() -> None:
    """
        `wrap_error` wraps a thrown string or template, and the message of `Promise.reject` and of the `reject` of an
        executor, in `new Error(...)`; a second pass proposes nothing; the `google` preset loses the finding and gains
        none.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: WrapError = WrapError()
    before: str = "/** Fails. */\nexport function fail(code: number): never {\n  throw `failed ${code}`;\n}\n"
    after: str = fix_text(fixer, before, 3, 9)
    Assertion.eq(after, "/** Fails. */\nexport function fail(code: number): never {\n  throw new Error(`failed ${code}`);\n}\n", "template thrown")
    Assertion.eq(fix_text(fixer, after, 3, 9), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-K11")
    Assertion.eq(fix_text(fixer, "Promise.reject('x');\n", 1, 16), "Promise.reject(new Error('x'));\n", "Promise.reject")
    executor: str = "new Promise((resolve, reject) => {\n  reject('late');\n});\n"
    Assertion.eq(fix_text(fixer, executor, 2, 10), "new Promise((resolve, reject) => {\n  reject(new Error('late'));\n});\n", "reject of an executor")


def JT_wrap_error_refusals() -> None:
    """
        `wrap_error` leaves alone a shadowed `Error`, a tagged template, a value that is not a string or template (an
        object literal), and a position without a value.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: WrapError = WrapError()
    cases: list[tuple[str, int, int, str]] = [
        ("class Error {}\nthrow 'x';\n", 2, 7, "shadowed Error"),
        ("function f(Error: unknown) {\n  throw 'x';\n}\n", 2, 9, "Error parameter"),
        ("throw tag`x`;\n", 1, 10, "tagged template"),
        ("throw {code: 1};\n", 1, 7, "object literal"),
        ("const a = 1;\n", 1, 7, "nothing at the position"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(fixer, text, line, column), text, label)


def JT_remove_statement() -> None:
    """
        `remove_statement` removes a `debugger` statement with its line, or with the spaces after it when code shares
        the line, writes `{}` for the whole body of an `if` or a label, refuses a comment inside the statement and a
        removal that changes semicolon insertion, and a second pass proposes nothing; the `google` preset loses the
        finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: RemoveStatement = RemoveStatement()
    before: str = "/** Checks. */\nexport function check(value: number): number {\n  debugger;\n  return value * 2;\n}\n"
    after: str = fix_text(fixer, before, 3, 3)
    Assertion.eq(after, "/** Checks. */\nexport function check(value: number): number {\n  return value * 2;\n}\n", "line removed")
    Assertion.eq(fix_text(fixer, after, 3, 3), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-X10")
    Assertion.eq(fix_text(fixer, "a(); debugger; b();\n", 1, 6), "a(); b();\n", "code on the line")
    Assertion.eq(fix_text(fixer, "a(); debugger;\n", 1, 6), "a();\n", "last on the line")
    Assertion.eq(fix_text(fixer, "debugger; // why\n", 1, 1), "// why\n", "trailing comment kept")
    Assertion.eq(fix_text(fixer, "if (a) debugger;\n", 1, 8), "if (a) {}\n", "body of an if")
    Assertion.eq(fix_text(fixer, "here: debugger;\n", 1, 7), "here: {}\n", "body of a label")
    for text, line, column, label in (("debugger /* why */;\n", 1, 1, "comment inside"), ("a\ndebugger\n(x)\n", 2, 1, "semicolon insertion"),
                                      ("const a = 1;\n", 1, 1, "nothing at the position")):
        Assertion.eq(fix_text(fixer, text, line, column), text, label)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.code: the function, expression and control-flow fixers (plan 27, section 8).
JTT_TYPESCRIPT_UNITS_Fixers_Code: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Code.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Code.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Code))
