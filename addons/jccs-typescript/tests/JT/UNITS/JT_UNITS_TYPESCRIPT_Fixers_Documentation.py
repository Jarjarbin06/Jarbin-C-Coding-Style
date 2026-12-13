from collections import Counter
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON
from jccs_typescript.fixers import comments
from jccs_typescript.fixers.comments import (CommentToJsdoc, ExplainEmptyCatch, ExplainEscape, FixParamNames, JsdocBeforeDecorators, MarkdownList, JsdocTemplate, LineComments, ParameterNameComment,
                                             ParameterPropertyDoc, SplitJsdocTags, ThirdPerson, UnboxComment,
                                             RemoveJsdocTags, RemoveJsdocTypes, comment_in_block, returns_value, template_lines)
from jccs_typescript.verifier import TypeScriptVerifier

from ..helpers import analyse, preset_config, rule_findings, source, statements, suite_exit_code, unsafe_fix_run


# The verifier of the frontend.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()


def fix(fixer: Fixer, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, path: str = "sample.ts") -> str:
    """
        Text after the edits a fixer proposes for a diagnostic at a position (unchanged when it proposes none).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            The TypeScript text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        parameters : Mapping[str, Any] | None
            Parameters of the check.
        path : str
            Relative path.

        Returns
        ----------
        str
            The fixed text.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters or {})))
    edits: tuple[Edit, ...] = fixer.propose(context)
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def comments_only(before: str, after: str) -> bool:
    """
        Whether the comments-only proof of the verifier accepts a change.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        bool
            True when only comments changed.
    """
    return VERIFIER.comments_proof(analyse(before), analyse(after)) is None


def codes(text: str, preset: str) -> Counter[str]:
    """
        Codes of the automatic and heuristic findings of a preset of the addon on one file.

        Parameters
        ----------
        text : str
            The file.
        preset : str
            `google` or `core`.

        Returns
        ----------
        Counter[str]
            Count by code.
    """
    result: CheckResult = run_check({"src/sample.ts": text}, preset_config(preset), addons=(ADDON,))
    return Counter(code for _, _, code in rule_findings(result))


def assert_clean(before: str, after: str, fixed: str, preset: str = "google") -> None:
    """
        Assert the contract of a documentation fix: only comments changed, the fixed rule has fewer findings, and no
        other rule of the preset has more findings than before (the template brings none).

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.
        fixed : str
            Code of the fixed rule.
        preset : str
            Preset whose rules are run.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(after != before, f"{fixed}: changed")
    Assertion(comments_only(before, after), f"{fixed}: comments only")
    old: Counter[str] = codes(before, preset)
    new: Counter[str] = codes(after, preset)
    Assertion(new[fixed] < old[fixed], f"{fixed}: fewer findings ({old[fixed]} -> {new[fixed]})")
    Assertion.eq({code: count for code, count in new.items() if count > old[code]}, {}, f"{fixed}: no new finding")


def JT_declared_fixers() -> None:
    """
        The documentation fixers are declared for TypeScript, after `jsdoc_layout`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in comments.FIXERS],
                 ["jsdoc_layout", "jsdoc_template", "comment_to_jsdoc", "line_comments", "remove_jsdoc_types", "parameter_property_doc", "jsdoc_before_decorators",
                  "explain_empty_catch", "remove_jsdoc_tags", "split_jsdoc_tags", "third_person", "parameter_name_comment", "unbox_comment",
                  "fix_param_names", "markdown_list", "explain_escape"], "kinds")
    for fixer in comments.FIXERS:
        Assertion.eq(fixer.languages, ("typescript",), f"{fixer.kind}: language")


def JT_template_user_example() -> None:
    """
        The example of the request: an exported arrow function gets a description placeholder and one `@param` per
        parameter, no type and no `@return` (it returns `void`); a second application changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("import {Request, Response} from 'express';\n\nexport const not_found = (req: Request, res: Response): void => {\n"
                   "  res.status(404).send('Not found');\n};\n")
    after: str = fix(JsdocTemplate(), before, 3, 14)
    Assertion.eq(after, before.replace("export const", "/**\n * Describes `not_found`.\n * @param req Describes `req`.\n * @param res Describes `res`.\n */\nexport const"),
                 "template")
    Assertion.eq(fix(JsdocTemplate(), after, 8, 14), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J11")


def JT_template_functions() -> None:
    """
        Templates of function-like exports: async generator with destructured and rest parameters, anonymous default
        export with defaults and optional parameters, `Promise<void>`, empty parameters, concise arrow, overloads.

        Returns
        ----------
        None
            Nothing.
    """
    generator: str = "export async function* gen({a, b: c}: {a: number, b: number}, ...rest: number[]): AsyncGenerator<number> {\n  yield a + c + rest.length;\n}\n"
    after: str = fix(JsdocTemplate(), generator, 1, 24)
    Assertion.eq(after, "/**\n * Describes `gen`.\n * @param root0 Describes the destructured parameter.\n * @param root0.a Describes `a`.\n"
                 " * @param root0.b Describes `b`.\n * @param rest Describes `rest`.\n * @return Describes the returned value.\n */\n" + generator, "generator")
    assert_clean(generator, after, "TSGOOGLE-J11")
    default: str = "export default function(x = 1, y?: string): number {\n  return x + (y ? 1 : 0);\n}\n"
    after = fix(JsdocTemplate(), default, 1, 16)
    Assertion.eq(after, "/**\n * Describes the default export.\n * @param x Describes `x`.\n * @param y Describes `y`.\n * @return Describes the returned value.\n */\n"
                 + default, "default export")
    assert_clean(default, after, "TSGOOGLE-J11")
    load: str = "export async function load(): Promise<void> {}\n"
    Assertion.eq(fix(JsdocTemplate(), load, 1, 23), "/** Describes `load`. */\n" + load, "Promise<void>: one line, no @return")
    twice: str = "export const twice = (n: number) => n * 2;\n"
    Assertion.eq(fix(JsdocTemplate(), twice, 1, 14), "/**\n * Describes `twice`.\n * @param n Describes `n`.\n * @return Describes the returned value.\n */\n" + twice,
                 "concise arrow")
    overloads: str = "export function over(a: string): string;\nexport function over(a: number): number;\nexport function over(a: unknown): unknown {\n  return a;\n}\n"
    after = fix(JsdocTemplate(), overloads, 1, 17)
    Assertion.eq(after, "/**\n * Describes `over`.\n * @param a Describes `a`.\n * @return Describes the returned value.\n */\n" + overloads, "first overload")
    assert_clean(overloads, after, "TSGOOGLE-J11")
    expression: str = "export const bound = function named(this: Window, z: number) {\n  return z;\n};\n"
    Assertion.eq(fix(JsdocTemplate(), expression, 1, 14),
                 "/**\n * Describes `bound`.\n * @param z Describes `z`.\n * @return Describes the returned value.\n */\n" + expression, "this parameter skipped")


def JT_template_declarations() -> None:
    """
        Templates of other exports (description only, one line), placement above decorators and tool pragmas, an
        implementation comment reused as the description, and the refusals: a statement with several declarators, an
        export already documented.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, column, name in (("export class Point {}\n", 1, 14, "Point"), ("export interface Shape {\n  area: number;\n}\n", 1, 18, "Shape"),
                                     ("export enum Color {\n  RED,\n}\n", 1, 13, "Color"), ("export const answer = 42;\n", 1, 14, "answer")):
        after: str = fix(JsdocTemplate(), text, line, column)
        Assertion.eq(after, f"/** Describes `{name}`. */\n" + text, f"{name}")
        assert_clean(text, after, "TSGOOGLE-J11")
    decorated: str = "declare function Component(options: object): ClassDecorator;\n\n@Component({})\nexport class Panel {\n  constructor(private readonly size: number) {}\n}\n"
    after = fix(JsdocTemplate(), decorated, 4, 14)
    Assertion.eq(after, decorated.replace("@Component({})\n", "/** Describes `Panel`. */\n@Component({})\n"), "above the decorators, description only")
    assert_clean(decorated, after, "TSGOOGLE-J11")
    pragma: str = "// eslint-disable-next-line no-console\nexport function noisy(): void {\n  console.log('x');\n}\n"
    after = fix(JsdocTemplate(), pragma, 2, 17)
    Assertion.eq(after, "/** Describes `noisy`. */\n" + pragma, "above the pragma")
    assert_clean(pragma, after, "TSGOOGLE-J11")
    commented: str = "// Computes the answer.\n// Used by tests.\nexport function compute(value: number): number {\n  return value;\n}\n"
    after = fix(JsdocTemplate(), commented, 3, 17)
    Assertion.eq(after, "/**\n * Computes the answer.\n * Used by tests.\n * @param value Describes `value`.\n * @return Describes the returned value.\n */\n"
                 "export function compute(value: number): number {\n  return value;\n}\n", "comment reused")
    assert_clean(commented, after, "TSGOOGLE-J11")
    license_text: str = "// Copyright 2026 Example Inc.\nexport const answer = 42;\n"
    Assertion.eq(fix(JsdocTemplate(), license_text, 2, 14), "// Copyright 2026 Example Inc.\n/** Describes `answer`. */\nexport const answer = 42;\n",
                 "license not reused")
    several: str = "export const a = 1, b = 2;\n"
    Assertion.eq(fix(JsdocTemplate(), several, 1, 14), several, "several declarators refused")
    documented: str = "/** The answer. */\nexport const answer = 42;\n"
    Assertion.eq(fix(JsdocTemplate(), documented, 2, 14), documented, "already documented")
    Assertion.eq(fix(JsdocTemplate(), "export const answer = 42;\n", 1, 1), "export const answer = 42;\n", "nothing at another position")


def JT_template_returns() -> None:
    """
        `returns_value` and `template_lines` on function forms: declared types, void-like types, inferred returns,
        nested functions.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, bool], ...] = (
        ("function f(): number { return 1; }\n", True),
        ("function f(): void { return; }\n", False),
        ("function f(): never { throw new Error('x'); }\n", False),
        ("function f(x: unknown): asserts x {}\n", False),
        ("function f(x: unknown): x is string { return true; }\n", True),
        ("async function f(): Promise<undefined> { return undefined; }\n", False),
        ("async function f(): Promise<number> { return 1; }\n", True),
        ("function f() { return 1; }\n", True),
        ("function f() { const g = () => 1; g(); }\n", False),
        ("function f() { class A { m() { return 1; } } }\n", False),
        ("function* f() { yield 1; }\n", True),
        ("declare function f(a: string);\n", False),
    )
    for text, expected in cases:
        Assertion.eq(returns_value(statements(text)[0]), expected, text.strip())
    Assertion.eq(template_lines(statements("class A {}\n")[0]), ["Describes `A`."], "class")
    Assertion.eq(template_lines(statements("function f(a: number): void {}\n")[0], ["Does f."]), ["Does f.", "@param a Describes `a`."], "given description")


def JT_comment_to_jsdoc() -> None:
    """
        `comment_to_jsdoc`: a `//` run or a `/* */` comment before a declaration becomes a JSDoc at its indentation
        (`TSCORE-C1`); a license comment becomes a `@license` JSDoc whose wrapped lines are indented by four
        (`TSGOOGLE-S3`); pragmas, tag lines and license text before a declaration are refused.

        Returns
        ----------
        None
            Nothing.
    """
    point: str = "// A point on the plane.\ninterface Point {\n  x: number;\n}\nexport type {Point};\n"
    after: str = fix(CommentToJsdoc(), point, 1, 1)
    Assertion.eq(after, point.replace("// A point on the plane.", "/** A point on the plane. */"), "line comment")
    assert_clean(point, after, "TSCORE-C1", "core")
    block: str = "/* Builds the origin. */\nexport function origin(): number {\n  return 0;\n}\n"
    Assertion.eq(fix(CommentToJsdoc(), block, 1, 1), block.replace("/* Builds", "/** Builds"), "block comment")
    method: str = "export class A {\n  // Runs it,\n  // twice.\n  run(): void {}\n}\n"
    after = fix(CommentToJsdoc(), method, 3, 3)
    Assertion.eq(after, "export class A {\n  /**\n   * Runs it,\n   * twice.\n   */\n  run(): void {}\n}\n", "run of a method")
    Assertion.eq(fix(CommentToJsdoc(), after, 2, 3), after, "idempotent")
    assert_clean(method, after, "TSCORE-C1", "core")
    Assertion.eq(fix(CommentToJsdoc(), "// @see other\nfunction f(): void {}\n", 1, 1), "// @see other\nfunction f(): void {}\n", "tag line refused")
    Assertion.eq(fix(CommentToJsdoc(), "// eslint-disable-next-line\nfunction f(): void {}\n", 1, 1), "// eslint-disable-next-line\nfunction f(): void {}\n", "pragma refused")
    Assertion.eq(fix(CommentToJsdoc(), "// Copyright 2026 A.\nfunction f(): void {}\n", 1, 1), "// Copyright 2026 A.\nfunction f(): void {}\n", "license refused for C1")
    license_text: str = "// Copyright 2026 Example Inc.\n// All rights reserved.\n\nexport const answer = 42;\n"
    after = fix(CommentToJsdoc(), license_text, 1, 1, {"check": "license_form"})
    Assertion.eq(after, "/**\n * @license Copyright 2026 Example Inc.\n *     All rights reserved.\n */\n\nexport const answer = 42;\n", "license")
    Assertion.eq(fix(CommentToJsdoc(), after, 1, 1, {"check": "license_form"}), after, "license idempotent")
    assert_clean(license_text, after, "TSGOOGLE-S3")
    tagged: str = "/* @license MIT */\n\nexport const answer = 42;\n"
    Assertion.eq(fix(CommentToJsdoc(), tagged, 1, 1, {"check": "license_form"}), "/**\n * @license MIT\n */\n\nexport const answer = 42;\n", "tag kept")


def JT_line_comments() -> None:
    """
        `line_comments` rewrites a `/* */` comment on its own lines as `//` lines at its indentation; inline comments,
        pragmas, `/*!` and license comments are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "function helper(): void {\n  /*\n   * Called once per request.\n   *\n   *   Indented.\n   */\n  helper();\n}\n"
    after: str = fix(LineComments(), before, 2, 3)
    Assertion.eq(after, "function helper(): void {\n  // Called once per request.\n  //\n  //   Indented.\n  helper();\n}\n", "multi-line")
    Assertion.eq(fix(LineComments(), after, 2, 3), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J3")
    one: str = "/* Renders the page. */\nlet page = 1;\npage++;\n"
    Assertion.eq(fix(LineComments(), one, 1, 1), "// Renders the page.\nlet page = 1;\npage++;\n", "one line")
    for kept in ("draw(/* clear= */ true);\n", "/* eslint-disable */\nlet a;\n", "/*! keep */\nlet a;\n", "/* Copyright 2026 A. */\nlet a;\n", "/* a */ let b;\n"):
        Assertion.eq(fix(LineComments(), kept, 1, kept.index("/*") + 1), kept, f"kept: {kept.strip()}")


def JT_remove_jsdoc_types() -> None:
    """
        `remove_jsdoc_types` removes the `{type}` of `@param` and `@return`, nested braces included, in multi-line and
        one-line JSDoc; a type over several lines is refused.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/**\n * Adds two numbers.\n * @param {number} a The first number.\n * @return {number} The sum.\n */\nexport function sum(a: number): number {\n  return a + 1;\n}\n"
    once: str = fix(RemoveJsdocTypes(), before, 3, 4)
    Assertion.eq(once, before.replace("@param {number} a", "@param a"), "param")
    twice: str = fix(RemoveJsdocTypes(), once, 4, 4)
    Assertion.eq(twice, once.replace("@return {number} The", "@return The"), "return")
    Assertion.eq(fix(RemoveJsdocTypes(), twice, 3, 4), twice, "idempotent")
    assert_clean(before, once, "TSGOOGLE-J16")
    nested: str = "/** @param {Array<{a: number}>} items The items. */\nfunction f(items: Array<{a: number}>): void {}\n"
    Assertion.eq(fix(RemoveJsdocTypes(), nested, 1, 5), "/** @param items The items. */\nfunction f(items: Array<{a: number}>): void {}\n", "nested braces")
    bare: str = "/** @return {number} */\nfunction f(): number {\n  return 1;\n}\n"
    Assertion.eq(fix(RemoveJsdocTypes(), bare, 1, 5), "/** @return */\nfunction f(): number {\n  return 1;\n}\n", "nothing after the type")
    wrapped: str = "/**\n * @param {{\n *     a: number}} x The x.\n */\nfunction f(x: {a: number}): void {}\n"
    Assertion.eq(fix(RemoveJsdocTypes(), wrapped, 2, 4), wrapped, "multi-line type refused")


def JT_parameter_property_doc() -> None:
    """
        `parameter_property_doc` moves the comment of a parameter property into an `@param`: a new constructor JSDoc, an
        existing constructor JSDoc, or a class JSDoc that already has `@param`; a `//` run becomes a wrapped tag; an
        inline comment is removed with its space; a parameter already documented is refused.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("/** Demonstrates documenting parameter properties. */\nexport class ParamProps {\n  constructor(\n"
                   "      /** The percolator used for brewing. */\n      private readonly percolator: string) {}\n}\n")
    after: str = fix(ParameterPropertyDoc(), before, 4, 7)
    Assertion.eq(after, ("/** Demonstrates documenting parameter properties. */\nexport class ParamProps {\n  /**\n   * @param percolator The percolator used for brewing.\n"
                         "   */\n  constructor(\n      private readonly percolator: string) {}\n}\n"), "new constructor JSDoc")
    assert_clean(before, after, "TSGOOGLE-J15")
    existing: str = ("export class Brew {\n  /** Creates a brew. */\n  constructor(\n      // The beans to brew,\n      // freshly ground.\n"
                     "      private readonly beans: string[]) {}\n}\n")
    after = fix(ParameterPropertyDoc(), existing, 5, 7)
    Assertion.eq(after, ("export class Brew {\n  /**\n   * Creates a brew.\n   * @param beans The beans to brew,\n   *     freshly ground.\n   */\n  constructor(\n"
                         "      private readonly beans: string[]) {}\n}\n"), "existing constructor JSDoc, wrapped run")
    assert_clean(existing, after, "TSGOOGLE-J15")
    on_class: str = ("/**\n * A brew.\n * @param size The size.\n */\nexport class Cup {\n  constructor(readonly size: number, /** The color. */ readonly color: string) {}\n}\n")
    after = fix(ParameterPropertyDoc(), on_class, 6, 38)
    Assertion.eq(after, ("/**\n * A brew.\n * @param size The size.\n * @param color The color.\n */\nexport class Cup {\n"
                         "  constructor(readonly size: number, readonly color: string) {}\n}\n"), "class JSDoc, inline comment")
    documented: str = "export class Cup {\n  /** @param color The color. */\n  constructor(/** Other. */ readonly color: string) {}\n}\n"
    Assertion.eq(fix(ParameterPropertyDoc(), documented, 3, 15), documented, "already documented")


def JT_jsdoc_before_decorators() -> None:
    """
        `jsdoc_before_decorators` moves the JSDoc above the decorators at their indentation, for a class and a method.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "declare function Component(options: object): ClassDecorator;\n\n@Component({selector: 'foo'})\n/** Component that prints bar. */\nexport class Foo {}\n"
    after: str = fix(JsdocBeforeDecorators(), before, 4, 1)
    Assertion.eq(after, before.replace("@Component({selector: 'foo'})\n/** Component that prints bar. */\n", "/** Component that prints bar. */\n@Component({selector: 'foo'})\n"),
                 "class")
    Assertion.eq(fix(JsdocBeforeDecorators(), after, 3, 1), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J20")
    method: str = ("declare function Input(): PropertyDecorator;\n\n/** A card. */\nexport class Card {\n  @Input()\n  /**\n   * The title,\n   * in bold.\n   */\n"
                   "  title = '';\n}\n")
    after = fix(JsdocBeforeDecorators(), method, 6, 3)
    Assertion.eq(after, method.replace("  @Input()\n  /**\n   * The title,\n   * in bold.\n   */\n", "  /**\n   * The title,\n   * in bold.\n   */\n  @Input()\n"), "member")
    assert_clean(method, after, "TSGOOGLE-J20")


def JT_comments_proof() -> None:
    """
        The comments-only proof accepts added, moved and rewritten comments, and refuses a change of code, of a
        directive, or a `//` comment that swallows code; a fixer never proposes an edit that fails it.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(comments_only("let a = 1;\n", "/** A. */\nlet a = 1;\n"), "added JSDoc")
    Assertion(comments_only("/* x */\nlet a = 1;\n", "// x\nlet a = 1;\n"), "rewritten comment")
    Assertion(not comments_only("let a = 1;\n", "let a = 2;\n"), "code changed")
    Assertion(not comments_only("// @ts-ignore\nlet a = 1;\n", "let a = 1;\n"), "directive removed")
    Assertion(not comments_only("/* x */ let a = 1;\n", "// x let a = 1;\n"), "code swallowed")
    text: str = "export const answer = 42;\n"
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=14), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType({}))
    Assertion.eq(comments._proven(context, analyse(text), (Edit(22, 24, "43"),)), (), "code edit refused")
    Assertion.eq(len(comments._proven(context, analyse(text), (Edit(0, 0, "// A.\n"),))), 1, "comment edit kept")


def JT_explain_empty_catch() -> None:
    """
        `explain_empty_catch` (TSGOOGLE-K14, plan 28 T-67) writes `// Describe why the error is ignored.` one step
        deeper than the closing brace (the step of the `try` block, two spaces by default), on a block of one line
        too; only comments change, a second pass proposes nothing, and the `google` preset loses the finding and gains
        none. A block that holds a comment is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("/**\n * Parses.\n * @param text Describes `text`.\n * @return Describes the returned value.\n */\n"
                   "export function parse(text: string): number {\n  try {\n    return JSON.parse(text);\n  } catch (e: unknown) {\n  }\n  return Number(text);\n}\n")
    after: str = fix(ExplainEmptyCatch(), before, 9, 5)
    Assertion.eq(after, before.replace("} catch (e: unknown) {\n  }", "} catch (e: unknown) {\n    // Describe why the error is ignored.\n  }"), "inserted")
    Assertion.eq(fix(ExplainEmptyCatch(), after, 9, 5), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-K14")
    Assertion.eq(fix(ExplainEmptyCatch(), "try {\n    a();\n} catch {}\n", 3, 3), "try {\n    a();\n} catch {\n    // Describe why the error is ignored.\n}\n",
                 "step of the try block, one-line block")
    kept: str = "try { a(); } catch { /* why */ }\n"
    Assertion.eq(fix(ExplainEmptyCatch(), kept, 1, 14), kept, "comment already there")
    Assertion.eq(fix(ExplainEmptyCatch(), "const a = 1;\n", 1, 1), "const a = 1;\n", "nothing at the position")
    text: str = "if (a) {}\n"
    tokens = analyse(text).tokens
    opening = next(token for token in tokens if token.text == "{")
    closing = next(token for token in tokens if token.text == "}")
    Assertion.eq(comment_in_block(text, opening, closing, "// Why.", "  ", "\r\n"), Edit(7, 9, "{\r\n  // Why.\r\n}"), "template base")


def JT_remove_jsdoc_tags() -> None:
    """
        `remove_jsdoc_tags` (TSGOOGLE-J17, plan 28 T-68) removes the line of a redundant tag (with its `{type}`), a
        blank line it leaves at the end, a tag on the last line of the block, and a JSDoc left empty; it refuses a tag
        followed by text; only comments change, a second pass proposes nothing, and the `google` preset loses the
        finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("interface Shape {\n  area(): number;\n}\n\n/**\n * A square.\n * @implements {Shape}\n */\nexport class Square implements Shape {\n"
                   "  /** @private */\n  private side = 1;\n\n  /** Computes the area. */\n  area(): number {\n    return this.side;\n  }\n}\n")
    after: str = fix(RemoveJsdocTags(), before, 7, 4)
    Assertion.eq(after, before.replace(" * @implements {Shape}\n", ""), "tag line")
    Assertion.eq(fix(RemoveJsdocTags(), after, 7, 4), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J17")
    alone: str = fix(RemoveJsdocTags(), before, 10, 7)
    Assertion.eq(alone, before.replace("  /** @private */\n", ""), "JSDoc left empty")
    assert_clean(before, alone, "TSGOOGLE-J17")
    members: str = "class A {\n  /**\n   * Side.\n   *\n   * @private\n   */\n  private side = 1;\n  /** Other.\n   * @private */\n  private b = 1;\n}\n"
    Assertion.eq(fix(RemoveJsdocTags(), members, 5, 6), members.replace("   *\n   * @private\n", ""), "blank line before the tag")
    Assertion.eq(fix(RemoveJsdocTags(), members, 9, 6), members.replace("   * @private */", "   */"), "tag on the last line")
    text: str = "class A {\n  /**\n   * @private kept for tests\n   */\n  private c = 1;\n}\n"
    Assertion.eq(fix(RemoveJsdocTags(), text, 3, 6), text, "text after the tag")


# ---------------------------------------------------------------------------
# Plan 28, milestone M4 (T-69 to T-73, T-77)
# ---------------------------------------------------------------------------

def JT_split_jsdoc_tags() -> None:
    """
        `split_jsdoc_tags` (`TSGOOGLE-J9`, T-69) puts every block tag at the start of its own line, unindented; a
        single-line JSDoc becomes multi-line; inline tags and `@` in code spans stay; idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("/**\n * Adds two numbers, written `a @b`, see {@link sum}.\n * @param left The left one. @param right The right one.\n *   @return The sum.\n */\n"
                   "export function sum(left: number, right: number): number {\n  return left + right;\n}\n")
    after: str = fix(SplitJsdocTags(), before, 3, 30)
    Assertion.eq(after.split("export")[0], "/**\n * Adds two numbers, written `a @b`, see {@link sum}.\n * @param left The left one.\n * @param right The right one.\n"
                                           " * @return The sum.\n */\n", "split")
    Assertion.eq(fix(SplitJsdocTags(), after, 3, 30), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J9")
    single: str = "/** Adds one. @param value The value. */\nexport function inc(value: number): number {\n  return value + 1;\n}\n"
    Assertion.eq(fix(SplitJsdocTags(), single, 1, 18).split("export")[0], "/**\n * Adds one.\n * @param value The value.\n */\n", "single line")
    kept: str = "/** Uses `x @param y` and {@link z}. */\nexport const a = 1;\n"
    Assertion.eq(fix(SplitJsdocTags(), kept, 1, 1), kept, "code span and inline tag")


def JT_third_person() -> None:
    """
        `third_person` (`TSGOOGLE-J14`, T-70) conjugates the first verb of a function description; a word outside the
        list and `@param` text are left alone; idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    for verb, conjugated in (("Return", "Returns"), ("Apply", "Applies"), ("Push", "Pushes"), ("Fetch", "Fetches")):
        before: str = f"/** {verb} the value. */\nexport function f(): number {{\n  return 1;\n}}\n"
        after: str = fix(ThirdPerson(), before, 1, 5)
        Assertion.eq(after.splitlines()[0], f"/** {conjugated} the value. */", verb)
        Assertion.eq(fix(ThirdPerson(), after, 1, 5), after, f"{verb}: idempotent")
    assert_clean("/** Return the value. */\nexport function f(): number {\n  return 1;\n}\n", "/** Returns the value. */\nexport function f(): number {\n  return 1;\n}\n",
                 "TSGOOGLE-J14")
    kept: str = "/**\n * The value.\n * @param x Return it.\n */\nexport function f(x: number): number {\n  return x;\n}\n"
    Assertion.eq(fix(ThirdPerson(), kept, 3, 13), kept, "@param text")
    Assertion.eq(fix(ThirdPerson(), "/** Value of it. */\nexport function f(): void {}\n", 1, 5), "/** Value of it. */\nexport function f(): void {}\n", "not a verb")


def JT_parameter_name_comment() -> None:
    """
        `parameter_name_comment` (`TSGOOGLE-J19`, T-71) adds `=` to a comment before the value, and moves a legacy
        comment after the value before it; a comment that is not one identifier is left alone; idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    declared: str = "declare function draw(clear: boolean, name: string): void;\n"
    before: str = declared + "draw(/* shouldClear */ true, 'hello' /* name */);\ndraw(/* shouldClear= */ false, 'bye');\n"
    once: str = fix(ParameterNameComment(), before, 2, 6)
    Assertion.eq(once.splitlines()[1], "draw(/* shouldClear= */ true, 'hello' /* name */);", "equals added")
    twice: str = fix(ParameterNameComment(), once, 2, 39)
    Assertion.eq(twice.splitlines()[1], "draw(/* shouldClear= */ true, /* name= */ 'hello');", "legacy moved")
    Assertion.eq(fix(ParameterNameComment(), twice, 2, 6), twice, "idempotent")
    assert_clean(before, twice, "TSGOOGLE-J19")
    kept: str = declared + "draw(/* not a name */ true, 'x');\n"
    Assertion.eq(fix(ParameterNameComment(), kept, 2, 6), kept, "not an identifier")


def JT_unbox_comment() -> None:
    """
        `unbox_comment` (`TSGOOGLE-J4`, T-72) removes a `//` row drawn with characters and turns a boxed `/* */` comment
        (`/*****` too) into `//` lines without borders; license headers and diagrams are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    rows: str = "// ********************\n// Section: parsing\n// ********************\nexport const pass = 1;\n"
    once: str = fix(UnboxComment(), rows, 3, 1)
    Assertion.eq(fix(UnboxComment(), once, 1, 1), "// Section: parsing\nexport const pass = 1;\n", "rows removed")
    box: str = "function f(): void {\n  /********************\n   * Section: two     *\n   ********************/\n  f();\n}\n"
    after: str = fix(UnboxComment(), box, 2, 3)
    Assertion.eq(after, "function f(): void {\n  // Section: two\n  f();\n}\n", "box")
    assert_clean(box, after, "TSGOOGLE-J4")
    for kept in ("/*********************\n * Copyright 2026 A.  *\n *********************/\nlet a = 1;\n",
                 "// ----------\n// +--+   +--+\n// |a | ->|b |\n// +--+   +--+\nlet a = 1;\n"):
        Assertion.eq(fix(UnboxComment(), kept, 1, 1), kept, f"kept: {kept.splitlines()[1]}")


def JT_line_comments_m4() -> None:
    """
        `line_comments` also rewrites a one-line block comment that ends a line of code (`TSGOOGLE-J3`, T-77) and a JSDoc
        that documents nothing (`TSGOOGLE-J1`, T-73); parameter-name comments, a comment followed by code, `@type`
        casts and `@ts-` pragmas are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    trailing: str = "export function f(a: number): void {\n  console.log(a); /* trailing note */\n}\n"
    after: str = fix(LineComments(), trailing, 2, 19)
    Assertion.eq(after.splitlines()[1], "  console.log(a); // trailing note", "trailing")
    assert_clean(trailing, after, "TSGOOGLE-J3")
    detached: str = "export function f(a: number): number {\n  /** Adds one. */\n  a++;\n  return a;\n}\n"
    after = fix(LineComments(), detached, 2, 3)
    Assertion.eq(after.splitlines()[1], "  // Adds one.", "detached JSDoc")
    Assertion.eq(fix(LineComments(), after, 2, 3), after, "idempotent")
    for kept, line, column in (("draw(true, /* name */\n  1);\n", 1, 12), ("let a = /* x */ 1;\n", 1, 9), ("const x = /** @type {number} */ (y);\n", 1, 11),
                               ("function f(): void {\n  /** @ts-ignore */\n  f();\n}\n", 2, 3)):
        Assertion.eq(fix(LineComments(), kept, line, column), kept, f"kept: {kept.splitlines()[0]}")


# ---------------------------------------------------------------------------
# Plan 28, milestone M6
# ---------------------------------------------------------------------------

def JT_fix_param_names() -> None:
    """
        `fix_param_names` (TSGOOGLE-J6, plan 28 T-74) writes the one undocumented parameter in the one `@param` that
        names no parameter, keeping its `{type}`, `[optional]` form and text; refused for several mismatches, a
        destructured parameter and a missing `}`; idempotent, comments only, and the `google` preset gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/**\n * Adds one.\n * @param amount The number to increase.\n */\nexport function increment(value: number): number {\n  return value + 1;\n}\n"
    after: str = fix(FixParamNames(), before, 3, 4)
    Assertion.eq(after, before.replace("@param amount", "@param value"), "renamed")
    Assertion.eq(fix(FixParamNames(), after, 3, 4), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J6")
    optional: str = "/**\n * Adds.\n * @param a The first.\n * @param [c] The second.\n */\nexport function add(a: number, b?: number): number {\n  return a + (b ?? 0);\n}\n"
    Assertion.eq(fix(FixParamNames(), optional, 4, 4), optional.replace("[c]", "[b]"), "optional form kept")
    for refused, line, column in (
            ("/**\n * Adds.\n * @param x One.\n * @param y Two.\n */\nexport function add(a: number, b: number): number {\n  return a + b;\n}\n", 3, 4),
            ("/**\n * Reads.\n * @param x One.\n */\nexport function read({a}: {a: number}): number {\n  return a;\n}\n", 3, 4),
            ("/**\n * Reads.\n * @param {number x One.\n */\nexport function read(a: number): number {\n  return a;\n}\n", 3, 4)):
        Assertion.eq(fix(FixParamNames(), refused, line, column), refused, f"refused: {refused.splitlines()[2]}")


def JT_markdown_list() -> None:
    """
        `markdown_list` (TSGOOGLE-J7, plan 28 T-75) puts a blank JSDoc line before a plain list and writes `- `
        before indented lines; a bullet list only gets the blank line; refused for a numbered list; idempotent,
        comments only, and the `google` preset gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("/**\n * Computes weight based on three factors:\n *   items sent\n *   items received\n *   last timestamp\n */\n"
                   "export function weight(): number {\n  return 0;\n}\n")
    after: str = fix(MarkdownList(), before, 3, 6)
    Assertion.eq(after, before.replace(" *   items sent\n *   items received\n *   last timestamp", " *\n * - items sent\n * - items received\n * - last timestamp"),
                 "marked")
    Assertion.eq(fix(MarkdownList(), after, 4, 4), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-J7")
    bullets: str = "/**\n * Computes:\n * - one\n * - two\n */\nexport function compute(): number {\n  return 0;\n}\n"
    Assertion.eq(fix(MarkdownList(), bullets, 3, 4), bullets.replace(" * Computes:\n", " * Computes:\n *\n"), "blank line only")
    numbered: str = "/**\n * Steps:\n *   1. read\n *   2. write\n */\nexport function steps(): number {\n  return 0;\n}\n"
    Assertion.eq(fix(MarkdownList(), numbered, 3, 6), numbered, "refused: numbered list")


def JT_explain_escape() -> None:
    """
        `explain_escape` (TSGOOGLE-B6, plan 28 T-76) writes `// U+FEFF: describe why this character is needed.` after
        the code of the line of the string; the escapes of one line share one comment; refused for a template on
        several lines; idempotent, comments only, and the `google` preset gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/** The mark. */\n\nexport const bom: string = '\\ufeff';\n"
    after: str = fix(ExplainEscape(), before, 3, 29, {"check": "non_printable_comment"})
    Assertion.eq(after, before.replace("'\\ufeff';", "'\\ufeff';  // U+FEFF: describe why this character is needed."), "explained")
    Assertion.eq(fix(ExplainEscape(), after, 3, 29, {"check": "non_printable_comment"}), after, "idempotent")
    assert_clean(before, after, "TSGOOGLE-B6")
    two: str = "const two = ['\\u200b', '\\ufeff'];\n"
    Assertion.eq(fix(ExplainEscape(), two, 1, 15, {"check": "non_printable_comment"}),
                 two.replace(";\n", ";  // U+200B, U+FEFF: describe why these characters are needed.\n"), "shared comment")
    template: str = "const t = `a\\u200b\nb`;\n"
    Assertion.eq(fix(ExplainEscape(), template, 1, 13, {"check": "non_printable_comment"}), template, "refused: template on several lines")


def JT_template_several_declarators() -> None:
    """
        `jsdoc_template` on several declarators (plan 28, T-86): `split_declarations` splits the statement in the first
        pass and each declarator gets its template in the next one, within the passes of one run.

        Returns
        ----------
        None
            Nothing.
    """
    fixed, applied, left = unsafe_fix_run("export const a = 1, b = 2;\n")
    Assertion("/** Describes `a`. */\n" in fixed and "/** Describes `b`. */\n" in fixed and "a = 1;\n" in fixed and "b = 2;\n" in fixed,
              f"two statements, two templates: {fixed!r}")
    Assertion.eq(applied.count("jsdoc_template"), 2, "two template fixes")
    Assertion.eq(left.get("TSGOOGLE-J11", 0), 0, "no undocumented export left")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the unsafe documentation fixers of jccs_typescript.fixers.comments: JSDoc templates of exports, comment
# conversions, type removal, parameter property docs, JSDoc before decorators, the comments-only proof, and that the
# Google or core preset finds nothing new in a fixed file.
JTT_TYPESCRIPT_UNITS_Fixers_Documentation: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Documentation.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Documentation.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Documentation))
