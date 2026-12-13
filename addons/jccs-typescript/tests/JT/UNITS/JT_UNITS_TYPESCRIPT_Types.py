from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.nodes import TsNode

from ..helpers import analyse, kinds, only, suite_exit_code


def _type(text: str) -> TsNode:
    """
        The type of `type T = <text>;`, parsed without error node.

        Parameters
        ----------
        text : str
            The type.

        Returns
        ----------
        TsNode
            The type node.
    """
    return only(f"type T = {text};", "type_alias").fields["type"]


def JT_unions_and_intersections() -> None:
    """
        Unions and intersections, with leading `|` and `&`.

        Returns
        ----------
        None
            Nothing.
    """
    union: TsNode = _type("| A | B & C")
    Assertion.eq((union.kind, union.fields["leading"], [node.kind for node in union.children]), ("union_type", True, ["type_reference", "intersection_type"]),
                 "union of an intersection")
    Assertion.eq(_type("& A & B").fields["leading"], True, "leading &")


def JT_arrays_tuples_and_access() -> None:
    """
        Arrays, tuples with labels, optional and rest elements, and indexed access types.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_type("string[][]").children[0].kind, "array_type", "nested arrays")
    tuple_type: TsNode = _type("[x: number, y?: string, ...rest: boolean[]]")
    Assertion.eq([(node.fields.get("label"), node.fields.get("optional"), node.fields.get("rest")) for node in tuple_type.children],
                 [("x", False, False), ("y", True, False), ("rest", False, True)], "named tuple")
    Assertion.eq([(node.fields.get("optional"), node.fields.get("rest")) for node in _type("[string, number?, ...boolean[]]").children],
                 [(None, None), (True, False), (False, True)], "anonymous tuple")
    Assertion.eq(_type("A['b'][number]").kind, "indexed_access_type", "indexed access")


def JT_functions_and_constructors() -> None:
    """
        Function types, constructor types (`abstract new`) and generic function types; a parenthesised type is not a
        function type.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_type("(a: string, b?: number) => void").kind, "function_type", "function type")
    Assertion.eq(_type("() => void").kind, "function_type", "empty parameters")
    Assertion.eq(_type("<T>(x: T) => T").fields["type_parameters"][0].name, "T", "generic function type")
    Assertion.eq((_type("abstract new () => object").kind, _type("abstract new () => object").fields["abstract"]), ("constructor_type", True), "abstract new")
    Assertion.eq(_type("new (...args: any[]) => X").kind, "constructor_type", "constructor type")
    Assertion.eq(_type("(string | number)[]").children[0].kind, "parenthesized_type", "parenthesised type")
    Assertion.eq(_type("({a}: B) => void").kind, "function_type", "destructured parameter")


def JT_literals_and_members() -> None:
    """
        Type literals with every member kind, and their separators (`;`, `,`, line breaks).

        Returns
        ----------
        None
            Nothing.
    """
    literal: TsNode = _type("{ a: string; readonly b?: number, c(): void\n (x: number): string; new (): T; [k: string]: unknown; get d(): number }")
    Assertion.eq([node.kind for node in literal.children],
                 ["property_signature", "property_signature", "method_signature", "call_signature", "construct_signature", "index_signature", "accessor"],
                 "member kinds")
    Assertion.eq([node.fields["terminator"] for node in literal.children],
                 ["explicit", "comma", "asi_newline", "explicit", "explicit", "explicit", "asi_brace"], "member separators")
    Assertion.eq((literal.children[1].fields["readonly"], literal.children[1].fields["optional"]), (True, True), "readonly and optional")


def JT_mapped_and_conditional() -> None:
    """
        Mapped types (`as`, `+` / `-` modifiers) and conditional types with `infer X extends Y`.

        Returns
        ----------
        None
            Nothing.
    """
    mapped: TsNode = _type("{ -readonly [K in keyof T as `get${K & string}`]+?: T[K] }")
    Assertion.eq((mapped.kind, mapped.fields["name"], mapped.fields["readonly"], mapped.fields["optional"], mapped.fields["as"].kind),
                 ("mapped_type", "K", "-", "+", "template_literal_type"), "mapped type")
    Assertion.eq(_type("{ readonly [K in U]: V }").fields["readonly"], "true", "readonly mapped type")
    conditional: TsNode = _type("T extends [infer S extends string, ...unknown[]] ? S : never")
    Assertion.eq(conditional.kind, "conditional_type", "conditional type")
    infer: TsNode = kinds(analyse("type T<X> = X extends [infer S extends string] ? S : never;"), "infer_type")[0]
    Assertion.eq((infer.fields["name"], infer.fields["constraint"].kind), ("S", "keyword_type"), "infer constraint")
    plain: TsNode = kinds(analyse("type T<X> = X extends (infer U extends string ? 1 : 2) ? U : never;"), "infer_type")[0]
    Assertion.eq(plain.fields["constraint"], None, "the extends of a nested conditional is not a constraint")
    nested: TsNode = _type("A extends B ? C extends D ? 1 : 2 : 3")
    Assertion.eq(nested.fields["true_type"].kind, "conditional_type", "nested conditional")


def JT_operators_queries_and_imports() -> None:
    """
        `keyof`, `readonly`, `unique symbol`, `typeof` queries with type arguments, `import()` types.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([node.fields["operator"] for node in kinds(analyse("type T = keyof readonly string[]; declare const u: unique symbol;"), "type_operator")],
                 ["keyof", "readonly", "unique"], "type operators")
    query: TsNode = _type("typeof a.b<string>")
    Assertion.eq((query.kind, query.fields["name"], len(query.fields["type_arguments"])), ("type_query", "a.b", 1), "typeof query")
    imported: TsNode = _type("import('./m').A.B<T>")
    Assertion.eq((imported.kind, imported.fields["module"], imported.fields["qualifier"]), ("import_type", "./m", "A.B"), "import type")
    Assertion.eq(_type("typeof import('x')").children[0].kind, "import_type", "typeof import")


def JT_literals_keywords_and_templates() -> None:
    """
        Literal types, keyword types, `this` and template literal types.

        Returns
        ----------
        None
            Nothing.
    """
    union: TsNode = _type("'a' | 1 | -1 | true | 10n | `x`")
    Assertion.eq([node.fields.get("value") for node in union.children], ["a", 1, -1, True, 10, "x"], "literal types")
    keywords: TsNode = _type("any | unknown | never | object | string | number | boolean | symbol | bigint | void | undefined | null")
    Assertion.eq([node.fields["keyword"] for node in keywords.children],
                 ["any", "unknown", "never", "object", "string", "number", "boolean", "symbol", "bigint", "void", "undefined", "null"], "keyword types")
    Assertion.eq(_type("string.Foo").kind, "type_reference", "a namespace named like a keyword type")
    template: TsNode = _type("`on${Capitalize<E>}-${number}`")
    Assertion.eq((template.kind, len(template.children), len(template.fields["parts"])), ("template_literal_type", 2, 3), "template literal type")
    method: TsNode = only("class A { m(): this { return this; } }", "method_declaration")
    Assertion.eq((method.fields["return_type"].kind, [node.kind for node in kinds(analyse("class A { m(): this { return this; } }"), "this", "this_type")]),
                 ("this_type", ["this_type", "this"]), "this type and this expression")


def JT_predicates_and_parameters() -> None:
    """
        Type predicates (`x is T`, `asserts x`, `asserts x is T`, `this is T`), type parameters with constraints,
        defaults, `const`, `in` and `out`, and type arguments closing with adjacent `>`.

        Returns
        ----------
        None
            Nothing.
    """
    predicates: list[tuple[bool, str, bool]] = [(node.fields["asserts"], node.fields["parameter"], node.fields["type"] is not None) for node in kinds(analyse(
        "function a(x): x is string {}\nfunction b(x): asserts x {}\nfunction c(x): asserts x is T {}\nclass D { e(): this is D {} }\n"), "type_predicate")]
    Assertion.eq(predicates, [(False, "x", True), (True, "x", False), (True, "x", True), (False, "this", True)], "predicates")
    parameters: list[TsNode] = kinds(analyse("type V<const A extends B = C, in D, out E, in out F> = 1;"), "type_parameter")
    Assertion.eq([(node.name, node.fields["const"], node.fields["in"], node.fields["out"], node.fields["constraint"] is not None,
                   node.fields["default"] is not None) for node in parameters],
                 [("A", True, False, False, True, True), ("D", False, True, False, False, False), ("E", False, False, True, False, False),
                  ("F", False, True, True, False, False)], "type parameters")
    Assertion.eq(len(kinds(analyse("let m: Map<string, Set<Array<number>>>= new Map();"), "type_reference")), 3, "adjacent > then =")
    Assertion.eq(len(_type("Array<<U>(u: U) => U>").fields["type_arguments"]), 1, "<< split before a generic function type")


def JT_name_identifiers() -> None:
    """
        Type parameters, `infer` names, mapped-type keys, namespace names and type references have one `identifier`
        child per name part, at its exact position, besides their string field `name`.

        Returns
        ----------
        None
            Nothing.
    """
    parameter: TsNode = kinds(analyse("type V<const A extends B = C> = 1;"), "type_parameter")[0]
    Assertion.eq([(node.kind, node.name, node.column) for node in parameter.children], [("identifier", "A", 14), ("type_reference", "B", 24),
                                                                                       ("type_reference", "C", 28)], "type parameter")
    infer: TsNode = only("type V<X> = X extends Array<infer U extends string> ? U : never;", "infer_type")
    Assertion.eq([(node.kind, node.name, node.column) for node in infer.children], [("identifier", "U", 35), ("keyword_type", None, 45)], "infer name")
    mapped: TsNode = _type("{ readonly [K in keyof X as `a${K}`]?: X[K] }")
    Assertion.eq((mapped.children[0].kind, mapped.children[0].name, mapped.children[0].column, mapped.fields["name"]), ("identifier", "K", 22, "K"),
                 "mapped key")
    namespace: TsNode = only("namespace A.B.C {}", "namespace_declaration")
    Assertion.eq(([(node.name, node.column) for node in namespace.children if node.kind == "identifier"], namespace.name),
                 ([("A", 11), ("B", 13), ("C", 15)], "A.B.C"), "namespace parts")
    Assertion.eq([node.kind for node in only("declare module 'm' {}", "namespace_declaration").children], ["string", "block"], "string module name")
    qualified: TsNode = _type("A.B<C>")
    Assertion.eq(([(node.kind, node.name, node.column) for node in qualified.children], qualified.name),
                 ([("identifier", "A", 10), ("identifier", "B", 12), ("type_reference", "C", 14)], "A.B"), "qualified type name")
    Assertion.eq([node.name for node in _type("Foo").children], ["Foo"], "simple type name")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.type_syntax: the "Types" row of plan 27 section 5.3.
JTT_TYPESCRIPT_UNITS_Types: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Types.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Types.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Types))
