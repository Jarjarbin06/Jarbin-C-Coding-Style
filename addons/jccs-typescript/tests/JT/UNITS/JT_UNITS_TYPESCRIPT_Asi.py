from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, kinds, only, statements, suite_exit_code


def _terminators(text: str) -> list[tuple[str, str]]:
    """
        (kind, terminator) of the top-level statements of a text that parses without error node.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[tuple[str, str]]
            The pairs.
    """
    return [(node.kind, node.fields.get("terminator", "")) for node in statements(text)]


def JT_terminator_values() -> None:
    """
        Field `terminator`: `explicit`, `asi_newline`, `asi_brace`, `asi_eof`, and `none` for statements that take no
        terminator.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_terminators("a;\nb\nfunction f() {}\nclass C {}\nif (a) {}\n{}\nc"),
                 [("expression_statement", "explicit"), ("expression_statement", "asi_newline"), ("function_declaration", "none"),
                  ("class_declaration", "none"), ("if", "none"), ("block", "none"), ("expression_statement", "asi_eof")], "values")
    Assertion.eq(only("function f() { return 1 }", "return").fields["terminator"], "asi_brace", "before }")
    Assertion.eq(_terminators("let a = 1\nconst b = 2;\ntype T = string\ninterface I {}\nimport x from 'x'\nexport {x}\nthrow e\n"),
                 [("variable_statement", "asi_newline"), ("variable_statement", "explicit"), ("type_alias", "asi_newline"),
                  ("interface_declaration", "none"), ("import_declaration", "asi_newline"), ("export_declaration", "asi_newline"),
                  ("throw", "asi_eof")], "declarations")


def JT_insertion_offsets() -> None:
    """
        Field `terminator_offset`: the offset of the `;`, or of the virtual semicolon right after the last token of
        the statement (where a rule reports and a fixer inserts `;`).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = 1  // comment\nb();\nc  \n"
    nodes: list[TsNode] = statements(text)
    Assertion.eq([node.fields["terminator_offset"] for node in nodes], [text.index("1") + 1, text.index(";"), text.rindex("c") + 1], "offsets")


def JT_restricted_productions() -> None:
    """
        No line break after `return`, `throw`, `break`, `continue`, `yield`, `async` before an arrow, before postfix
        `++` / `--` and before `=>`.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("function f() {\n  return\n  x\n}\n")
    Assertion.eq((only("function f() {\n  return\n  x\n}\n", "return").fields["argument"], len(kinds(unit, "expression_statement"))), (None, 1),
                 "return then a line break")
    Assertion.eq(_terminators("a\n++b"), [("expression_statement", "asi_newline"), ("expression_statement", "asi_eof")], "a then ++b")
    Assertion.eq(only("a\n++b", "update").fields["prefix"], True, "prefix on the next line")
    loop: TypeScriptUnit = analyse("l: for (;;) {\n  break\n  l\n  continue\n  l\n}\n")
    Assertion.eq([node.fields.get("label") for node in kinds(loop, "break", "continue")], [None, None], "break and continue without label")
    Assertion.eq(only("function* g() {\n  yield\n  x\n}\n", "yield").fields["argument"], None, "yield then a line break")
    Assertion.eq([node.kind for node in statements("async\nx => x")], ["expression_statement", "expression_statement"], "async then a line break")
    Assertion.eq(len(analyse("x = (a)\n=> a;").errors), 1, "line break before =>")
    Assertion.eq(len(analyse("throw\nnew Error();").errors), 1, "line break after throw")


def JT_no_insertion() -> None:
    """
        No semicolon is inserted where the next line continues the statement: `a` then `(b)`, then `[c]`, then a
        template, then `.d`, then an operator; a missing `;` on one line is an error.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(statements("a\n(b)")[0].children[0].kind, "call", "a then (b)")
    Assertion.eq(statements("a\n[b]")[0].children[0].kind, "element_access", "a then [b]")
    Assertion.eq(statements("a\n`b`")[0].children[0].kind, "tagged_template", "a then a template")
    Assertion.eq(statements("a\n.b\n.c()")[0].children[0].kind, "call", "member chain over lines")
    Assertion.eq(statements("a\n+ b")[0].children[0].kind, "binary", "operator on the next line")
    Assertion.eq([node.kind for node in statements("a\nas = 1")], ["expression_statement", "expression_statement"], "as on the next line starts a statement")
    Assertion.eq(len(analyse("a b").errors), 1, "missing ; on one line")


def JT_do_while_and_members() -> None:
    """
        `do ... while (x)` takes ASI even on the same line (`asi_do_while`); class, interface and type-literal members
        record their own separators.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_terminators("do x++; while (x < 3) y()"), [("do_statement", "asi_do_while"), ("expression_statement", "asi_eof")], "do-while")
    Assertion.eq(only("do {} while (a)\nx;", "do_statement").fields["terminator"], "asi_newline", "do-while then a line break")
    members: list[str] = [node.fields["terminator"] for node in kinds(analyse("class A {\n  a = 1\n  b = 2;\n  m() {}\n  c\n}"),
                                                                       "property_declaration", "method_declaration")]
    Assertion.eq(members, ["asi_newline", "explicit", "none", "asi_newline"], "class members")
    interface: list[str] = [node.fields["terminator"] for node in kinds(analyse("interface I {\n  a: string,\n  b: number;\n  c: boolean\n}"),
                                                                         "property_signature")]
    Assertion.eq(interface, ["comma", "explicit", "asi_newline"], "interface members")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of automatic semicolon insertion (plan 27, section 5.4).
JTT_TYPESCRIPT_UNITS_Asi: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Asi.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Asi.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Asi))
