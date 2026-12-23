from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.primitives.comments import (
    PRIMITIVES, ScanContext, TsCallComments, TsCommentDirectives, TsCommentForm, TsJsdoc, TsPrecedingComment,
)
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, corpus, suite_exit_code


def scan(primitive: Any, text: str, path: str = "sample.ts", settings: Mapping[str, Any] | None = None, **parameters: Any) -> list[tuple[int, int, str]]:
    """
        Scan one text with a primitive of the comment family, its parameter defaults overridden by keywords.

        Parameters
        ----------
        primitive : Any
            The primitive.
        text : str
            Content of the file.
        path : str
            Relative path (its name gives the kind).
        settings : Mapping[str, Any] | None
            `[addon:typescript]` values.
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[int, int, str]]
            (line, column, name) of every finding, in order.
    """
    unit: TypeScriptUnit = analyse(text, path)
    selection: Any = SimpleNamespace(target=None, name_matches=lambda name: True)
    context: ScanContext = ScanContext.build(primitive.bound(MappingProxyType(parameters)), selection, MappingProxyType(dict(settings or {})))
    return [(item.line, item.column, item.name or "") for item in primitive.scan(path, unit, context)]


def positions(found: list[tuple[int, int, str]]) -> list[tuple[int, int]]:
    """
        Positions of findings.

        Parameters
        ----------
        found : list[tuple[int, int, str]]
            Findings of `scan`.

        Returns
        ----------
        list[tuple[int, int]]
            (line, column) pairs, in order.
    """
    return [(line, column) for line, column, _ in found]


def JT_declared_primitives() -> None:
    """
        The family declares its five primitives for TypeScript only, with the defaults of the plan.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([primitive.kind for primitive in PRIMITIVES], ["comment_form", "jsdoc", "preceding_comment", "call_comments", "comment_directives"], "kinds")
    for primitive in PRIMITIVES:
        Assertion.eq(primitive.languages, ("typescript",), f"{primitive.kind}: languages")
    Assertion.eq(TsCommentForm().parameter("wrap_indent").default, 4, "wrap_indent default")
    Assertion.eq(TsJsdoc().parameter("redundant").default, ("implements", "enum", "private", "override", "extends", "abstract", "template"), "redundant default")
    Assertion.eq(TsPrecedingComment().parameter("require").default, "jsdoc", "require default")
    Assertion.eq(TsCallComments().parameter("allow_legacy_when_consistent").default, True, "legacy default")
    Assertion.eq(TsCommentDirectives().parameter("forbid").default, ("ts-ignore", "ts-expect-error", "ts-nocheck"), "forbid default")
    Assertion.eq(TsCommentDirectives().parameter("allow_in_tests").default, ("ts-expect-error",), "allow_in_tests default")


def JT_block_comments() -> None:
    """
        `/* */` comments on their own lines are reported; inline ones, JSDoc and tool pragmas (`/* eslint-disable x */`,
        which ESLint reads in block comments only) are not.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "/* Own line. */\nf(/* name= */ 1);\nconst a = 1; /* trailing */\n/**\n * JSDoc.\n */\nconst b = 2;\n  /*\n   * Two lines.\n   */\n"
    Assertion.eq(positions(scan(TsCommentForm(), text, check="block_comments")), [(1, 1), (8, 3)], "block comments")
    pragmas: str = "/* eslint-disable eqeqeq */\nconst c = d == 1;\n/* eslint-enable eqeqeq */\n/* tslint:disable */\n/* jccs: ignore-begin[TSGOOGLE-K20] */\n"
    Assertion.eq(positions(scan(TsCommentForm(), pragmas, check="block_comments")), [], "tool pragmas reported")



def JT_directive_comments() -> None:
    """
        Directive comments are not prose (plan 37, HARDEN-16): a `jccs:` directive, the form the core reports malformed
        (`jccs ignore[...]`) and the ESLint forms are left alone by the block form (TSGOOGLE-J3), box (J4) and indentation
        (J2) checks; a word that only starts with `jccs` is a comment like any other.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f(): void {\n  /* jccs ignore[TSGOOGLE-K20] -- legacy */\n  g();\n    // jccs: ignore[TSGOOGLE-K20] -- legacy\n  g();\n"
                 "      // eslint-disable-next-line eqeqeq\n  g();\n  /* jccsx is not one */\n  g();\n}\n")
    Assertion.eq(positions(scan(TsCommentForm(), text, check="block_comments")), [(8, 3)], "block form")
    Assertion.eq(positions(scan(TsCommentForm(), text, check="indent")), [], "indentation")
    boxed: str = "// jccs: ignore[TSGOOGLE-J4] -- ==========\nlet a;\n"
    Assertion.eq(positions(scan(TsCommentForm(), boxed, check="boxes")), [], "boxes")


def JT_boxes() -> None:
    """
        Lines drawn with characters are boxes; short separators and text are not.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "// *****\n// Text -- more.\n// ---\n/*********\n * Box\n *********/\n/**\n * Fine.\n */\nlet a;\n"
    Assertion.eq(positions(scan(TsCommentForm(), text, check="boxes")), [(1, 1), (4, 1)], "boxes")


def JT_comment_indent() -> None:
    """
        An own-line comment is reported when the code after it starts at another column, never before a closing
        bracket or a `case`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f(x: number): void {\n// Bad.\n  g(x);\n  // Good.\n  g(x);\n    // Before the brace.\n}\n"
                 "switch (1) {\n  case 1:\n    g(1);\n    // Next case.\n  case 2:\n}\n")
    Assertion.eq(positions(scan(TsCommentForm(), text, check="indent")), [(2, 1)], "indent")


def JT_jsdoc_form_and_wrap() -> None:
    """
        Multi-line JSDoc outside the form, wrapped tag text with another indentation than `wrap_indent`, and
        indented `@fileoverview` continuations; code fences and `@example` are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    form: str = "/** One.\n * Two. */\nlet a;\n/** Single. */\nlet b;\n/**\n * Fine.\n */\nlet c;\n"
    Assertion.eq(positions(scan(TsCommentForm(), form, check="jsdoc_multi_line_form")), [(1, 1)], "form")
    wrap: str = ("/**\n * @param a First\n *   wrapped.\n * @param b Second\n *     wrapped.\n * @example\n *   f(1);\n"
                 " * @fileoverview Over\n *   view.\n */\nlet a;\n")
    Assertion.eq(positions(scan(TsCommentForm(), wrap, check="jsdoc_wrap_indent")), [(3, 6)], "wrap 4")
    Assertion.eq(positions(scan(TsCommentForm(), wrap, check="jsdoc_wrap_indent", wrap_indent=2)), [(5, 8)], "wrap 2")
    Assertion.eq(positions(scan(TsCommentForm(), wrap, check="fileoverview_wrap")), [(9, 6)], "fileoverview")


def JT_jsdoc_checks() -> None:
    """
        Each check of `typescript:jsdoc` on a case it reports and a case it accepts.

        Returns
        ----------
        None
            Nothing.
    """
    attached: str = "/** File. @fileoverview */\n\n/** Doc. */\nexport function f(): void {\n  /** Note. */\n  g();\n}\n/** Lost. */\n"
    Assertion.eq(positions(scan(TsJsdoc(), attached, check="attached")), [(5, 3), (8, 1)], "attached")
    decorated: str = "/** Good. */\n@Dec()\nclass A {}\n@Dec()\n/** Bad. */\nclass B {}\n"
    Assertion.eq(positions(scan(TsJsdoc(), decorated, check="before_decorators")), [(5, 1)], "before decorators")
    typed: str = "/**\n * @param {number} a A.\n * @return {number} B.\n * @param b C.\n */\nfunction f(a: number, b: number): number { return a + b; }\n"
    Assertion.eq(positions(scan(TsJsdoc(), typed, check="no_types")), [(2, 4), (3, 4)], "no types")
    redundant: str = ("/** @enum */\nenum E { A }\n/** @abstract @template T */\nabstract class C<T> {\n  /** @override */\n  override m(): void {}\n"
                      "  /** @private */\n  #x = 1;\n  /** @protected */\n  protected y = 1;\n}\n/** @private */\nclass D {}\n")
    Assertion.eq(positions(scan(TsJsdoc(), redundant, check="redundant_tags")), [(1, 5), (3, 5), (5, 7), (7, 7)], "redundant default")
    Assertion.eq(positions(scan(TsJsdoc(), redundant, check="redundant_tags", redundant=("protected",))), [(9, 7)], "redundant parameter")
    malformed: str = ("/**\n * See {@link x\n * @param {number a A.\n * @param\n * @param c Not a parameter.\n * @param opts.d Nested.\n */\n"
                      "function f(a: number, opts: object): void {}\n/** Open.\n")
    Assertion.eq(positions(scan(TsJsdoc(), malformed, check="well_formed")), [(1, 1), (3, 4), (4, 4), (5, 4), (9, 1)], "well formed")
    lists: str = ("/**\n * Factors:\n *   sent\n *   received\n *\n * - fine\n * - list\n * Text\n * - glued\n * ```\n * code:\n *   indented\n * ```\n */\nlet a;\n")
    Assertion.eq(positions(scan(TsJsdoc(), lists, check="markdown_lists")), [(3, 6), (9, 4)], "markdown lists")
    tags: str = "/**\n * Text `@param x` and a@param.\n * @param a @param b\n *   @return Indented.\n */\nfunction f(a: number, b: number): number { return a + b; }\n"
    Assertion.eq(positions(scan(TsJsdoc(), tags, check="tag_lines")), [(4, 6), (3, 13)], "tag lines")
    verbs: str = "/** Return x. */\nfunction f(): void {}\n/** Returns x. */\nfunction g(): void {}\nclass C {\n  /** Fetch data. */\n  m(): void {}\n}\n/** Get it. */\nconst v = 1;\n"
    Assertion.eq(scan(TsJsdoc(), verbs, check="third_person"), [(1, 5, "Return"), (6, 7, "Fetch")], "third person")
    deprecated: str = "/** @deprecated */\nfunction a(): void {}\n/** @deprecated Use b. */\nfunction b(): void {}\n/** @deprecated See {@link c}. */\nfunction c(): void {}\n/** @deprecated Old stuff. */\nfunction d(): void {}\n"
    Assertion.eq(positions(scan(TsJsdoc(), deprecated, check="deprecated_text")), [(1, 5), (7, 5)], "deprecated text")
    Assertion.eq(positions(scan(TsJsdoc(), "#!/usr/bin/env node\n/* Copyright 2026 A. */\nlet a;\n", check="license_form")), [(2, 1)], "license")
    Assertion.eq(scan(TsJsdoc(), "/** @license MIT */\nlet a; // Copyright later.\n", check="license_form"), [], "license jsdoc")
    properties: str = "class A {\n  constructor(\n      /** Doc. */\n      private readonly a: number,\n      // Note.\n      public b: number,\n      /** Plain. */ c: number) {}\n}\n"
    Assertion.eq(scan(TsJsdoc(), properties, check="parameter_properties"), [(3, 7, "a"), (5, 7, "b")], "parameter properties")


def JT_preceding_comment() -> None:
    """
        Required JSDoc, required comment, forbidden styles, the `exported`, `scope`, `skip` and
        `framework_decorators` parameters, and overloads.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("export function a(): void {}\n/** B. */\nexport function b(): void {}\n// C.\nexport const c = 1;\nfunction d(): void {}\n"
                 "export {d};\nexport {e} from './e';\n@NgModule({})\nexport class M {}\nexport function o(x: string): void;\nexport function o(x: number): void;\n"
                 "export function o(x: any): void {}\n")
    Assertion.eq(positions(scan(TsPrecedingComment(), text, exported="true")), [(1, 17), (5, 14), (6, 10), (11, 17)], "jsdoc required on exports")
    Assertion.eq(positions(scan(TsPrecedingComment(), text, exported="true", skip=())), [(1, 17), (5, 14), (6, 10), (10, 14), (11, 17)], "no skip")
    Assertion.eq(positions(scan(TsPrecedingComment(), text, exported="true", framework_decorators=("Other",))), [(1, 17), (5, 14), (6, 10), (10, 14), (11, 17)], "other decorators")
    Assertion.eq(positions(scan(TsPrecedingComment(), text, exported="true", require="any")), [(1, 17), (6, 10), (11, 17)], "any comment")
    styles: str = ("// Line.\nfunction a(): void {}\n/* Block. */\ninterface B {}\n/** Doc. */\nenum C { X }\n// Section.\n\nclass D {\n  // Method.\n  m(): void {}\n}\n"
                   "// eslint-disable-next-line\nfunction e(): void {}\nlet x = 1; // Trailing.\nfunction f(): void {}\n")
    found: list[tuple[int, int, str]] = scan(TsPrecedingComment(), styles, kinds=("function_declaration", "method_declaration", "interface_declaration", "enum_declaration", "class_declaration"),
                                             scope="any", require="none", forbid_style=("line", "block"))
    Assertion.eq(positions(found), [(1, 1), (3, 1), (10, 3)], "forbidden styles")
    Assertion.eq(positions(scan(TsPrecedingComment(), styles, kinds=("function_declaration",), scope="any", require="none", forbid_style=("block",))), [], "block only")


def JT_call_comments() -> None:
    """
        Parameter-name comments: before the value with `=` is the form; the legacy form passes only when consistent
        and allowed.

        Returns
        ----------
        None
            Nothing.
    """
    good: str = "f(/* a= */ 1, /* b= */ g(/* c= */ 2));\nfunction h(/* p */ x: number): void {}\n"
    Assertion.eq(scan(TsCallComments(), good), [], "good")
    legacy: str = "f(1 /* a */, 2 /* b */);\nnew G(3 /* c */);\n"
    Assertion.eq(scan(TsCallComments(), legacy), [], "consistent legacy")
    Assertion.eq(positions(scan(TsCallComments(), legacy, allow_legacy_when_consistent=False)), [(1, 5), (1, 16), (2, 9)], "legacy refused")
    mixed: str = "f(/* a */ 1, 2 /* b= */, /* c= */ 3, 4 /* d */);\n"
    Assertion.eq(scan(TsCallComments(), mixed), [(1, 3, "a"), (1, 16, "b"), (1, 40, "d")], "mixed")


def JT_comment_directives() -> None:
    """
        `@ts-ignore`, `@ts-expect-error` and `@ts-nocheck` are reported; `@ts-expect-error` passes in test files
        (default globs and `[addon:typescript] test_files`); `@ts-check` is never reported by default.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "// @ts-nocheck\n// @ts-check\n// @ts-ignore\nlet a: number = 'x';\n/* @ts-expect-error */\nlet b: number = 'y';\n"
    Assertion.eq(scan(TsCommentDirectives(), text), [(1, 4, "ts-nocheck"), (3, 4, "ts-ignore"), (5, 4, "ts-expect-error")], "source")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, "src/a.test.ts")), [(1, 4), (3, 4)], "test file")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, "src/__tests__/a.ts")), [(1, 4), (3, 4)], "tests folder")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, "spec/a.ts", {"test_files": ("spec/**",)})), [(1, 4), (3, 4)], "test_files setting")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, "src/a.test.ts", {"test_files": ("spec/**",)})), [(1, 4), (3, 4), (5, 4)], "default globs replaced")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, "src/a.test.ts", allow_in_tests=())), [(1, 4), (3, 4), (5, 4)], "no test allowance")
    Assertion.eq(positions(scan(TsCommentDirectives(), text, forbid=("ts-check",))), [(2, 4)], "forbid parameter")


def JT_error_tolerance() -> None:
    """
        Every check of the family runs on broken input and on the valid corpus without raising.

        Returns
        ----------
        None
            Nothing.
    """
    broken: list[str] = ["/**", "/** @param {", "f(/* a */", "class { constructor(/** x */ private", "@Dec /** x */", "// @ts-ignore", "/*", "export function"]
    texts: list[tuple[str, str]] = [(text, "sample.ts") for text in broken] + [(content.decode("utf-8", "replace"), name) for name, content in corpus().items()]
    runs: list[tuple[Any, dict[str, Any]]] = [(TsCommentForm(), {"check": check}) for check in TsCommentForm().parameter("check").choices]
    runs += [(TsJsdoc(), {"check": check}) for check in TsJsdoc().parameter("check").choices]
    runs += [(TsPrecedingComment(), {}), (TsPrecedingComment(), {"scope": "any", "require": "none", "forbid_style": ("line", "block")}), (TsCallComments(), {}), (TsCommentDirectives(), {})]
    for text, path in texts:
        for primitive, parameters in runs:
            found: list[tuple[int, int, str]] = scan(primitive, text, path, **parameters)
            Assertion.eq(isinstance(found, list), True, f"{path}: {primitive.kind} {parameters}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.comments (plan 27, section 7.2): comment forms, JSDoc checks, preceding comments,
# call comments, comment directives, parameters, defaults and error tolerance.
JTT_TYPESCRIPT_UNITS_Primitives_Comments: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Comments.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Comments.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Comments))
