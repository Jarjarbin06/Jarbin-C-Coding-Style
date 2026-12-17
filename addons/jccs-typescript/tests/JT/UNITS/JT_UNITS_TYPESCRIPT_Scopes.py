from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.constants import BUILTIN_GLOBALS, BUILTIN_OBJECTS, ERROR_CLASSES
from jccs_typescript.globals import is_builtin, is_error_class
from jccs_typescript.nodes import TsNode
from jccs_typescript.scopes import (
    CALL, READ, READ_WRITE, SCOPES_KEY, TYPE_REFERENCE, WRITE, Binding, ScopeModel, is_type_position, is_value_position, scopes,
)
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, corpus, suite_exit_code


def _model(text: str, path: str = "sample.ts") -> tuple[TypeScriptUnit, ScopeModel]:
    """
        A unit and its scope model, asserting that the build went through.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Relative path (its name gives the kind).

        Returns
        ----------
        tuple[TypeScriptUnit, ScopeModel]
            The unit and the model.
    """
    unit: TypeScriptUnit = analyse(text, path)
    model: ScopeModel = scopes(unit)
    Assertion.eq(model.failure, "", f"{text[:40]!r}: no build failure")
    return unit, model


def _binding(model: ScopeModel, name: str, kind: str | None = None) -> Binding:
    """
        The single binding of a name (and kind), asserted.

        Parameters
        ----------
        model : ScopeModel
            The model.
        name : str
            The name.
        kind : str | None
            The binding kind (None: any).

        Returns
        ----------
        Binding
            The binding.
    """
    found: list[Binding] = [binding for binding in model.bindings_named(name) if kind is None or binding.kind == kind]
    Assertion.eq(len(found), 1, f"one binding {name!r} ({kind})")
    return found[0]


def _identifiers(unit: TypeScriptUnit, name: str) -> list[TsNode]:
    """
        Identifier nodes of a name, in source order.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        name : str
            The name.

        Returns
        ----------
        list[TsNode]
            The nodes.
    """
    return [node for node in unit.nodes("identifier") if node.name == name]


def _kinds(binding: Binding) -> list[str]:
    """
        Kinds of the references of a binding, in source order.

        Parameters
        ----------
        binding : Binding
            The binding.

        Returns
        ----------
        list[str]
            The kinds.
    """
    return [reference.kind for reference in binding.references]


def JT_scope_kinds() -> None:
    """
        Every scope kind of plan 27 section 5.6 is created by its construct, nested under its parent; function, namespace
        and catch bodies are not extra block scopes.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("function f() { { let a; } for (let i = 0;;) {} try {} catch (e) {} switch (x) { case 1: } }\n"
                      "class C<T> { static { } m() {} }\ninterface I<U> { p: U }\ntype A<V> = V;\nenum E { X }\nnamespace N { }\n"
                      "type M = { [K in keyof I<1>]: K };\ntype Q<T> = T extends Array<infer R> ? R : never;\n")
    kinds: list[str] = [scope.kind for scope in model.scopes]
    Assertion.eq(kinds[0], "module", "the module scope first")
    for wanted in ("function", "block", "for", "catch", "class", "static_block", "type_parameters", "enum", "namespace"):
        Assertion(wanted in kinds, f"a {wanted} scope")
    function_scope = next(scope for scope in model.scopes if scope.kind == "function" and scope.node.name == "f")
    Assertion.eq([scope.kind for scope in function_scope.children], ["block", "for", "block", "catch", "block"],
                 "body, for head, try block, catch, switch: no extra scope for the function body")
    Assertion(function_scope.parent is model.module and function_scope.is_var_scope, "a function scope is a var scope")


def JT_binding_kinds() -> None:
    """
        Each declaration gives a binding of its kind, in the right scope.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("import d, {a as b, type c} from 'm';\nimport * as ns from 'n';\nimport eq = require('q');\nvar v = 1;\n"
                      "let l = 1;\nconst k = 1;\nusing u = r();\nfunction f<T>(p: T, {q, r: [s]}: any, ...rest: T[]) {}\nclass C {}\n"
                      "interface I {}\ntype A = 1;\nenum E { M }\nnamespace N {}\ntry {} catch (err) {}\nexport {};\n")
    expected: dict[str, str] = {
        "d": "import", "b": "import", "c": "import", "ns": "import", "eq": "import", "v": "var", "l": "let", "k": "const",
        "u": "using", "f": "function", "T": "type_parameter", "p": "parameter", "q": "parameter", "s": "parameter",
        "rest": "parameter", "C": "class", "I": "interface", "A": "type", "E": "enum", "M": "enum_member", "N": "namespace",
        "err": "catch",
    }
    for name, kind in expected.items():
        Assertion.eq(_binding(model, name).kind, kind, f"{name} is a {kind}")
    Assertion(_binding(model, "c").type_only and not _binding(model, "b").type_only, "inline type specifier")
    Assertion(not model.bindings_named("a") and not model.bindings_named("r"), "imported and property names are not local bindings")
    Assertion.eq(_binding(model, "p").scope.kind, "function", "parameters in the function scope")
    Assertion(model.is_module, "a file with imports is a module")


def JT_hoisting() -> None:
    """
        `var` is hoisted to the function scope, a function declaration is visible before it, `let` stays in its block,
        and a reference before a declaration still resolves (the rules compare offsets).

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("function f() {\n  g();\n  if (x) { var v = 1; let w = 2; }\n  return v + w;\n  function g() {}\n}\n")
    Assertion.eq(_binding(model, "v").scope.kind, "function", "var hoisted to the function")
    Assertion.eq(_binding(model, "w").scope.kind, "block", "let in its block")
    Assertion.eq(_kinds(_binding(model, "g")), [CALL], "a call before the declaration resolves")
    Assertion.eq(_kinds(_binding(model, "v")), [READ], "the hoisted var is read")
    Assertion("w" in model.globals(), "w outside its block is a global")
    Assertion(model.binding_of(_identifiers(unit, "g")[0]) is _binding(model, "g"), "binding_of a reference")
    Assertion(model.binding_of(_identifiers(unit, "g")[1]) is _binding(model, "g"), "binding_of a declaration name")


def JT_reference_kinds() -> None:
    """
        References are classified read, write, read_write, call and type: assignments, compound assignments, `++`,
        destructuring assignment targets, `for...in` / `for...of` heads, shorthand properties, calls, `new`, tagged
        templates.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("let a, b, c, d, e, f, g, h, k, m, n, o;\n"
                      "a = 1; b += 1; c++; --d; [e, ...f] = z; ({g, x: h, y: [k = m]} = z); for (n of z) {} for (o in z) {}\n"
                      "let t: T; interface T {} t(); new t(); t`x`; ({t}); (a as any) = 2; a!.p = 3; a[b] = 4;\n")
    Assertion.eq(_kinds(_binding(model, "a")), [WRITE, WRITE, READ, READ], "a: =, (a as any) =, a!.p, a[b]")
    Assertion.eq(_kinds(_binding(model, "b")), [READ_WRITE, READ], "compound assignment, then an index read")
    Assertion.eq(_kinds(_binding(model, "c")), [READ_WRITE], "postfix ++")
    Assertion.eq(_kinds(_binding(model, "d")), [READ_WRITE], "prefix --")
    for name in ("e", "f", "g", "h", "k", "n", "o"):
        Assertion.eq(_kinds(_binding(model, name)), [WRITE], f"{name}: destructuring or loop head target")
    Assertion.eq(_kinds(_binding(model, "m")), [READ], "a default value in a pattern is read")
    Assertion.eq(_kinds(_binding(model, "t", "let")), [CALL, CALL, CALL, READ], "call, new, tagged template, shorthand")
    Assertion.eq(_kinds(_binding(model, "T")), [TYPE_REFERENCE], "type annotation")
    Assertion(model.is_reassigned(_binding(model, "a")) and not model.is_reassigned(_binding(model, "m")), "is_reassigned")


def JT_reassigned_and_unused() -> None:
    """
        `is_reassigned` and `is_unused`, with their exemptions: exported, ambient, signature parameters, parameter
        properties, and top-level declarations of script files.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("let never = 1;\nlet once = 1; once = 2;\nlet only;\nonly = 1;\nexport let shared = 1;\nconst local = 1;\nexport { local };\n"
                      "declare const ambient: number;\nfunction over(a: number): void;\nfunction over(a: any) { return a; }\n"
                      "class P { constructor(private prop: number, unused: number) {} }\ntype Fn = (x: number) => void;\n"
                      "for (const key in o) {}\n")
    Assertion(not model.is_reassigned(_binding(model, "never")), "never written")
    Assertion(model.is_reassigned(_binding(model, "once")), "written")
    Assertion(model.is_unused(_binding(model, "only")), "written only: unused")
    Assertion(not model.is_unused(_binding(model, "shared")) and _binding(model, "shared").exported, "export let")
    Assertion(_binding(model, "local").exported and not model.is_unused(_binding(model, "local")), "export { local }")
    Assertion(_binding(model, "ambient").ambient and not model.is_unused(_binding(model, "ambient")), "declare const")
    over: Binding = _binding(model, "over")
    Assertion.eq(len(over.declarations), 2, "overloads merge into one binding")
    signature, implementation = [binding for binding in model.bindings_named("a")]
    Assertion(signature.signature and not model.is_unused(signature), "overload parameter: never unused")
    Assertion(not implementation.signature and not model.is_unused(implementation), "implementation parameter, read")
    Assertion(_binding(model, "prop").parameter_property and not model.is_unused(_binding(model, "prop")), "parameter property")
    Assertion(model.is_unused(_binding(model, "unused")), "unused constructor parameter")
    Assertion(_binding(model, "x").signature, "function type parameter")
    Assertion(_binding(model, "key").initialized and model.is_unused(_binding(model, "key")), "for...in head: initialised")
    _, script = _model("const top = 1;\nfunction g() { const inner = 1; }\n")
    Assertion(not script.is_module and not script.is_unused(_binding(script, "top")), "script top level: a global")
    Assertion(script.is_unused(_binding(script, "inner")), "a local of a script is checked")


def JT_declaration_merging() -> None:
    """
        Declaration merging inside a file: interface + interface, namespace + function, class + interface, enum +
        enum; `interface Foo` + `const Foo` are two bindings resolved by meaning; namespace bodies share their exports.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("interface Foo { a: number }\ninterface Foo { b: number }\nconst Foo = 1;\nlet v: Foo = Foo;\n"
                         "function f() {}\nnamespace f { export const extra = 1; }\nnamespace f { const z = extra; }\n"
                         "class K {}\ninterface K { m(): void }\nenum E { A }\nenum E { B = 2 }\ntype Foo2 = typeof Foo;\n")
    interface: Binding = _binding(model, "Foo", "interface")
    constant: Binding = _binding(model, "Foo", "const")
    Assertion.eq(len(interface.declarations), 2, "two interfaces merge")
    Assertion.eq(_kinds(interface), [TYPE_REFERENCE], "the type reference resolves to the interface")
    Assertion.eq([(reference.kind, reference.in_type) for reference in constant.references], [(READ, False), (TYPE_REFERENCE, True)],
                 "the value and the typeof query resolve to the const")
    Assertion.eq(len(_binding(model, "f").declarations), 3, "function and namespaces merge")
    Assertion.eq(_kinds(_binding(model, "extra")), [READ], "an export of a namespace is seen by its other body")
    Assertion.eq(len(_binding(model, "K").declarations), 2, "class and interface merge")
    Assertion.eq(len(_binding(model, "E").declarations), 2, "enums merge")
    Assertion(model.scope_of(_identifiers(unit, "extra")[1]).kind == "namespace", "scope_of a reference")


def JT_shadowing() -> None:
    """
        Shadowing edge cases: a parameter named `Array`, `import {Error}`, `declare const window` (ambient: not
        shadowing), a catch parameter, the class name inside its body, `interface Array` (a type does not shadow the
        value), and globals left unbound.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("import { Error } from './errors';\ndeclare const window: any;\ninterface Array<T> { extra: T }\n"
                         "function f(Array: any) { return new Array(1); }\nfunction g() { return Array(2); }\n"
                         "try { } catch (parseInt) { parseInt('1'); }\nclass Self { clone() { return new Self(); } }\n"
                         "throw new Error('x'); window.alert(1); eval('1');\n")
    arrays: list[TsNode] = _identifiers(unit, "Array")
    in_f, in_g = arrays[-2], arrays[-1]
    Assertion(model.is_shadowed("Array", in_f) and not model.is_global(in_f), "a parameter named Array shadows")
    Assertion(not model.is_shadowed("Array", in_g) and model.is_global(in_g), "interface Array does not shadow the value")
    Assertion.eq(model.binding_of(in_f).kind, "parameter", "binding_of the shadowing parameter")
    error: TsNode = _identifiers(unit, "Error")[-1]
    Assertion(model.is_shadowed("Error", error) and model.binding_of(error).kind == "import", "import {Error} shadows")
    window: TsNode = _identifiers(unit, "window")[-1]
    Assertion(not model.is_shadowed("window", window) and model.is_global(window), "declare const window is still the global")
    Assertion(model.binding_of(window) is not None and model.binding_of(window).ambient, "but binding_of finds the ambient declaration")
    parse: TsNode = _identifiers(unit, "parseInt")[-1]
    Assertion(model.is_shadowed("parseInt", parse) and model.binding_of(parse).kind == "catch", "a catch parameter shadows")
    Assertion(not model.is_shadowed("parseInt", window), "only inside the catch")
    self_reference: TsNode = _identifiers(unit, "Self")[-1]
    Assertion.eq(model.binding_of(self_reference).kind, "class", "the class name inside its body is the class")
    Assertion(model.is_global(_identifiers(unit, "eval")[0]) and is_builtin("eval"), "eval is a known global")
    Assertion(not model.is_global(error), "a bound reference is not a global")


def JT_type_and_value_positions() -> None:
    """
        `is_type_position` / `is_value_position` on nodes, and `in_type` on references (type annotations, type
        arguments, `implements`, interfaces, `typeof` queries, assertions).

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("class C extends Base<Arg> implements Iface { }\nconst x: Ann = value as Cast;\n"
                         "f<TypeArg>(arg);\ntype Q = typeof query;\ninterface I { m(p: Param): void }\n")
    type_references: dict[str, TsNode] = {node.fields["name"]: node for node in unit.nodes("type_reference")}
    for name in ("Arg", "Iface", "Ann", "Cast", "TypeArg", "Param"):
        Assertion(is_type_position(type_references[name]) and not is_value_position(type_references[name]), f"{name} in a type position")
        Assertion(not model.is_value_reference(type_references[name]), f"{name}: not a value reference")
    for name in ("Base", "value", "f", "arg"):
        node: TsNode = _identifiers(unit, name)[0]
        Assertion(is_value_position(node) and model.is_value_reference(node), f"{name} in a value position")
    query: TsNode = unit.nodes("type_query")[0]
    Assertion(is_type_position(query) and model.reference_of(query).in_type, "typeof query: a type position")
    Assertion.eq(model.reference_of(query).name, "query", "the queried value is referenced")


def JT_this_arguments_new_target() -> None:
    """
        `uses_this`, `uses_arguments` and `uses_new_target`: arrows see the enclosing function, nested non-arrow
        functions and class members do not count, `this` types and `this` parameters are not uses, a parameter named
        `arguments` is not the object.

        Returns
        ----------
        None
            Nothing.
    """
    unit, _ = _model("function outer(this: Window) {\n  const arrow = () => this.x + arguments.length;\n"
                     "  function inner() { return new.target; }\n  class K { m() { return this; } }\n}\n"
                     "function plain(): this is any { return 1; }\nfunction shadow(arguments: any[]) { return arguments; }\n"
                     "const o = { m() { return () => this; } };\nclass S { static s = this.name; static { this.t = 1; } }\n")
    model: ScopeModel = scopes(unit)
    functions: dict[str, TsNode] = {node.name: node for node in unit.nodes("function_declaration")}
    arrow: TsNode = unit.nodes("arrow_function")[0]
    Assertion(model.uses_this(functions["outer"]) and model.uses_arguments(functions["outer"]), "outer: through its arrow")
    Assertion(not model.uses_new_target(functions["outer"]) and model.uses_new_target(functions["inner"]), "new.target of inner")
    Assertion(model.uses_this(arrow) and model.uses_arguments(arrow), "the arrow itself")
    Assertion(not model.uses_this(functions["inner"]), "inner: no this")
    Assertion(not model.uses_this(functions["plain"]), "a this type is not a use")
    Assertion(not model.uses_arguments(functions["shadow"]), "a parameter named arguments is not the object")
    method: TsNode = next(node for node in unit.nodes("property_assignment") if node.name == "m")
    Assertion(model.uses_this(method), "an object method through its arrow")
    class_s: TsNode = next(node for node in unit.nodes("class_declaration") if node.name == "S")
    Assertion(model.uses_this(class_s) and model.uses_this(unit.nodes("static_block")[0]), "initializers and static blocks own this")
    Assertion.eq(len(model.this_uses(functions["outer"])), 1, "this_uses lists the nodes")


def JT_type_parameter_scopes() -> None:
    """
        Type parameters of functions, classes, interfaces and aliases, `infer` names (visible in the true branch
        only) and mapped-type keys.

        Returns
        ----------
        None
            Nothing.
    """
    _, model = _model("type U<T> = T extends Promise<infer R> ? R : R;\ntype M<O> = { [K in keyof O as `x${K & string}`]: O[K] };\n"
                      "function id<V>(v: V): V { return v; }\nclass Box<W> { value!: W }\ninterface Pair<P> { first: P }\n")
    Assertion.eq(len(_binding(model, "R").references), 1, "infer R: seen by the true branch")
    Assertion("R" in model.globals(), "the false branch does not see infer names")
    Assertion.eq(len(_binding(model, "K").references), 2, "mapped key used in `as` and the value type")
    for name, count in (("T", 1), ("O", 2), ("V", 2), ("W", 1), ("P", 1)):
        Assertion.eq(len(_binding(model, name).references), count, f"{name} references")



def JT_body_types_shadow_type_parameters() -> None:
    """
        Type parameters of a function live in their own scope around the function scope: a type declared in the body
        shadows them for references in the body, while the parameter and return types see the type parameters and the
        parameters (`typeof`), never the body types; a function without type parameters gets no extra scope.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("function f<T>(x: T): T {\n  type T = number;\n  let y: T = 1;\n  return x;\n}\n"
                         "const g = <U,>(u: U): U => { interface U { a: 1 } const v: U = {a: 1}; return u; };\n"
                         "function h(a: number): void {}\nfunction k<K>(a: K, b: typeof a): void { interface K {} }\n")
    parameter: Binding = _binding(model, "T", "type_parameter")
    alias: Binding = _binding(model, "T", "type")
    Assertion.eq(alias.scope.kind, "function", "the alias is declared in the function scope")
    Assertion.eq((parameter.scope.kind, parameter.scope.parent.kind), ("type_parameters", "module"), "type parameter scope around the function")
    Assertion.eq(alias.scope.parent, parameter.scope, "the function scope is inside the type parameter scope")
    references: list[TsNode] = [node for node in unit.tree.walk() if node.kind == "type_reference" and node.fields.get("name") == "T"]
    Assertion.eq([model.binding_of(node) for node in references], [parameter, parameter, alias], "x: T and the return type see the parameter, y: T the alias")
    Assertion.eq((len(_binding(model, "U", "type_parameter").references), len(_binding(model, "U", "interface").references)), (2, 1),
                 "arrow function: the body interface shadows U")
    function: TsNode = next(node for node in unit.tree.walk() if node.kind == "function_declaration")
    Assertion.eq(model.scope_of(function).kind, "function", "the function node still owns its function scope")
    plain: TsNode = [node for node in unit.tree.walk() if node.kind == "function_declaration"][1]
    Assertion.eq(model.scope_of(plain).parent.kind, "module", "no type parameter scope without type parameters")
    Assertion.eq(len(_binding(model, "K", "type_parameter").references), 1, "a: K sees the type parameter, not the body interface")
    parameter_a: Binding = next(binding for binding in model.bindings_named("a") if binding.node.line == 8)
    Assertion.eq([(reference.node.line, reference.kind) for reference in parameter_a.references], [(8, TYPE_REFERENCE)],
                 "typeof a in the signature sees the parameter")

def JT_jsx_references() -> None:
    """
        JSX tag names: components are read, intrinsic tags are not references, `this.x` tags use `this`.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("import { Button } from './b';\nimport * as UI from './ui';\nconst view = (x: number) => <div><Button a={x} /><UI.Card />"
                         "<svg:rect /></div>;\nclass V { render() { return <this.Item />; } }\n", "view.tsx")
    Assertion.eq(_kinds(_binding(model, "Button")), [READ], "a component is read")
    Assertion.eq(_kinds(_binding(model, "UI")), [READ], "the head of a member tag is read")
    Assertion.eq(_kinds(_binding(model, "x")), [READ], "an attribute expression is read")
    Assertion("div" not in model.globals() and "svg" not in model.globals(), "intrinsic and namespaced tags are not references")
    Assertion(model.uses_this(unit.nodes("method_declaration")[0]), "<this.Item /> uses this")


def JT_name_nodes() -> None:
    """
        Bindings of type parameters, `infer` names, mapped keys and namespaces are named by their `identifier`
        child (`binding_of` also finds them from the declaration); the identifier children of type references and
        JSX tags are not references of their own; computed destructuring keys are read; `export {a as b}` exports
        `a`; a `this` parameter and a `this` type are not uses of `this`.

        Returns
        ----------
        None
            Nothing.
    """
    unit, model = _model("type U<T> = T extends Array<infer R> ? R : never;\ntype M = { [K in 'a']: K };\nnamespace N.Inner { }\n"
                         "const key = 'k', o = {};\nconst { [key]: renamed } = o;\nconst a = 1;\nexport { a as b };\n"
                         "class C { m(this: C): this { return this; } }\n")
    for name, kind in (("T", "type_parameter"), ("R", "infer_type"), ("K", "mapped_type"), ("N", "namespace_declaration")):
        binding: Binding = _binding(model, name)
        Assertion.eq((binding.node.kind, binding.node.name, binding.declaration.kind), ("identifier", name, kind), f"{name}: named by its identifier")
        Assertion(model.binding_of(binding.declaration) is binding, f"{name}: binding_of the declaration")
    references: list[TsNode] = [reference.node for reference in model.all_references if reference.node.kind == "identifier" and reference.node.parent is not None
                                and reference.node.parent.kind == "type_reference"]
    Assertion.eq(references, [], "type reference parts are not references")
    Assertion.eq((_kinds(_binding(model, "T")), _kinds(_binding(model, "R"))), ([TYPE_REFERENCE], [TYPE_REFERENCE]), "type references through the type_reference")
    Assertion.eq(_kinds(_binding(model, "key")), [READ], "a computed destructuring key is read")
    Assertion(_binding(model, "a").exported and not model.bindings_named("b"), "export {a as b} exports a")
    Assertion.eq(len(model.this_uses(unit.nodes("method_declaration")[0])), 1, "only the this expression is a use of this")
    jsx_unit, jsx_model = _model("import { Button } from './b';\nconst v = <Button>text</Button>;\n", "view.tsx")
    Assertion.eq(_kinds(_binding(jsx_model, "Button")), [READ], "one reference for the element, none for its tag identifiers")
    Assertion.eq([jsx_model.reference_of(node) for node in _identifiers(jsx_unit, "Button")[1:]], [None, None], "tag identifiers")


def JT_globals_tables() -> None:
    """
        The built-in tables of `constants.py` and the tests of `globals.py`: error classes, built-in objects, known
        globals.

        Returns
        ----------
        None
            Nothing.
    """
    for name in ("Error", "TypeError", "RangeError", "AggregateError", "DOMException"):
        Assertion(is_error_class(name) and name in ERROR_CLASSES, f"{name} is an error class")
    Assertion(not is_error_class("Promise"), "Promise is not an error class")
    for name in ("Array", "Object", "Function", "String", "Number", "Boolean", "Promise", "Symbol", "globalThis", "parseInt",
                 "parseFloat", "eval", "window", "document", "self", "navigator", "console"):
        Assertion(name in BUILTIN_GLOBALS, f"{name} is a known global")
    for name in ("Array", "Object", "Function", "String", "Date", "RegExp", "Element", "Math", "JSON"):
        Assertion(name in BUILTIN_OBJECTS, f"{name} is a built-in object")
    Assertion("console" not in BUILTIN_OBJECTS and not is_builtin("myGlobal"), "only built-ins")


def JT_memo_shared() -> None:
    """
        The model is built once per unit and kept in its memo under SCOPES_KEY.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("let a = 1;\n")
    model: ScopeModel = scopes(unit)
    Assertion(scopes(unit) is model and unit.memo[SCOPES_KEY] is model, "one model per unit")


def JT_hostile_inputs() -> None:
    """
        Models never raise and never fail on error nodes, unbalanced code, deep nesting, empty files and the valid
        corpus.

        Returns
        ----------
        None
            Nothing.
    """
    texts: list[str] = [
        "", "}", "let = ;", "function (", "class { m( }", "const {a, [b]: = x;", "for (let in of) {", "x = = = 1;",
        "@@@ class", "import { from", "export { as } from;", "enum { }", "namespace .a {", "type = <>;", "a ? b :",
        "let x = " + "(" * 3000 + "1" + ")" * 3000 + ";", "[" * 2000, "({" * 1500, "f(" * 2000,
        "catch (e) {}", "try { } catch ({a: [b = c]}) { }", "label: break label; continue;",
    ]
    for text in texts:
        unit: TypeScriptUnit = analyse(text)
        model: ScopeModel = scopes(unit)
        Assertion.eq(model.failure, "", f"{text[:30]!r}: no failure")
        for binding in model.bindings:
            model.is_unused(binding)
            model.is_reassigned(binding)
        for node in unit.nodes()[:500]:
            model.scope_of(node)
            is_type_position(node)
    deep: TypeScriptUnit = analyse("function f() {" + "if (a) {" * 45 + "let q = 1; q++;" + "}" * 45 + "}")
    deep_model: ScopeModel = scopes(deep)
    Assertion(not deep.errors and deep_model.failure == "", "deep valid nesting: no error, no failure")
    Assertion.eq(_kinds(_binding(deep_model, "q")), [READ_WRITE], "deep valid nesting: resolved")
    for name, content in corpus().items():
        unit = analyse(content, name)
        model = scopes(unit)
        Assertion.eq(model.failure, "", f"{name}: no failure")
        Assertion(model.bindings, f"{name}: bindings found")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.scopes and jccs_typescript.globals (plan 27, section 5.6): scope kinds, binding kinds,
# hoisting, reference kinds, merging, shadowing, type and value positions, this/arguments/new.target, robustness.
JTT_TYPESCRIPT_UNITS_Scopes: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Scopes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Scopes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Scopes))
