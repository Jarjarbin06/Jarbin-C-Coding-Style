from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit
from jccs_typescript.fixers import layout as fixers
from jccs_typescript.primitives import layout
from jccs_typescript.primitives.comments import TsCommentForm
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import analyse, source, suite_exit_code


# The verifier the fixes must satisfy.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()

# Most fix passes before a fix is said not to converge.
MAX_PASSES: int = 50

# Issue function of a primitive: `(unit, parameters) -> list[Issue]`.
IssueFunction = Callable[[Any, Mapping[str, Any]], list[layout.Issue]]


def _context(text: str, path: str, issue: layout.Issue, parameters: Mapping[str, Any]) -> Any:
    """
        Fix context of the diagnostic of an issue (the attributes a fixer reads).

        Parameters
        ----------
        text : str
            Text of the file.
        path : str
            Relative path.
        issue : layout.Issue
            The issue the diagnostic comes from.
        parameters : Mapping[str, Any]
            Parameters of the check.

        Returns
        ----------
        Any
            The context.
    """
    diagnostic: SimpleNamespace = SimpleNamespace(location=SimpleNamespace(line=issue.line, column=issue.column), data={"value": issue.value})
    return SimpleNamespace(source=source(text, path), diagnostic=diagnostic, parameters=dict(parameters), unit=None)


def _apply(text: str, edits: tuple[Edit, ...]) -> str:
    """
        Text after some edits.

        Parameters
        ----------
        text : str
            The text.
        edits : tuple[Edit, ...]
            Sorted, non-overlapping edits.

        Returns
        ----------
        str
            The edited text.
    """
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _fix(fixer: Any, function: IssueFunction, primitive: Any, text: str, path: str = "sample.ts", **parameters: Any) -> str:
    """
        Fix every issue of a primitive with a fixer, one diagnostic at a time, as `jccs check --fix` passes do. Each
        step must hold the proof the fixer declares; the fixed text must have no issue left the fixer can fix, and the
        fixer must propose nothing more (idempotence).

        Parameters
        ----------
        fixer : Any
            The fixer.
        function : IssueFunction
            Issue function of the primitive.
        primitive : Any
            The primitive class.
        text : str
            Text to fix.
        path : str
            Relative path.
        **parameters : Any
            Parameters of the check.

        Returns
        ----------
        str
            The fixed text.
    """
    bound: dict[str, Any] = layout.merged(primitive.parameters, parameters)
    for _ in range(MAX_PASSES):
        issues: list[layout.Issue] = function(analyse(text, path), bound)
        for issue in issues:
            edits: tuple[Edit, ...] = fixer.propose(_context(text, path, issue, parameters))
            if edits:
                fixed: str = _apply(text, edits)
                reason: str | None = VERIFIER.prove(analyse(text, path), analyse(fixed, path), proof_of(fixer))
                Assertion.eq(reason, None, f"{fixer.kind} keeps its {proof_of(fixer)} proof")
                text = fixed
                break
        else:
            for issue in issues:
                Assertion.eq(fixer.propose(_context(text, path, issue, parameters)), (), f"{fixer.kind} is idempotent")
            return text
    raise AssertionError(f"{fixer.kind} did not converge")


# ---------------------------------------------------------------------------
# Declarations
# ---------------------------------------------------------------------------

def JT_fixer_declarations() -> None:
    """
        Every fixer of the family fixes `typescript` and declares its proof (plan 27, section 8).

        Returns
        ----------
        None
            Nothing.
    """
    proofs: dict[str, str] = {fixer.kind: proof_of(fixer) for fixer in fixers.FIXERS}
    Assertion.eq(proofs, {
        "reindent": "tree", "place_braces": "whitespace", "fix_spacing": "whitespace", "fix_blank_lines": "whitespace", "requote": "tree",
        "normalize_escapes": "tree", "number_prefix": "tree", "insert_semicolons": "tree", "remove_semicolons": "tree", "add_class_semicolon": "tree",
        "arrow_parens": "tree", "normalize_whitespace": "tree", "reindent_comment": "tree", "join_continuations": "tree",
    }, "kinds and proofs")
    Assertion.eq((fixers.Reindent.whitespace_edits, fixers.ReindentComment().proof), (True, "tree"), "reindent edits stay whitespace")
    Assertion.eq({fixer.languages for fixer in fixers.FIXERS}, {("typescript",)}, "languages")
    Assertion.eq(all(fixer.description for fixer in fixers.FIXERS), True, "descriptions")


# ---------------------------------------------------------------------------
# Whitespace-proven fixers
# ---------------------------------------------------------------------------

def JT_reindent() -> None:
    """
        `typescript:reindent` sets the expected indentation of statement and member lines and of the closing brackets
        that start a line (like the line of their opening bracket); continuation lines keep theirs. The fix keeps the
        whitespace proof and is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A {\n  m(): void {\n    if (a) {\n\tb(1,\n\t  2);\n    }\n  }\n}\n"
    fixed: str = _fix(fixers.Reindent(), layout.indentation_issues, layout.Indentation, text)
    Assertion.eq(fixed, "class A {\n    m(): void {\n        if (a) {\n            b(1,\n\t  2);\n        }\n    }\n}\n", "reindented")
    literals: str = "const o = {\n  a: [\n    1,\n      ],\n    };\nenum E {\n  A,\n  }\nif (a) {\n  b();\n  } else {\n  c();\n    }\n"
    fixed = _fix(fixers.Reindent(), layout.indentation_issues, layout.Indentation, literals)
    Assertion.eq(fixed, "const o = {\n  a: [\n    1,\n  ],\n};\nenum E {\n    A,\n}\nif (a) {\n    b();\n} else {\n    c();\n}\n", "closing brackets")

def JT_reindent_comments() -> None:
    """
        `typescript:reindent` indents an own-line `//` comment and a JSDoc like the statement or member that follows
        them, a multi-line JSDoc as a whole (plan 28, T-82); comments before a closing bracket, `case` or `default`,
        trailing comments and `/* */` comments are not reported; a JSDoc whose lines cannot shift is reported without a
        fix. Every step holds the tree proof and a second pass proposes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f(v: number[]): number {\n    let t = 0;\n      // Misplaced.\n    for (const x of v) {\n  // Low.\n        t += x;\n    }\n"
                 "      /**\n         * Doc.\n         */\n    return t;\n}\n")
    fixed: str = _fix(fixers.Reindent(), layout.indentation_issues, layout.Indentation, text)
    Assertion.eq(fixed, ("function f(v: number[]): number {\n    let t = 0;\n    // Misplaced.\n    for (const x of v) {\n        // Low.\n        t += x;\n    }\n"
                         "    /**\n       * Doc.\n       */\n    return t;\n}\n"), "comments reindented")
    deeper: str = "class A {\n/**\n * Doc.\n *\n */\n    m(): void {}\n}\n"
    Assertion.eq(_fix(fixers.Reindent(), layout.indentation_issues, layout.Indentation, deeper),
                 "class A {\n    /**\n     * Doc.\n     *\n     */\n    m(): void {}\n}\n", "a JSDoc moved right, blank lines kept")
    kept: str = ("function f(x: number): void {\n    g();\n      // before the brace\n}\nswitch (x) {\n    case 1:\n        g();\n          // before case\n"
                 "    case 2:\n}\ng(); // trailing\n  /* block */\ng();\n")
    Assertion.eq(layout.indentation_issues(analyse(kept), layout.merged(layout.Indentation.parameters, {})), [], "not reported")
    tabbed: str = "function f(): void {\n  /**\n\t * Doc.\n   */\n    g();\n}\n"
    issues: list[layout.Issue] = layout.indentation_issues(analyse(tabbed), layout.merged(layout.Indentation.parameters, {}))
    Assertion.eq([(issue.line, issue.edits) for issue in issues], [(2, ())], "a JSDoc with a tab is reported without a fix")


def JT_normalize_whitespace() -> None:
    """
        `typescript:normalize_whitespace` (plan 28, T-01) replaces every forbidden whitespace character of the line of
        the diagnostic: a tab of the indentation by two spaces, other characters in code by one space, characters in a
        string or an untagged template by their escape. Every step holds the tree proof and a second pass proposes
        nothing.

        Returns
        ----------
        None
            Nothing.
    """
    def issues(unit: Any, parameters: Mapping[str, Any]) -> list[layout.Issue]:
        """
            Whitespace issues of a unit.

            Parameters
            ----------
            unit : Any
                The unit.
            parameters : Mapping[str, Any]
                Parameters of `typescript:characters`.

            Returns
            ----------
            list[layout.Issue]
                The issues.
        """
        return layout.character_issues(unit.source, parameters)

    fixer: Any = fixers.NormalizeWhitespace()
    text: str = "function f(a: number): number {\n\treturn a +\u00a0a;\n}\nconst s = 'a\tb' + `c\td${s}e\tf`;\n"
    Assertion.eq(_fix(fixer, issues, layout.Characters, text, check=("whitespace",)),
                 "function f(a: number): number {\n  return a + a;\n}\nconst s = 'a\\tb' + `c\\td${s}e\\tf`;\n", "code, string and template")
    commented: str = "// A no-break space.\nconst s = 'a\u00a0b\u3000';\n"
    Assertion.eq(_fix(fixer, issues, layout.Characters, commented, check=("whitespace",)),
                 "// A no-break space.\nconst s = 'a\\u00a0b\\u3000';\n", "a commented non-ASCII escape")
    Assertion.eq(_fix(fixer, issues, layout.Characters, "\t\tg();\n", check=("whitespace",), allowed_whitespace=("space", "tab")), "\t\tg();\n", "allowed tab")


def JT_normalize_whitespace_refusals() -> None:
    """
        `typescript:normalize_whitespace` proposes nothing for a line that holds a forbidden character in a comment,
        JSX text, a JSX attribute string, a regular expression or a tagged template, a non-ASCII character in a string
        without a comment near it, nor when the check does not look at whitespace.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: Any = fixers.NormalizeWhitespace()
    refused: list[tuple[str, str, str]] = [
        ("\tg(); // a\tb\n", "sample.ts", "a comment on the line"),
        ("const v = <p>a\tb</p>;\n", "a.tsx", "JSX text"),
        ("const v = <p title=\"a\tb\" />;\n", "a.tsx", "a JSX attribute"),
        ("const r = /a\tb/;\n", "sample.ts", "a regular expression"),
        ("const t = tag`a\tb`;\n", "sample.ts", "a tagged template"),
        ("const s = 'a\u00a0b';\n", "sample.ts", "a non-ASCII escape without a comment"),
    ]
    for text, path, label in refused:
        issue: layout.Issue = layout.character_issues(source(text, path), layout.merged(layout.Characters.parameters, {"check": ("whitespace",)}))[0]
        Assertion.eq(fixer.propose(_context(text, path, issue, {"check": ("whitespace",)})), (), label)
    text = "\tg();\n"
    issue = layout.Issue(1, 1, "whitespace")
    Assertion.eq(fixer.propose(_context(text, "sample.ts", issue, {"check": ("encoding",)})), (), "the check does not look at whitespace")


def JT_normalize_whitespace_fallback() -> None:
    """
        `typescript:normalize_whitespace` has an unsafe fallback (plan 28, C4 and T-01) for a line whose characters sit
        in comments and in code whitespace only: the characters of the comments become spaces too, and its proof
        (`comments_proof`) holds; a line with a string to escape as well gets no fallback, nor a regular expression.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: Any = fixers.NormalizeWhitespace()
    text: str = "\tg(); // a\tb\n"
    issue: layout.Issue = layout.Issue(1, 1, "whitespace")
    context: Any = _context(text, "sample.ts", issue, {"check": ("whitespace",)})
    Assertion.eq(fixer.propose(context), (), "no safe edit")
    after: str = _apply(text, fixer.fallback(context))
    Assertion.eq(after, "  g(); // a b\n", "fallback")
    Assertion(fixer.fallback_proof(context, after), "fallback proof")
    Assertion(not fixer.fallback_proof(context, "  h(); // a b\n"), "the proof refuses a code change")
    for refused, label in (("\tg('\t'); // a\tb\n", "a string as well"), ("const r = /a\tb/; // c\td\n", "a regular expression")):
        Assertion.eq(fixer.fallback(_context(refused, "sample.ts", issue, {"check": ("whitespace",)})), (), label)


def JT_reindent_comment() -> None:
    """
        `typescript:reindent_comment` (plan 28, T-02) indents an own-line comment like the code line that follows it,
        a multi-line JSDoc as a whole; every step holds the tree proof and a second pass proposes nothing. Refused: a
        multi-line `/* */` comment, a comment inside JSX, a JSDoc whose lines cannot shift, another check.

        Returns
        ----------
        None
            Nothing.
    """
    def issues(unit: Any, parameters: Mapping[str, Any]) -> list[layout.Issue]:
        """
            Comment indentation issues of a unit (`typescript:comment_form`, check `indent`).

            Parameters
            ----------
            unit : Any
                The unit.
            parameters : Mapping[str, Any]
                Parameters (unused).

            Returns
            ----------
            list[layout.Issue]
                The issues, at the comment.
        """
        return [layout.Issue(token.line, token.column, "indent") for token in unit.tokens
                if token.kind in ("comment", "jsdoc") and TsCommentForm._indent_issue(unit.tokens, token) is not None]

    fixer: Any = fixers.ReindentComment()
    text: str = "function f(): void {\n// Low.\n  g();\n      /**\n       * Doc.\n       */\n  h();\n}\n"
    Assertion.eq(_fix(fixer, issues, TsCommentForm, text, check="indent"),
                 "function f(): void {\n  // Low.\n  g();\n  /**\n   * Doc.\n   */\n  h();\n}\n", "reindented")
    refused: list[tuple[str, str, str]] = [
        ("function f(): void {\n    /* a\n       b */\n  g();\n}\n", "sample.ts", "a multi-line block comment"),
        ("const v = (\n  <div>\n    {\n        // c\n      x}\n  </div>\n);\n", "a.tsx", "a comment inside JSX"),
        ("function f(): void {\n      /**\n * Doc.\n   */\n  g();\n}\n", "sample.ts", "a JSDoc line with too few spaces"),
    ]
    for before, path, label in refused:
        found: list[layout.Issue] = issues(analyse(before, path), {})
        Assertion.eq(len(found), 1, f"{label}: reported")
        Assertion.eq(fixer.propose(_context(before, path, found[0], {"check": "indent"})), (), label)
    simple: str = "function f(): void {\n// Low.\n  g();\n}\n"
    Assertion.eq(fixer.propose(_context(simple, "sample.ts", layout.Issue(2, 1, "indent"), {"check": "boxes"})), (), "another check")


def JT_place_braces() -> None:
    """
        `typescript:place_braces` joins a brace to its header and moves `else` to its own line; a comment between the
        header and the brace leaves the brace in place.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "function f()\n{\n    if (a)\n    {\n    } else {\n    }\n    if (b) // why\n    {\n    }\n}\n"
    fixed: str = _fix(fixers.PlaceBraces(), layout.brace_placement_issues, layout.BracePlacement, text, **{"else": "next_line"})
    Assertion.eq(fixed, "function f() {\n    if (a) {\n    }\n    else {\n    }\n    if (b) // why\n    {\n    }\n}\n", "braces")


def JT_fix_spacing() -> None:
    """
        `typescript:fix_spacing` removes spaces inside parentheses and after `...`, puts one space after separators and
        attaches the generator `*` to its keyword.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "function *g( a:number,b: string ) {\n    yield *f(... a);\n    for (let i = 0;i < 1;  i++) {}\n}\n"
    fixed: str = _fix(fixers.FixSpacing(), layout.spacing_issues, layout.Spacing, text, inside_parens="none", after_separators="one", spread="attached",
                      generator_star="keyword")
    Assertion.eq(fixed, "function* g(a: number, b: string) {\n    yield* f(...a);\n    for (let i = 0; i < 1; i++) {}\n}\n", "spacing")


def JT_fix_blank_lines() -> None:
    """
        `typescript:fix_blank_lines` sets one blank line between file sections and around methods, removes blank lines
        at the edges of function bodies, runs of them, and blank lines after decorators.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("/** @fileoverview F. */\nimport {a} from './a';\n\n\nclass A {\n  @D()\n\n  x = 1;\n  constructor() {}\n  m() {\n\n    a();\n\n\n"
                 "    a();\n\n  }\n}\n")
    fixed: str = _fix(fixers.FixBlankLines(), layout.blank_line_issues, layout.BlankLines, text, file_sections="one", between_methods="one",
                      around_constructor="one", function_edges="forbid", max_consecutive_in_functions=1, after_decorator="forbid")
    Assertion.eq(fixed, ("/** @fileoverview F. */\n\nimport {a} from './a';\n\nclass A {\n  @D()\n  x = 1;\n\n  constructor() {}\n\n  m() {\n    a();\n\n"
                         "    a();\n  }\n}\n"), "blank lines")


def JT_whitespace_fixers_keep_asi() -> None:
    """
        Whitespace fixes never change automatic semicolon insertion: a blank-line fix keeps one line break, and the
        whitespace proof refuses an edit that joins a `return` to its value.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "function f() {\n  return\n\n\n  x;\n}\n"
    fixed: str = _fix(fixers.FixBlankLines(), layout.blank_line_issues, layout.BlankLines, text, max_consecutive_in_functions=1)
    Assertion.eq(fixed, "function f() {\n  return\n\n  x;\n}\n", "one line break kept")
    joined: str = "function f() {\n  return x;\n}\n"
    Assertion.eq(VERIFIER.prove(analyse(text), analyse(joined), "whitespace") is not None, True, "joining refused")


# ---------------------------------------------------------------------------
# Tree-proven fixers
# ---------------------------------------------------------------------------

def JT_requote() -> None:
    """
        `typescript:requote` changes the quotes and the escapes of the quotes; the cooked value stays; JSX attribute
        strings are never changed.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = \"x\";\nlet b = \"it's\";\nlet c = \"\\\"q\\\" \\n\";\n"
    Assertion.eq(_fix(fixers.Requote(), layout.quote_issues, layout.Quotes, text), "let a = 'x';\nlet b = \"it's\";\nlet c = '\"q\" \\n';\n", "single")
    core: str = _fix(fixers.Requote(), layout.quote_issues, layout.Quotes, "let a = 'say \"hi\" it\\'s';\n", style="double", avoid_escape=False)
    Assertion.eq(core, "let a = \"say \\\"hi\\\" it's\";\n", "double")
    jsx: str = "const v = <a href=\"x\" title='y' />;\n"
    Assertion.eq(_fix(fixers.Requote(), layout.quote_issues, layout.Quotes, jsx, "a.tsx", style="double", skip_jsx_attributes=False),
                 "const v = <a href=\"x\" title=\"y\" />;\n", "JSX attribute quotes swapped")
    Assertion.eq(_fix(fixers.Requote(), layout.quote_issues, layout.Quotes, jsx, "a.tsx", style="double"), jsx, "JSX attributes skipped by default")
    kept: str = "const v = <a title='say \"hi\"' alt=\"\\n\" />;\n"
    Assertion.eq(_fix(fixers.Requote(), layout.quote_issues, layout.Quotes, kept, "a.tsx", style="double", avoid_escape=False, skip_jsx_attributes=False),
                 kept, "a JSX value that holds the wanted quote has no escape: kept")
    Assertion.eq(_fix(fixers.Requote(), layout.quote_issues, layout.Quotes, kept, "a.tsx", avoid_escape=False, skip_jsx_attributes=False),
                 "const v = <a title='say \"hi\"' alt='\\n' />;\n", "backslashes of a JSX value are kept as written")


def JT_normalize_escapes_and_numbers() -> None:
    """
        `typescript:normalize_escapes` writes special escapes; `typescript:number_prefix` lowers the radix prefix;
        neither touches what it does not fix.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = '\\x0a\\u{27}\\101' + `\\u005c${b}`;\n"
    Assertion.eq(_fix(fixers.NormalizeEscapes(), layout.string_escape_issues, layout.StringEscapes, text, check=layout.ESCAPE_CHECKS),
                 "let a = '\\n\\'\\x41' + `\\\\${b}`;\n", "escapes")
    numbers: str = "let n = 0XFF + 0O17 + 0B1n + 017;\n"
    Assertion.eq(_fix(fixers.NumberPrefix(), layout.number_issues, layout.NumberLiterals, numbers, check=layout.NUMBER_CHECKS),
                 "let n = 0xFF + 0o17 + 0b1n + 0o17;\n", "prefixes")


def JT_semicolon_fixers() -> None:
    """
        `typescript:insert_semicolons`, `typescript:add_class_semicolon` and `typescript:remove_semicolons`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "import x from 'x'\nlet a = 1 // c\nfunction f() { return 1 }\ndo a++; while (a < 3)\nthrow a"
    Assertion.eq(_fix(fixers.InsertSemicolons(), layout.semicolon_issues, layout.Semicolons, text, asi="forbid"),
                 "import x from 'x';\nlet a = 1; // c\nfunction f() { return 1; }\ndo a++; while (a < 3);\nthrow a;", "insert")
    Assertion.eq(_fix(fixers.AddClassSemicolon(), layout.semicolon_issues, layout.Semicolons, "const C = class {}\n", after_class_expression_statement="require"),
                 "const C = class {};\n", "class expression")
    classes: str = "class A {\n  m() {};\n  n() {} ;\n}\n;\nexport class B {};\n"
    Assertion.eq(_fix(fixers.RemoveSemicolons(), layout.semicolon_issues, layout.Semicolons, classes, after_class_declaration="forbid", between_methods="forbid"),
                 "class A {\n  m() {}\n  n() {}\n}\nexport class B {}\n", "remove")


def JT_arrow_parens_fixer() -> None:
    """
        `typescript:arrow_parens` removes the parentheses of a single plain parameter (a space after `async`), or adds
        them with `always`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "const a = (x) => x;\nconst b = async(y) => y;\nconst c = ( z ) => z;\nconst d = (w: number) => w;\n"
    Assertion.eq(_fix(fixers.ArrowParensFixer(), layout.arrow_paren_issues, layout.ArrowParens, text),
                 "const a = x => x;\nconst b = async y => y;\nconst c = z => z;\nconst d = (w: number) => w;\n", "as_needed")
    Assertion.eq(_fix(fixers.ArrowParensFixer(), layout.arrow_paren_issues, layout.ArrowParens, "const a = async x => x;\n", single_parameter="always"),
                 "const a = async (x) => x;\n", "always")


def JT_fixers_refuse_other_issues() -> None:
    """
        A fixer proposes nothing for a diagnostic it does not fix (another kind of issue, or no issue at the position),
        and nothing when its primitive has no fix for the issue.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = 017n;\n"
    issue: layout.Issue = layout.number_issues(analyse(text), layout.merged(layout.NumberLiterals.parameters, {"check": ("leading_zero",)}))[0]
    Assertion.eq(fixers.NumberPrefix().propose(_context(text, "sample.ts", issue, {"check": ("leading_zero",)})), (), "a BigInt with a leading zero has no fix")
    moved: layout.Issue = layout.Issue(9, 9, "quote")
    Assertion.eq(fixers.Requote().propose(_context("let a = \"x\";\n", "sample.ts", moved, {})), (), "no issue at the position")
    semicolon: str = "const C = class {}\n"
    found: layout.Issue = layout.semicolon_issues(analyse(semicolon), layout.merged(layout.Semicolons.parameters, {"asi": "forbid"}))[0]
    Assertion.eq(fixers.RemoveSemicolons().propose(_context(semicolon, "sample.ts", found, {"asi": "forbid"})), (), "remove does not insert")


# ---------------------------------------------------------------------------
# Plan 28, milestone M4 (T-04 to T-07)
# ---------------------------------------------------------------------------

def _edits_of(function: IssueFunction, primitive: Any, text: str, value: str, path: str = "sample.ts", **parameters: Any) -> list[tuple[tuple[int, int, str], ...]]:
    """
        Edits of every issue of one kind of a primitive on a text.

        Parameters
        ----------
        function : IssueFunction
            Issue function of the primitive.
        primitive : Any
            The primitive class.
        text : str
            The text.
        value : str
            Kind of issue kept.
        path : str
            Relative path.
        **parameters : Any
            Parameters of the check.

        Returns
        ----------
        list[tuple[tuple[int, int, str], ...]]
            The edits of each issue, in order.
    """
    bound: dict[str, Any] = layout.merged(primitive.parameters, parameters)
    return [issue.edits for issue in function(analyse(text, path), bound) if issue.value == value]


def JT_leading_zeros() -> None:
    """
        `typescript:number_prefix` removes a leading zero (`TSGOOGLE-P5`, plan 28 T-04): a legacy octal literal gets
        `0o`, `00` becomes `0`, a decimal one loses its zeros; each step keeps the tree proof (same value) and the fix is
        idempotent. A BigInt is refused.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let n = [010, 00, 000, 08, 09.5, 0089, 08e1, 0755];\n"
    Assertion.eq(_fix(fixers.NumberPrefix(), layout.number_issues, layout.NumberLiterals, text, check=("leading_zero",)),
                 "let n = [0o10, 0, 0, 8, 9.5, 89, 8e1, 0o755];\n", "leading zeros")
    Assertion.eq(_edits_of(layout.number_issues, layout.NumberLiterals, "let n = 017n;\n", "leading_zero", check=("leading_zero",)), [()], "BigInt refused")


def JT_legacy_octal_escapes() -> None:
    """
        `typescript:normalize_escapes` rewrites a legacy octal escape at the same value (`TSGOOGLE-B4`, plan 28 T-05):
        the special escape when one exists, `\\0` only when no digit follows, else `\\xHH`; `\\8` becomes `8`. Refused:
        an escape above `\\377` (JavaScript reads two digits there), a digit that would follow `\\0`, and tagged
        templates (not reported).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let s = '\\101\\012\\08\\8\\47\\377\\00';\n"
    Assertion.eq(_fix(fixers.NormalizeEscapes(), layout.string_escape_issues, layout.StringEscapes, text, check=("legacy_octal",)),
                 "let s = '\\x41\\n\\x0088\\'\\xff\\0';\n", "octal escapes")
    Assertion.eq(_edits_of(layout.string_escape_issues, layout.StringEscapes, "let s = '\\400';\n", "legacy_octal", check=("legacy_octal",)), [()],
                 "above \\377 refused")
    Assertion.eq(_edits_of(layout.string_escape_issues, layout.StringEscapes, "let s = '\\0\\8';\n", "legacy_octal", check=("legacy_octal",)), [()],
                 "digit after \\0 refused")
    Assertion.eq(_edits_of(layout.string_escape_issues, layout.StringEscapes, "let s = String.raw`\\101`;\n", "legacy_octal", check=("legacy_octal",)), [],
                 "tagged template not reported")


def JT_printable_escapes() -> None:
    """
        `typescript:normalize_escapes` writes a printable non-ASCII character instead of its escape (`TSGOOGLE-B5`,
        plan 28 T-06), a UTF-16 surrogate pair written as two escapes as one character (the TS3 normalisation of the
        tree proof). Refused: combining marks, variation selectors, and a file that is not valid UTF-8.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let s = '\\u03bcs\\xe9' + `\\u{1F600}\\ud83d\\ude00`;\n"
    Assertion.eq(_fix(fixers.NormalizeEscapes(), layout.string_escape_issues, layout.StringEscapes, text, check=("printable_non_ascii",)),
                 "let s = '\u03bcs\xe9' + `\U0001F600\U0001F600`;\n", "characters")
    pair: list[layout.Issue] = layout.string_escape_issues(analyse("let s = '\\ud83d\\ude00';\n"), layout.merged(layout.StringEscapes.parameters,
                                                                                                                 {"check": layout.ESCAPE_CHECKS}))
    Assertion.eq([(issue.value, issue.data["character"]) for issue in pair], [("printable_non_ascii", "U+1F600")], "a pair is one character")
    for escape in ("\\u0301", "\\ufe0f"):
        Assertion.eq(_edits_of(layout.string_escape_issues, layout.StringEscapes, f"let s = 'e{escape}';\n", "printable_non_ascii", check=("printable_non_ascii",)),
                     [()], f"{escape} refused")
    invalid: bytes = b"let s = '\\xe9'; // \xff\n"
    bound: dict[str, Any] = layout.merged(layout.StringEscapes.parameters, {"check": ("printable_non_ascii",)})
    Assertion.eq([issue.edits for issue in layout.string_escape_issues(analyse(invalid), bound)], [()], "invalid UTF-8 refused")


def JT_join_continuations() -> None:
    """
        `typescript:join_continuations` removes the backslash and the line break of a line continuation in a string or
        an untagged template (`TSGOOGLE-P2`, plan 28 T-07); the cooked value is the same (tree proof) and the fix is
        idempotent. A tagged template is reported without an edit.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let s = 'a \\\n  b';\nlet t = `x \\\r\n y`;\n"
    Assertion.eq(_fix(fixers.JoinContinuations(), layout.string_escape_issues, layout.StringEscapes, text, check=("line_continuation",)),
                 "let s = 'a   b';\nlet t = `x  y`;\n", "joined")
    Assertion.eq(_edits_of(layout.string_escape_issues, layout.StringEscapes, "let t = tag`x \\\n y`;\n", "line_continuation", check=("line_continuation",)), [()],
                 "tagged template refused")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the layout fixers (plan 27, section 8).
JTT_TYPESCRIPT_UNITS_Fixers_Layout: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Layout.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Layout.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Layout))
