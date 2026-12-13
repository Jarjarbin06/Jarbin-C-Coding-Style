from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.nodes import NODE_KINDS, TsNode
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, assert_lossless, corpus, kinds, only, statements, suite_exit_code


def JT_valid_corpus() -> None:
    """
        Every file of the committed valid corpus parses with zero error nodes, losslessly, with node kinds of the
        vocabulary only.

        Returns
        ----------
        None
            Nothing.
    """
    for name, content in corpus().items():
        unit: TypeScriptUnit = analyse(content, name)
        Assertion.eq([(node.line, node.fields.get("reason")) for node in unit.errors], [], f"{name}: no error node")
        Assertion.eq((unit.confidence, unit.fallback), ("full", ""), f"{name}: full confidence")
        assert_lossless(unit, name)
        Assertion.eq({node.kind for node in unit.tree.walk()} - NODE_KINDS, set(), f"{name}: node kinds")


def JT_modules() -> None:
    """
        Imports (default, named, namespace, side effect, `import type`, inline `type`, attributes), `import =`, and
        exports (named, default, star, assignment, re-export, `export type`, `export as namespace`, declarations).

        Returns
        ----------
        None
            Nothing.
    """
    forms: list[tuple[str, str, bool]] = [(node.fields["form"], node.fields["module"], node.fields["type_only"]) for node in statements(
        "import a from 'a';\nimport {b, type c as d} from 'b';\nimport * as e from 'e';\nimport 'f';\nimport type G from 'g';\n"
        "import h, {i} from 'h';\nimport j from './j.json' with {type: 'json'};\n")]
    Assertion.eq(forms, [("default", "a", False), ("named", "b", False), ("namespace", "e", False), ("side_effect", "f", False), ("default", "g", True),
                         ("named", "h", False), ("default", "./j.json", False)], "import forms")
    specifiers: list[TsNode] = kinds(analyse("import {b, type c as d} from 'b';"), "import_specifier")
    Assertion.eq([(node.name, node.fields["alias"], node.fields["type_only"]) for node in specifiers], [("b", None, False), ("c", "d", True)], "specifiers")
    equals: list[TsNode] = statements("import x = require('y');\nimport z = A.B.C;\n")
    Assertion.eq([(node.kind, node.fields["external"], node.fields.get("target")) for node in equals],
                 [("import_equals", True, None), ("import_equals", False, "A.B.C")], "import equals")
    exports: list[tuple[str, bool]] = [(node.fields["form"], node.fields["type_only"]) for node in statements(
        "export {a, b as c};\nexport {d} from 'd';\nexport * from 'e';\nexport * as f from 'f';\nexport type {G} from 'g';\n"
        "export default 1;\nexport const h = 1;\nexport = i;\nexport as namespace J;\nexport type * from 'k';\n")]
    Assertion.eq(exports, [("named", False), ("reexport", False), ("star", False), ("star", False), ("reexport", True), ("default", False),
                           ("named", False), ("assignment", False), ("as_namespace", False), ("star", True)], "export forms")
    exported: TsNode = statements("export abstract class A {}")[0]
    Assertion.eq((exported.fields["declaration"].kind, exported.fields["declaration"].fields["exported"]), ("class_declaration", True), "exported declaration")


def JT_declarations() -> None:
    """
        `var`, `let`, `const`, `using`, `await using`, several declarators, definite assignment, destructuring
        patterns, functions and overloads, generators, async functions, enums, namespaces, `declare global`.

        Returns
        ----------
        None
            Nothing.
    """
    keywords: list[str] = [node.fields["keyword"] for node in statements(
        "var a = 1, b;\nlet c!: number;\nconst d = 1;\nusing e = f();\nasync function g() { await using h = i(); }\n")
        if node.kind == "variable_statement"]
    Assertion.eq(keywords, ["var", "let", "const", "using"], "keywords")
    Assertion.eq(only("async function g() { await using h = i(); }", "variable_statement").fields["keyword"], "await using", "await using")
    Assertion.eq(only("let c!: number;", "variable_declarator").fields.get("definite"), True, "definite assignment")
    pattern: TsNode = only("const {a, b: [c, , d = 1, ...e], ...f} = g;", "variable_declarator").fields["binding"]
    Assertion.eq((pattern.kind, pattern.fields["shape"], [node.name for node in pattern.children]), ("binding_pattern", "object", ["a", None, "f"]),
                 "object pattern")
    Assertion.eq([node.name for node in kinds(analyse("const [c, , d = 1, ...e] = g;"), "binding_element")], ["c", "d", "e"], "array pattern")
    functions: list[TsNode] = kinds(analyse("function f(a: string): void;\nfunction f(a: any) {}\nfunction* g() {}\nasync function h() {}\n"),
                                    "function_declaration")
    Assertion.eq([(node.name, node.fields["overload"], node.fields["generator"], node.fields["async"]) for node in functions],
                 [("f", True, False, False), ("f", False, False, False), ("g", False, True, False), ("h", False, False, True)], "functions")
    ambient: TsNode = only("declare function f(): void;", "function_declaration")
    Assertion.eq((ambient.fields["ambient"], ambient.fields["overload"]), (True, False), "ambient function")
    enums: list[TsNode] = kinds(analyse("const enum A { X = 1, Y }\ndeclare enum B { Z }\nenum C { 'q' = 2 }\n"), "enum_declaration")
    Assertion.eq([(node.name, node.fields["const"], node.fields["ambient"], len(node.fields["members"])) for node in enums],
                 [("A", True, False, 2), ("B", False, True, 1), ("C", False, False, 1)], "enums")
    spaces: list[TsNode] = kinds(analyse("namespace A.B {}\nmodule C {}\ndeclare module 'd' {}\ndeclare module 'e';\ndeclare global {}\n"),
                                 "namespace_declaration")
    Assertion.eq([(node.name, node.fields["keyword"], node.fields["ambient"], node.fields["string_name"], node.fields["global"]) for node in spaces],
                 [("A.B", "namespace", False, False, False), ("C", "module", False, False, False), ("d", "module", True, True, False),
                  ("e", "module", True, True, False), ("global", "module", True, False, True)], "namespaces")
    Assertion.eq(only("type A<T = string> = T[];", "type_alias").name, "A", "type alias")
    Assertion.eq(only("interface A<T> extends B, C<T> { x: T }", "interface_declaration").fields["heritage"][0].children[1].name, "C", "interface")


def JT_classes() -> None:
    """
        Class members with their modifiers and fields: properties, methods and overloads, constructors with
        parameter properties, accessors, index signatures, static blocks, `#private` names, decorators, `;` elements,
        `extends` and `implements` clauses.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse(
        "@d() export abstract class A<T> extends B<T> implements I, J {\n"
        "  private static readonly x?: number = 1;\n  declare y: string;\n  accessor z = 0;\n  #w!: T;\n  'q-name' = 1;\n  [k]: number;\n"
        "  [key: string]: unknown;\n  static { init(); }\n  ;\n"
        "  constructor(public a: string, protected readonly b = 2) { super(); }\n"
        "  m(): void;\n  m(x?: number): void {}\n  abstract n(): void;\n  override async *o() {}\n"
        "  get p(): number { return 1 }\n  set p(v) {}\n  @e protected q() {}\n  static = 1;\n  get() {}\n}\n")
    Assertion.eq(unit.errors, (), "no error node")
    members: list[TsNode] = [node for node in unit.tree.walk() if node.parent is not None and node.parent.kind == "class_declaration"
                             and node.kind not in ("identifier", "type_parameter", "heritage_clause", "decorator")]
    Assertion.eq([node.kind for node in members], ["property_declaration"] * 6 + ["index_signature", "static_block", "semicolon_element", "constructor"]
                 + ["method_declaration"] * 4 + ["accessor", "accessor", "method_declaration", "property_declaration", "method_declaration"], "member kinds")
    first: TsNode = members[0]
    Assertion.eq((first.fields["visibility"], first.fields["static"], first.fields["readonly"], first.fields["optional"]), ("private", True, True, True),
                 "modifiers")
    Assertion.eq((members[1].fields["declare"], members[2].fields["accessor"], members[3].fields["private_name"], members[4].fields["quoted_name"],
                  members[5].fields["computed_name"]), (True, True, True, True, True), "member flags")
    constructor: TsNode = members[9]
    Assertion.eq([parameter.fields["property_modifiers"] for parameter in constructor.fields["parameters"]], [("public",), ("protected", "readonly")],
                 "parameter properties")
    Assertion.eq([(node.fields["overload"], node.fields["abstract"]) for node in members[10:13]], [(True, False), (False, False), (False, True)], "overloads")
    Assertion.eq((members[13].fields["override"], members[13].fields["async"], members[13].fields["generator"]), (True, True, True), "override async *")
    Assertion.eq([node.fields["kind"] for node in members[14:16]], ["get", "set"], "accessors")
    Assertion.eq([node.name for node in members[17:]], ["static", "get"], "modifier words as names")
    declaration: TsNode = kinds(unit, "class_declaration")[0]
    Assertion.eq([(clause.fields["token"], len(clause.children)) for clause in declaration.fields["heritage"]], [("extends", 1), ("implements", 2)], "heritage")
    Assertion.eq((declaration.fields["abstract"], declaration.first.text), (True, "@"), "abstract, starts at its decorator")


def JT_statements() -> None:
    """
        Every statement: block, empty, expression, `if` / `else` chains, the `for` forms, `while`, `do...while`,
        `switch`, labels, `break`, `continue`, `return`, `throw`, `try` (optional catch binding), `with`, `debugger`.

        Returns
        ----------
        None
            Nothing.
    """
    nodes: list[TsNode] = statements(
        "{}\n;\nx;\nif (a) b; else if (c) d; else e;\nfor (let i = 0; i < n; i++) {}\nfor (const k in o) {}\nfor await (const v of s) {}\n"
        "while (a) {}\ndo {} while (a);\nswitch (a) { case 1: break; default: }\nl: for (;;) { continue l; }\nfunction f() { return; }\n"
        "throw e;\ntry {} catch {} finally {}\nwith (o) {}\ndebugger;\n")
    Assertion.eq([node.kind for node in nodes], ["block", "empty_statement", "expression_statement", "if", "for_statement", "for_in_statement", "for_of_statement",
                                                 "while_statement", "do_statement", "switch", "labeled_statement", "function_declaration", "throw", "try",
                                                 "with_statement", "debugger_statement"], "statement kinds")
    chain: TsNode = nodes[3]
    Assertion.eq([node.kind for node in chain.walk() if node.kind in ("if", "else")], ["if", "else", "if", "else"], "else if chain")
    Assertion.eq(nodes[6].fields["await"], True, "for await")
    Assertion.eq([node.kind for node in nodes[9].children], ["identifier", "case", "default"], "switch clauses")
    Assertion.eq(nodes[13].fields["handler"].fields["binding"], None, "optional catch binding")
    long_chain: str = "if (a) {}" + " else if (a) {}" * 300 + " else {}"
    Assertion.eq(analyse(long_chain).errors, (), "300 else-if links are not too deep")


def JT_expressions() -> None:
    """
        Expressions: precedence, logical operators, assignments, optional chaining, `new`, tagged templates,
        `yield`, `await`, `import()`, `import.meta`, `new.target`, `as`, `as const`, `satisfies`, `<T>x`, non-null,
        instantiation expressions, object literal members, spread, update and unary operators.

        Returns
        ----------
        None
            Nothing.
    """
    binary: TsNode = statements("a + b * c ** d ** e;")[0].children[0]
    Assertion.eq((binary.fields["operator"], binary.fields["right"].fields["operator"], binary.fields["right"].fields["right"].fields["right"].fields["operator"]),
                 ("+", "*", "**"), "precedence and right-associative **")
    Assertion.eq([node.fields["operator"] for node in kinds(analyse("a ?? b || c;"), "logical")], ["??", "||"], "logical")
    Assertion.eq([node.fields["operator"] for node in kinds(analyse("a = b += c ??= d;"), "assignment")], ["=", "+=", "??="], "right-associative assignments")
    chain: list[bool] = [node.fields["optional"] for node in kinds(analyse("a?.b.c?.[d]?.(e);"), "member_access", "element_access", "call")]
    Assertion.eq(sorted(chain), [False, True, True, True], "optional chain")
    Assertion.eq([node.fields["has_arguments"] for node in kinds(analyse("new A; new B<T>(1); new new C()();"), "new_expression")],
                 [False, True, True, True], "new with and without arguments")
    Assertion.eq(only("f`a${b}`;", "tagged_template").name, "f", "tagged template")
    Assertion.eq(only("function* g() { yield* h(); }", "yield").fields["delegate"], True, "yield*")
    Assertion.eq(only("async function f() { await g(); }", "await").kind, "await", "await")
    Assertion.eq(only("import('./m');", "call").fields["dynamic_import"], True, "dynamic import")
    Assertion.eq([node.name for node in kinds(analyse("import.meta.url; function f() { new.target; }"), "member_access")
                  if node.fields.get("meta")], ["import.meta", "new.target"], "meta properties")
    Assertion.eq([(node.kind, node.fields.get("const"), node.fields.get("style")) for node in kinds(
        analyse("a as T; b as const; c satisfies U; <V>d; <const>['x'];"), "as_expression", "satisfies_expression", "type_assertion")],
        [("as_expression", False, "as"), ("as_expression", True, "as"), ("satisfies_expression", False, "as"), ("type_assertion", False, "angle"),
         ("type_assertion", True, "angle")],
        "type assertions")
    Assertion.eq(only("a!.b;", "non_null").kind, "non_null", "non-null")
    Assertion.eq(only("const f = g<string>;", "instantiation_expression").name, "g", "instantiation expression")
    members: list[TsNode] = kinds(analyse("o = {a, b: 1, 'c': 2, [d]: 3, e() {}, get f() { return 1 }, ...g, h = 1};"), "property_assignment", "accessor", "spread")
    Assertion.eq([(node.kind, node.fields.get("shorthand"), node.fields.get("quoted"), node.fields.get("computed"), node.fields.get("method")) for node in members],
                 [("property_assignment", True, False, False, False), ("property_assignment", False, False, False, False),
                  ("property_assignment", False, True, False, False), ("property_assignment", False, False, True, False),
                  ("property_assignment", False, False, False, True), ("accessor", False, False, False, False), ("spread", None, None, None, None),
                  ("property_assignment", True, False, False, False)], "object literal members")
    Assertion.eq([(node.fields["operator"], node.fields["prefix"]) for node in kinds(analyse("++a; b--;"), "update")], [("++", True), ("--", False)], "updates")
    Assertion.eq([node.kind for node in kinds(analyse("!a; typeof b; void c; delete d.e;"), "unary", "typeof", "void", "delete")],
                 ["unary", "typeof", "void", "delete"], "unary operators")
    Assertion.eq(only("(a, b);", "comma").kind, "comma", "comma")
    Assertion.eq(only("x = #p in o;", "binary").fields["left"].fields["private"], True, "private name in")
    Assertion.eq(only("const r = /a/g.test(s) ? 1 : 2;", "conditional").kind, "conditional", "conditional")


def JT_ambiguities() -> None:
    """
        The "Ambiguities" table: arrow or parenthesised expression, `<` as type arguments or less-than, `<T>x` in
        `.ts`, contextual words at statement start, modifiers or member names, `let` as an identifier, block at
        statement start, decorator forms.

        Returns
        ----------
        None
            Nothing.
    """
    arrows: list[TsNode] = kinds(analyse("f((a, b) => a, (c) => c, d => d, async (e) => e, async f => f, (g: T): U => g, () => 1, ({h}) => h);"),
                                 "arrow_function")
    Assertion.eq([(node.fields["async"], node.fields["parenthesized_parameters"]) for node in arrows],
                 [(False, True), (False, True), (False, False), (True, True), (True, False), (False, True), (False, True), (False, True)], "arrows")
    Assertion.eq(kinds(analyse("x = (a, b);\ny = (c);\nz = async(d);"), "arrow_function"), [], "parenthesised expressions and an async call")
    Assertion.eq(only("x = a ? (b) : c => d;", "conditional").fields["consequent"].kind, "parenthesized", "?: true branch")
    Assertion.eq(only("x = a ? (b): T => c : d;", "conditional").fields["consequent"].kind, "arrow_function", "arrow with a return type in ?:")
    Assertion.eq(len(only("f<T>(x);", "call").fields["type_arguments"]), 1, "type arguments")
    Assertion.eq(sorted(node.fields["operator"] for node in kinds(analyse("a < b > c;"), "binary")), ["<", ">"], "two comparisons")
    Assertion.eq(sorted(node.fields["operator"] for node in kinds(analyse("a < b + 1 > (c);"), "binary")), ["+", "<", ">"], "no valid type list")
    Assertion.eq(only("for (let i = 0; i < n; i++) {}", "binary").fields["operator"], "<", "less-than in a for header")
    Assertion.eq(only("const f = <T>(x: T) => x;", "arrow_function").fields["type_parameters"][0].name, "T", "generic arrow in .ts")
    Assertion.eq(only("const v = <T>x;", "type_assertion").fields["style"], "angle", "type assertion in .ts")
    words: list[str] = [node.kind for node in statements("type = 1;\ndeclare;\nnamespace;\nabstract = 2;\nmodule.exports = 3;\nglobal.x = 4;\n")]
    Assertion.eq(words, ["expression_statement"] * 6, "contextual words used as values")
    Assertion.eq([node.kind for node in statements("type\nT = 1;")], ["expression_statement", "expression_statement"], "type then a line break")
    members: list[str | None] = [node.name for node in kinds(analyse("class A { get; set = 1; static; async() {} readonly\nx = 1; }"),
                                                              "property_declaration", "method_declaration")]
    Assertion.eq(members, ["get", "set", "static", "async", "readonly", "x"], "modifier words as member names")
    Assertion.eq([node.kind for node in statements("let [a] = b;\nlet\nc = 1;\nlet = 2;\n")], ["variable_statement", "variable_statement", "expression_statement"],
                 "let as an identifier")
    Assertion.eq([node.kind for node in statements("{ a: 1 }\n({ b: 1 });\n")], ["block", "expression_statement"], "block or object literal")
    Assertion.eq([node.fields["name"] for node in kinds(analyse("@a @b.c @d() @e.f<T>(1) @(g()) class A {}"), "decorator")], ["a", "b.c", "d", "e.f", None],
                 "decorator forms")
    Assertion.eq(len(analyse("@1 class A {}").errors), 1, "a decorator of another form is an error")


def JT_recovery() -> None:
    """
        A region the grammar cannot parse becomes one `error` node that ends at `;`, at a line break before a
        statement keyword or a member, or at the closing `}` of the body; the next statements are still parsed and
        the unit is `partial`.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("class Broken {\n  method(: void {}\n  ok() {}\n}\nfunction valid(x: number) {\n  return x + 1;\n}\n")
    Assertion.eq((len(unit.errors), [node.name for node in kinds(unit, "function_declaration", "method_declaration")]), (1, ["ok", "valid"]),
                 "broken member")
    Assertion.eq(unit.confidence, "partial", "partial confidence")
    statement: TypeScriptUnit = analyse("let x = 1 2;\nconst y = 3;\nfoo(a, b c);\nlet z = {\n  a: 1 b,\n};\nz;\n")
    Assertion.eq([node.kind for node in statement.tree.children], ["error", "variable_statement", "error", "error", "expression_statement"], "statement errors")
    line_break: TypeScriptUnit = analyse("x = (1 +\nconst y = 2;\n")
    Assertion.eq([node.kind for node in line_break.tree.children], ["error", "variable_statement"], "region ends before a statement keyword")
    block: TypeScriptUnit = analyse("function f() {\n  let a = ];\n  return 1;\n}\nf();\n")
    Assertion.eq([node.kind for node in kinds(block, "error", "return", "function_declaration", "expression_statement")],
                 ["function_declaration", "error", "return", "expression_statement"], "error inside a block")
    Assertion.eq([node.kind for node in analyse("}\nx;").tree.children], ["error", "expression_statement"], "stray }")
    unclosed: TypeScriptUnit = analyse("function f() {\n  return 1;\n")
    Assertion.eq((kinds(unclosed, "function_declaration")[0].name, len(unclosed.errors)), ("f", 1), "unclosed body keeps its function")
    Assertion.eq(len(analyse("throw\nnew Error();").errors), 1, "line break after throw")


def JT_object_binding_elements() -> None:
    """
        The property elements of an object destructuring pattern have the fields `shorthand`, `computed` and
        `quoted`; a computed or quoted key without `: target` is refused.

        Returns
        ----------
        None
            Nothing.
    """
    elements: list[TsNode] = kinds(analyse("const {a, b: c, [d]: e, 'f': g, h = 1, ...i} = j;"), "binding_element")
    Assertion.eq([(node.name, node.fields.get("shorthand"), node.fields.get("computed"), node.fields.get("quoted"), node.fields.get("rest", False))
                  for node in elements],
                 [("a", True, False, False, False), ("c", False, False, False, False), ("e", False, True, False, False),
                  ("g", False, False, True, False), ("h", True, False, False, False), ("i", None, None, None, True)], "element fields")
    Assertion.eq(kinds(analyse("const {[d]: e} = j;"), "binding_element")[0].fields["property"].kind, "identifier", "computed key node")
    Assertion.eq(len(analyse("const {[d]} = j;").errors), 1, "a computed key needs a target")
    Assertion.eq(len(analyse("const {'f'} = j;").errors), 1, "a quoted key needs a target")


def JT_export_specifiers() -> None:
    """
        An export specifier has `local` (the name in this file or in the re-exported module) and `exported` (the
        name it is exported under); an import specifier keeps `local` as its local binding.

        Returns
        ----------
        None
            Nothing.
    """
    specifiers: list[TsNode] = kinds(analyse("export {a, b as c};\nexport {default as x, y} from 'm';\nexport {'q-r' as s} from 'n';\n"),
                                     "export_specifier")
    Assertion.eq([(node.name, node.fields["alias"], node.fields["local"], node.fields["exported"]) for node in specifiers],
                 [("a", None, "a", "a"), ("b", "c", "b", "c"), ("default", "x", "default", "x"), ("y", None, "y", "y"), ("q-r", "s", "q-r", "s")],
                 "local and exported names")
    imported: TsNode = only("import {a as b} from 'm';", "import_specifier")
    Assertion.eq((imported.name, imported.fields["local"], "exported" in imported.fields), ("a", "b", False), "import specifier")


def JT_this_parameter_and_assertions() -> None:
    """
        A `this` parameter has field `this_parameter` and a `this` binding; `<const>x` is an angle-bracket const
        assertion without type.

        Returns
        ----------
        None
            Nothing.
    """
    parameters: list[TsNode] = kinds(analyse("function f(this: Window, x: number) {}"), "parameter")
    Assertion.eq([(node.name, node.fields["this_parameter"], node.fields["binding"].kind) for node in parameters],
                 [("this", True, "this"), ("x", False, "identifier")], "this parameter")
    assertion: TsNode = only("let v = <const>['x'];", "type_assertion")
    Assertion.eq((assertion.fields["const"], assertion.fields["type"], assertion.fields["expression"].kind, assertion.first.text),
                 (True, None, "array_literal", "<"), "const assertion")
    Assertion.eq(only("let v = <const T,>(x: T) => x;", "arrow_function").fields["type_parameters"][0].fields["const"], True,
                 "a const type parameter is not a const assertion")
    Assertion.eq(len(analyse("let v = <const>['x'];", "v.tsx").errors) > 0, True, "no angle assertion in tsx")


def JT_ambient_bodies() -> None:
    """
        Declarations inside `declare namespace`, `declare module "x"`, `declare global` and a declaration file get
        field `ambient`; the same declarations outside do not.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "const a: number; let b: string; function c(): void; class D {} interface E {} type F = 1; enum G {} namespace H { var i: 1; }"
    declared: list[str] = ["variable_statement", "function_declaration", "class_declaration", "interface_declaration", "type_alias", "enum_declaration",
                           "namespace_declaration"]
    for text in (f"declare namespace N {{ {body} }}", f"declare module 'm' {{ {body} }}", f"declare global {{ {body} }}"):
        nodes: list[TsNode] = [node for node in kinds(analyse(text), *declared) if node.first is not None and node.first.offset > 0]
        Assertion.eq([(node.kind, node.fields.get("ambient")) for node in nodes if node.fields.get("ambient") is not True], [], f"ambient in {text[:18]}")
        Assertion.eq(len(nodes), 9, f"declarations in {text[:18]}")
    in_file: list[TsNode] = kinds(analyse("const a: number;\ninterface E {}\ntype F = 1;\n", "types.d.ts"), "variable_statement", "interface_declaration", "type_alias")
    Assertion.eq([node.fields["ambient"] for node in in_file], [True, True, True], "declaration file")
    plain: list[TsNode] = kinds(analyse("namespace N { const a = 1; interface E {} type F = 1; function c() {} }"), *declared)
    Assertion.eq([node.fields.get("ambient") for node in plain], [False, False, False, False, False], "not ambient outside declare")


def JT_selection_fields() -> None:
    """
        Fields that `where.field.<name>` keys of the rules select on: `parent_relative` of imports, `renamed` of
        import and export specifiers, `computed_key` of computed member names, `has_initializer` of parameters,
        `has_constraint` of type parameters and `mixed` of logical expressions.

        Returns
        ----------
        None
            Nothing.
    """
    imports: list[TsNode] = statements("import '../a';\nimport {b} from '../../b';\nimport * as c from './c';\nimport d from 'd';\n")
    Assertion.eq([node.fields["parent_relative"] for node in imports], [True, True, False, False], "parent_relative")
    specifiers: list[TsNode] = kinds(analyse("import {a, b as c} from 'x';\nexport {a as d, c};\n"), "import_specifier", "export_specifier")
    Assertion.eq([(node.kind, node.fields["renamed"]) for node in specifiers],
                 [("import_specifier", False), ("import_specifier", True), ("export_specifier", True), ("export_specifier", False)], "renamed")
    members: list[TsNode] = kinds(analyse("class A {\n  [Symbol.iterator]() {}\n  [key]() {}\n  ['x']() {}\n  y() {}\n}\n"), "method_declaration")
    Assertion.eq([node.fields.get("computed_key") for node in members], ["Symbol.iterator", "key", None, None], "computed_key")
    parameters: list[TsNode] = kinds(analyse("function f(a: number, b = 1, c?: string, ...d: number[]) {}\n"), "parameter")
    Assertion.eq([node.fields["has_initializer"] for node in parameters], [False, True, False, False], "has_initializer")
    type_parameters: list[TsNode] = kinds(analyse("function g<T, U extends string = 'a'>(t: T, u: U) {}\n"), "type_parameter")
    Assertion.eq([node.fields["has_constraint"] for node in type_parameters], [False, True], "has_constraint")
    logical: list[TsNode] = kinds(analyse("x = a && b || c;\ny = (a && b) || c;\nz = a || b || c;\nw = a ?? b;\n"), "logical")
    Assertion.eq([(node.fields["operator"], node.fields["mixed"]) for node in logical],
                 [("||", True), ("&&", False), ("||", False), ("&&", False), ("||", False), ("||", False), ("??", False)], "mixed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.parser: every row of plan 27 section 5.3 (statements, declarations, modules, classes,
# expressions, ambiguities, recovery); the types and JSX have their own groups.
JTT_TYPESCRIPT_UNITS_Parser: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Parser.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Parser.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Parser))
