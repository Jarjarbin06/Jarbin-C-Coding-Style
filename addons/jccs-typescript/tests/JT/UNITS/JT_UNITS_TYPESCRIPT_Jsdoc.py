from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.constants import AFTER_DECORATORS
from jccs_typescript.jsdoc import ATTACHED, DETACHED, JSDOC_KEY, JsdocBlock, JsdocModel, attached_docs, doc_of, docs_of, jsdoc_blocks, jsdoc_model, parse_jsdoc
from jccs_typescript.lexer import TsToken, tokenize
from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, corpus, suite_exit_code


def _block(text: str) -> JsdocBlock:
    """
        The block of the first JSDoc token of a text, parsed without the tree.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        JsdocBlock
            The block.
    """
    token: TsToken = next(token for token in tokenize(text) if token.kind == "jsdoc")
    return parse_jsdoc(token)


def _model(text: str, path: str = "sample.ts") -> tuple[TypeScriptUnit, JsdocModel]:
    """
        A unit and its JSDoc model, asserting that the build went through.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Relative path.

        Returns
        ----------
        tuple[TypeScriptUnit, JsdocModel]
            The unit and the model.
    """
    unit: TypeScriptUnit = analyse(text, path)
    model: JsdocModel = jsdoc_model(unit)
    Assertion.eq(model.failure, "", f"{text[:40]!r}: no build failure")
    return unit, model


def _targets(model: JsdocModel) -> list[tuple[str, str | None, str | None]]:
    """
        (position, target kind, target name) of every block.

        Parameters
        ----------
        model : JsdocModel
            The model.

        Returns
        ----------
        list[tuple[str, str | None, str | None]]
            The triples, in source order.
    """
    return [(block.position, block.target.kind if block.target is not None else None, block.target.name if block.target is not None else None)
            for block in model.blocks]


def JT_lines_without_prefix() -> None:
    """
        Lines lose `/**`, the leading whitespace, one `*` and one space, and `*/`; continuation indentation is kept;
        positions are exact; a line without `*` is flagged.

        Returns
        ----------
        None
            Nothing.
    """
    block: JsdocBlock = _block("  /**\n   * First line.\n   *     indented\n   no star\n   */")
    Assertion.eq([line.content for line in block.lines], ["", "First line.", "    indented", "no star", ""], "contents")
    Assertion.eq([line.text for line in block.lines], ["", "First line.", "indented", "no star", ""], "texts")
    Assertion.eq([line.indent for line in block.lines], [0, 0, 4, 0, 0], "indents")
    Assertion.eq([line.star for line in block.lines], [True, True, True, False, False], "star prefixes")
    Assertion.eq([(line.line, line.column) for line in block.lines[:3]], [(1, 6), (2, 6), (3, 6)], "positions of the contents")
    crlf: JsdocBlock = _block("/**\r\n * a\r\n * b\r\n */")
    Assertion.eq([line.text for line in crlf.lines], ["", "a", "b", ""], "CRLF line breaks")
    Assertion.eq(_block("/** one line */").lines[0].text, "one line", "single line")


def JT_description_and_tags() -> None:
    """
        The description, block tags with their type, parameter name, optional form and default, text, and wrap lines
        with their indentation.

        Returns
        ----------
        None
            Nothing.
    """
    block: JsdocBlock = _block("/**\n * Summary line.\n * More text.\n *\n * @param {string} name The name,\n *     wrapped.\n"
                               " * @param [count=3] How many.\n * @param {{a: {b: number}}} nested Nested braces.\n"
                               " * @returns {number} The result.\n * @template T\n * @deprecated Use other.\n */")
    Assertion.eq(block.description, "Summary line.\nMore text.", "description")
    Assertion.eq([line.line for line in block.description_lines], [2, 3], "description lines")
    Assertion.eq([tag.name for tag in block.tags], ["param", "param", "param", "returns", "template", "deprecated"], "tag names")
    name, count, nested, returned, template, deprecated = block.tags
    Assertion.eq((name.type, name.parameter, name.text), ("string", "name", "The name,\nwrapped."), "@param with a type")
    Assertion.eq([line.indent for line in name.continuations], [4], "wrap line indentation")
    Assertion.eq((name.line, name.column), (5, 4), "tag position")
    Assertion.eq((count.type, count.parameter, count.optional, count.default, count.text), (None, "count", True, "3", "How many."), "optional")
    Assertion.eq((nested.type, nested.parameter), ("{a: {b: number}}", "nested"), "nested braces in a type")
    Assertion.eq((returned.type, returned.parameter, returned.text), ("number", None, "The result."), "@returns")
    Assertion.eq(template.parameter, "T", "@template names a type parameter")
    Assertion.eq(deprecated.text, "Use other.", "@deprecated text")
    Assertion(block.has_tag("returns") and len(block.tags_named("param")) == 3, "has_tag, tags_named")
    unclosed: JsdocBlock = _block("/** @param {string name */")
    Assertion(not unclosed.tags[0].type_closed, "an unclosed type expression")


def JT_inline_tags() -> None:
    """
        Inline tags `{@link ...}` with their text and position, anywhere in the comment.

        Returns
        ----------
        None
            Nothing.
    """
    block: JsdocBlock = _block("/**\n * See {@link Foo.bar the bar} and {@linkcode Baz}.\n * @param x Like {@link Qux}.\n */")
    Assertion.eq([(tag.name, tag.text) for tag in block.inline_tags], [("link", "Foo.bar the bar"), ("linkcode", "Baz"), ("link", "Qux")],
                 "inline tags")
    Assertion.eq((block.inline_tags[0].line, block.inline_tags[0].column), (2, 8), "inline tag position")
    Assertion.eq(_block("/** {@inheritDoc} */").inline_tags[0].name, "inheritDoc", "a tag without text")


def JT_forms() -> None:
    """
        Single-line form, multi-line form (`/**` and `*/` alone, every line starred), and the broken forms.

        Returns
        ----------
        None
            Nothing.
    """
    single: JsdocBlock = _block("/** Short. */")
    Assertion(single.single_line and not single.multi_line_form, "single line")
    good: JsdocBlock = _block("/**\n * Text.\n */")
    Assertion(good.multi_line_form and good.opening_alone and good.closing_alone and good.starred, "multi-line form")
    Assertion(not _block("/** Text.\n * More.\n */").multi_line_form, "text on the opening line")
    Assertion(not _block("/**\n * Text. */").multi_line_form, "text on the closing line")
    Assertion(not _block("/**\n Text.\n */").multi_line_form, "a line without star")
    unterminated: JsdocBlock = _block("/**\n * never closed")
    Assertion(not unterminated.terminated and not unterminated.closing_alone, "unterminated")
    Assertion.eq(unterminated.lines[-1].text, "never closed", "an unterminated comment keeps its text")


def JT_attachment() -> None:
    """
        Attachment to the next declaration, through blank lines and other comments, skipping `export`, `export default`
        (the declaration), with `declare` and decorators part of the declaration.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("/** f */\n\n// line comment\nfunction f() {}\n/** C */ export class C {}\n/** D */\nexport default function d() {}\n"
                      "/** v */ export const v = 1;\n/** E */ @dec class E {}\n/** G */ @dec export class G {}\n/** x */ declare const x: number;\n"
                      "/** I */ interface I {}\n/** T */ type T = 1;\n/** N */ namespace N {}\n/** e */ export default 1 + 1;\n/** s */ f();\n")
    Assertion.eq(_targets(model), [
        (ATTACHED, "function_declaration", "f"), (ATTACHED, "class_declaration", "C"), (ATTACHED, "function_declaration", "d"),
        (ATTACHED, "variable_statement", None), (ATTACHED, "class_declaration", "E"), (ATTACHED, "class_declaration", "G"),
        (ATTACHED, "variable_statement", None), (ATTACHED, "interface_declaration", "I"), (ATTACHED, "type_alias", "T"),
        (ATTACHED, "namespace_declaration", "N"), (ATTACHED, "export_declaration", None), (ATTACHED, "expression_statement", None),
    ], "targets")


def JT_members_and_parameters() -> None:
    """
        Attachment to class members, interface members, enum members, object-literal properties and parameters.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("class A {\n  /** p */ p = 1;\n  /** m */ m() {}\n  /** g */ get g() { return 1; }\n  /** c */ constructor(/** a */ a: number) {}\n}\n"
                      "interface I {\n  /** q */ q: number;\n  /** r */ r(): void;\n}\nenum E {\n  /** X */ X,\n}\nconst o = {\n  /** k */ k: 1,\n};\n")
    Assertion.eq(_targets(model), [
        (ATTACHED, "property_declaration", "p"), (ATTACHED, "method_declaration", "m"), (ATTACHED, "accessor", "g"),
        (ATTACHED, "constructor", "constructor"), (ATTACHED, "parameter", "a"), (ATTACHED, "property_signature", "q"),
        (ATTACHED, "method_signature", "r"), (ATTACHED, "enum_member", "X"), (ATTACHED, "property_assignment", "k"),
    ], "member targets")


def JT_after_decorators() -> None:
    """
        A JSDoc between the decorators of a declaration and the declaration is attached, flagged AFTER_DECORATORS.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("@Component({})\n/** After. */\nexport class Widget {\n  @Input()\n  /** Member. */\n  name = '';\n"
                      "  /** Before. */\n  @Output() change = 1;\n}\n@a @b /** Class. */ class Plain {}\n")
    Assertion.eq(_targets(model), [
        (AFTER_DECORATORS, "class_declaration", "Widget"), (AFTER_DECORATORS, "property_declaration", "name"),
        (ATTACHED, "property_declaration", "change"), (AFTER_DECORATORS, "class_declaration", "Plain"),
    ], "after decorators")


def JT_detached() -> None:
    """
        Detached JSDoc: before a closing brace, at the end of the file, before nothing documentable; trailing JSDoc
        after code on the same line is recognisable.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("function f() {\n  return 1;\n  /** end of body */\n}\nconst a = 1; /** trailing */\nconst b = 2;\n/** end of file */\n")
    blocks: tuple[JsdocBlock, ...] = model.blocks
    Assertion.eq([block.position for block in blocks], [DETACHED, ATTACHED, DETACHED], "positions")
    Assertion(blocks[0].target is None and not blocks[0].attached, "the end of a body documents nothing")
    Assertion(blocks[1].trailing and not blocks[0].trailing, "trailing after code on the same line")
    Assertion.eq(blocks[1].target.kind, "variable_statement", "a trailing JSDoc precedes the next statement, as TypeScript reads it")


def JT_several_blocks_and_file_level() -> None:
    """
        Several JSDoc before one node are all attached (`docs_of`, `attached_docs`); a file-level comment
        (`@fileoverview`, `@license`) keeps the TypeScript attachment but `docs_of` leaves it out by default.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("/**\n * @fileoverview The module.\n */\n\n/** First. */\n/** Second. */\nexport function f() {}\n")
    function: TsNode = unit.nodes("function_declaration")[0]
    Assertion(model.blocks[0].file_level and model.blocks[0].target is function, "the overview attaches like TypeScript does")
    Assertion.eq([block.description for block in docs_of(unit, function)], ["First.", "Second."], "docs_of: declaration docs")
    Assertion.eq(len(docs_of(unit, function, file_level=True)), 3, "docs_of with file-level comments")
    Assertion.eq([(node.kind, len(blocks)) for node, blocks in attached_docs(unit).items()], [("function_declaration", 3)], "attached_docs")
    jsdoc_node: TsNode = unit.nodes("jsdoc")[1]
    Assertion(doc_of(unit, jsdoc_node) is function and doc_of(unit, jsdoc_node.first) is function, "doc_of a node or a token")
    Assertion(model.block_of(jsdoc_node) is model.blocks[1], "block_of")


def JT_memo_shared() -> None:
    """
        The model is built once per unit, in its memo under JSDOC_KEY; the tokens are not modified.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("/** a */\nconst a = 1;\n")
    model: JsdocModel = jsdoc_model(unit)
    Assertion(jsdoc_model(unit) is model and unit.memo[JSDOC_KEY] is model and jsdoc_blocks(unit) is model.blocks, "one model per unit")
    Assertion(all(token.data is None for token in unit.tokens if token.kind == "jsdoc"), "tokens untouched")


def JT_hostile_inputs() -> None:
    """
        The model never raises and never fails: unterminated comments, error nodes, JSDoc in odd places, the valid
        corpus.

        Returns
        ----------
        None
            Nothing.
    """
    texts: list[str] = [
        "/**", "/** */", "/***/", "/** @", "/** @param {", "/** @param [", "/** {@link */", "/**\n*\n*\n", "class { /** x */ }",
        "@dec /** x */", "function f(/** x */) {}", "/** a */ } /** b */", "export /** x */ default 1;", "x = /** y */ (z);",
        "/** a */ @ @ class", "/**   * line */ let a;",
    ]
    for text in texts:
        unit: TypeScriptUnit = analyse(text)
        model: JsdocModel = jsdoc_model(unit)
        Assertion.eq(model.failure, "", f"{text!r}: no failure")
        for block in model.blocks:
            _ = (block.multi_line_form, block.description, block.tags, block.file_level)
    for name, content in corpus().items():
        unit = analyse(content, name)
        Assertion.eq(jsdoc_model(unit).failure, "", f"{name}: no failure")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.jsdoc (plan 27, section 5.5): lines, description, block and inline tags, forms, attachment
# (decorators, export, members, parameters), detached and file-level comments, memo, robustness.
JTT_TYPESCRIPT_UNITS_Jsdoc: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Jsdoc.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Jsdoc.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Jsdoc))
