from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, assert_lossless, kinds, only, suite_exit_code


def JT_elements_and_fragments() -> None:
    """
        Elements, self-closing elements and fragments, with their children (text, expressions, elements).

        Returns
        ----------
        None
            Nothing.
    """
    element: TsNode = only("const v = <div id=\"a\">Hello {name}<br /></div>;", "jsx_element", "v.tsx")
    Assertion.eq((element.name, element.fields["closing_name"], [node.kind for node in element.children]),
                 ("div", "div", ["identifier", "jsx_attribute", "jsx_text", "jsx_expression", "jsx_self_closing", "identifier"]), "element")
    Assertion.eq([(node.name, node.column) for node in element.children if node.kind == "identifier"], [("div", 12), ("div", 43)], "tag name identifiers")
    fragment: TsNode = only("const v = <><a /><b /></>;", "jsx_fragment", "v.tsx")
    Assertion.eq([node.name for node in fragment.children], ["a", "b"], "fragment")
    nested: TypeScriptUnit = analyse("const v = <a><b><c>{x}</c></b></a>;", "v.tsx")
    Assertion.eq([node.name for node in kinds(nested, "jsx_element")], ["a", "b", "c"], "nested elements")


def JT_names_and_attributes() -> None:
    """
        Tag and attribute names with `-` and `:`, member tag names, spread attributes, attribute strings without
        escapes, expression and element values, boolean attributes, type arguments on a tag.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("const v = <svg:rect data-id=\"C:\\\" xlink:href='#a' {...rest} disabled on-click={f} icon=<i /> />;", "v.tsx")
    Assertion.eq(unit.errors, (), "no error node")
    Assertion.eq(kinds(unit, "jsx_self_closing")[0].name, "svg:rect", "namespaced tag")
    attributes: list[TsNode] = kinds(unit, "jsx_attribute", "jsx_spread_attribute")
    Assertion.eq([(node.kind, node.name) for node in attributes],
                 [("jsx_attribute", "data-id"), ("jsx_attribute", "xlink:href"), ("jsx_spread_attribute", None), ("jsx_attribute", "disabled"),
                  ("jsx_attribute", "on-click"), ("jsx_attribute", "icon")], "attributes")
    value: TsToken = attributes[0].fields["value"].first
    Assertion.eq((value.text, value.value, value.escapes), ("\"C:\\\"", "C:\\", ()), "JSX string without escapes")
    member: TsNode = only("const v = <Foo.Bar.Baz />;", "jsx_self_closing", "v.tsx")
    Assertion.eq((member.name, [(node.name, node.column) for node in member.children]), ("Foo.Bar.Baz", [("Foo", 12), ("Bar", 16), ("Baz", 20)]),
                 "member tag name")
    Assertion.eq([node.name for node in kinds(unit, "jsx_self_closing")[0].children if node.kind == "identifier"], ["svg", "rect"], "namespaced tag parts")
    Assertion.eq([node.kind for node in only("const v = <List<string> items={[]} />;", "jsx_self_closing", "v.tsx").children],
                 ["identifier", "keyword_type", "jsx_attribute"], "type arguments on a tag")


def JT_text() -> None:
    """
        JSX text keeps its whitespace and line breaks in the token text; quotes, apostrophes, `//`, `/*` and `>`-free
        punctuation in text are text; empty and comment-only containers are `jsx_expression` without expression.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "const v = (\n  <p>\n    Don't // stop \"here\" /* or */ & go\n    {/* note */}\n    {}\n  </p>\n);\n"
    unit: TypeScriptUnit = analyse(text, "v.tsx")
    Assertion.eq(unit.errors, (), "no error node")
    assert_lossless(unit, "JSX text")
    texts: list[str] = [token.text for token in unit.tokens if token.kind == "jsx_text"]
    Assertion.eq(texts, ["\n    Don't // stop \"here\" /* or */ & go\n    ", "\n    ", "\n  "], "text tokens")
    Assertion.eq([node.fields["expression"] for node in kinds(unit, "jsx_expression")], [None, None], "empty containers")
    Assertion.eq([token.kind for token in unit.tokens if token.text == "/* note */"], ["comment"], "comment inside a container")
    spread: TsNode = only("const v = <a>{...children}</a>;", "jsx_expression", "v.tsx")
    Assertion.eq(spread.fields["spread"], True, "spread child")


def JT_tsx_only() -> None:
    """
        JSX is on in `.tsx` only: there `<T,>(x) => x` and `<T extends U>(x) => x` are generic arrows and `<T>x` is
        not a type assertion; in `.ts` `<T>x` is a type assertion.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(only("const f = <T,>(x: T) => x;", "arrow_function", "v.tsx").fields["type_parameters"][0].name, "T", "<T,> generic arrow")
    Assertion.eq(only("const f = <T extends object>(x: T) => x;", "arrow_function", "v.tsx").fields["type_parameters"][0].name, "T", "<T extends> arrow")
    Assertion.eq(kinds(analyse("const v = <T>x</T>;", "v.tsx"), "jsx_element")[0].name, "T", "<T> is an element in .tsx")
    Assertion.eq(kinds(analyse("const v = <T>x;", "v.ts"), "type_assertion")[0].kind, "type_assertion", "<T>x in .ts")
    Assertion.eq(kinds(analyse("const v = <div></div>;", "v.ts"), "jsx_element"), [], "no JSX in .ts")


def JT_jsx_in_expressions() -> None:
    """
        JSX inside conditionals, logical operators, arrow bodies, calls and attribute values, and expressions after a
        closing tag.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("const v = a ? <b /> : <c>{d && <e>{f.map((g) => <h key={g}>{g > 1 ? 'x' : 'y'}</h>)}</e>}</c>;\nnext();\n", "v.tsx")
    Assertion.eq(unit.errors, (), "no error node")
    Assertion.eq([node.name for node in kinds(unit, "jsx_element", "jsx_self_closing")], ["b", "c", "e", "h"], "elements")
    Assertion.eq(len(kinds(unit, "expression_statement")), 1, "the next statement")
    broken: TypeScriptUnit = analyse("const v = <div><span>{y}</div>;\nok();\n", "v.tsx")
    Assertion.eq((len(broken.errors), len(kinds(broken, "expression_statement"))), (1, 1), "an unclosed element is one error")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.jsx and the JSX rescans of the lexer: the "JSX" row of plan 27 section 5.3.
JTT_TYPESCRIPT_UNITS_Jsx: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Jsx.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Jsx.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Jsx))
