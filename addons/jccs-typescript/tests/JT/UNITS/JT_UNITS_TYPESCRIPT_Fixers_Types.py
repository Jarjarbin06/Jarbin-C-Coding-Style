from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_typescript.fixers.type_fixes import FIXERS
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import analyse, assert_fixed, preset_codes, source, suite_exit_code


# The verifier the safe fixer must satisfy.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()


def _fix(kind: str, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, path: str = "sample.ts") -> str:
    """
        Text after the edits one fixer proposes for a diagnostic at a position.

        Parameters
        ----------
        kind : str
            Kind of the fixer.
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
            The fixed text (unchanged when the fixer proposes nothing).
    """
    fixer: Any = next(item for item in FIXERS if item.kind == kind)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters or {})))
    edits: tuple[Edit, ...] = fixer.propose(context)
    for edit in sorted(edits, key=lambda item: (item.start, item.end), reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def JT_fixers_declared() -> None:
    """
        The fixers of this family exist for `typescript` only; `as_assertion` declares the normalised-tree proof.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["as_assertion", "array_type", "primitive_types", "type_to_interface", "remove_annotation", "double_assertion",
                                                    "optional_undefined", "callback_types", "add_annotation", "inline_type_parameter", "inline_nullable", "function_type",
                                                    "merge_overloads"], "kinds")
    Assertion(all(fixer.languages == ("typescript",) and fixer.description for fixer in FIXERS), "languages and descriptions")
    Assertion.eq(proof_of(FIXERS[0]), "tree", "as_assertion proof")


def JT_as_assertion() -> None:
    """
        typescript:as_assertion: `<T>x` becomes `x as T`, in parentheses where the place needs them; each result is
        accepted by the tree proof and has no angle assertion left (idempotent).

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str], ...] = (
        ("const a = <Foo>x;\n", 1, 11, "const a = x as Foo;\n"),
        ("const y = 2 * <number>w;\n", 1, 15, "const y = 2 * (w as number);\n"),
        ("f(<T>a, b);\n", 1, 3, "f(a as T, b);\n"),
        ("const x = (<Foo>z).length;\n", 1, 12, "const x = (z as Foo).length;\n"),
        ("const c = <const>['a'];\n", 1, 11, "const c = ['a'] as const;\n"),
        ("async function g() {\n  return await <Promise<T>>p;\n}\n", 2, 16, "async function g() {\n  return await (p as Promise<T>);\n}\n"),
        ("const u = <A | B>v.w;\n", 1, 11, "const u = v.w as A | B;\n"),
        ("const n = !<boolean>m;\n", 1, 12, "const n = !(m as boolean);\n"),
    )
    for before, line, column, expected in cases:
        after: str = _fix("as_assertion", before, line, column)
        Assertion.eq(after, expected, before)
        Assertion.eq(VERIFIER.prove(analyse(before), analyse(after), "tree"), None, f"{before!r}: tree proof")
        Assertion.eq(_fix("as_assertion", after, line, column), after, f"{before!r}: idempotent")
    Assertion.eq(_fix("as_assertion", "const a = <Foo>x;\n", 1, 1), "const a = <Foo>x;\n", "no assertion at the position")


def JT_array_type() -> None:
    """
        typescript:array_type: both directions, readonly forms, parentheses added and removed; a form the check
        accepts is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, str], ...] = (
        ("let a: Array<string>;\n", "let a: string[];\n"),
        ("let a: ReadonlyArray<ns.T>;\n", "let a: readonly ns.T[];\n"),
        ("let a: (string | number)[];\n", "let a: Array<string | number>;\n"),
        ("let a: readonly {n: number}[];\n", "let a: ReadonlyArray<{n: number}>;\n"),
        ("let a: Array<string[]>;\n", "let a: string[][];\n"),
    )
    for before, expected in cases:
        Assertion.eq(_fix("array_type", before, 1, 8), expected, before)
    Assertion.eq(_fix("array_type", "let a: Array<A | B>;\n", 1, 8, {"simple": "brackets", "complex": "brackets"}), "let a: (A | B)[];\n", "complex to brackets")
    Assertion.eq(_fix("array_type", "let a: string[];\n", 1, 8), "let a: string[];\n", "accepted form")


def JT_primitive_types() -> None:
    """
        typescript:primitive_types: the wrapper name becomes the primitive; `Object` becomes `object` only with
        `object_type = object` (TSCORE-D1, plan 28 T-79).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("primitive_types", "let a: String;\n", 1, 8), "let a: string;\n", "String")
    Assertion.eq(_fix("primitive_types", "let a: Symbol;\n", 1, 8), "let a: symbol;\n", "Symbol")
    Assertion.eq(_fix("primitive_types", "let a: Object;\n", 1, 8), "let a: Object;\n", "Object left alone")
    Assertion.eq(_fix("primitive_types", "let a: Object;\n", 1, 8, {"object_type": "none"}), "let a: Object;\n", "Object left alone with none")
    once: str = _fix("primitive_types", "let a: Object;\n", 1, 8, {"object_type": "object"})
    Assertion.eq(once, "let a: object;\n", "Object with object_type = object")
    Assertion.eq(_fix("primitive_types", once, 1, 8, {"object_type": "object"}), once, "idempotent")
    assert_fixed("export let target: Object = {};\n", "export let target: object = {};\n", "TSCORE-D1", "core")


def JT_type_to_interface() -> None:
    """
        typescript:type_to_interface: keyword, `=` and the final `;` of the alias; type parameters and `export` kept.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("type_to_interface", "type User = {\n  name: string;\n};\n", 1, 1), "interface User {\n  name: string;\n}\n", "alias")
    Assertion.eq(_fix("type_to_interface", "export type Box<T> = {value: T}\n", 1, 8), "export interface Box<T> {value: T}\n", "generic, no semicolon")
    Assertion.eq(_fix("type_to_interface", "type Id = string;\n", 1, 1), "type Id = string;\n", "not an object type")


def JT_remove_annotation() -> None:
    """
        typescript:remove_annotation: an inferred annotation is removed (variables and parameters); type arguments of an
        annotation move to a `new` expression that has none.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("remove_annotation", "const a: string = 'x';\n", 1, 10), "const a = 'x';\n", "variable")
    Assertion.eq(_fix("remove_annotation", "function f(n: number = 1) {}\n", 1, 15), "function f(n = 1) {}\n", "parameter")
    Assertion.eq(_fix("remove_annotation", "const s: Set<string> = new Set<string>();\n", 1, 10), "const s = new Set<string>();\n", "repeated")
    Assertion.eq(_fix("remove_annotation", "const m: Map<K, V> = new Map();\n", 1, 10), "const m = new Map<K, V>();\n", "moved")
    Assertion.eq(_fix("remove_annotation", "let x: string;\n", 1, 1), "let x: string;\n", "nothing at the position")


def JT_double_assertion() -> None:
    """
        typescript:double_assertion: the intermediate `any` becomes `unknown`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("double_assertion", "const s = m as any as S;\n", 1, 16), "const s = m as unknown as S;\n", "as form")
    Assertion.eq(_fix("double_assertion", "const s = m as unknown as S;\n", 1, 16), "const s = m as unknown as S;\n", "idempotent")


# ---------------------------------------------------------------------------
# Plan 28, milestone M4 (T-53, T-58, T-61, T-63, T-83)
# ---------------------------------------------------------------------------

def JT_inferrable_fields() -> None:
    """
        TSGOOGLE-T1 reports an inferrable class field annotation, and typescript:remove_annotation removes it (T-83);
        `declare`, `abstract`, optional and definite fields are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "class Counter {\n  count: number = 5;\n  static label: string = 'x';\n}\nconsole.log(new Counter());\n"
    once: str = _fix("remove_annotation", before, 2, 10)
    Assertion.eq(once, "class Counter {\n  count = 5;\n  static label: string = 'x';\n}\nconsole.log(new Counter());\n", "field")
    Assertion.eq(_fix("remove_annotation", once, 2, 10), once, "idempotent")
    Assertion.eq(preset_codes(before).get("TSGOOGLE-T1", 0), 2, "reported")
    kept: str = "abstract class A {\n  declare a: number;\n  abstract b: number;\n  c?: number;\n  d!: number;\n}\nconsole.log(A);\n"
    Assertion.eq(preset_codes(kept).get("TSGOOGLE-T1", 0), 0, "declare, abstract, optional, definite")


def JT_optional_undefined() -> None:
    """
        typescript:optional_undefined (TSGOOGLE-C15, T-53) appends `|undefined`, in parentheses after a function type;
        a union holding `undefined` is left alone; idempotent; no new finding of the Google set.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/** A client. */\nexport class Client {\n  constructor(private readonly timeout?: number) {}\n}\n"
    once: str = _fix("optional_undefined", before, 3, 32)
    Assertion.eq(once.splitlines()[2], "  constructor(private readonly timeout?: number|undefined) {}", "union")
    Assertion.eq(_fix("optional_undefined", once, 3, 32), once, "idempotent")
    function_type: str = "export class C {\n  constructor(private readonly cb?: () => void) {}\n}\n"
    Assertion.eq(_fix("optional_undefined", function_type, 2, 32).splitlines()[1], "  constructor(private readonly cb?: (() => void)|undefined) {}", "parentheses")
    spaced: str = "export class C {\n  constructor(private readonly v?: string | number) {}\n}\n"
    Assertion.eq(_fix("optional_undefined", spaced, 2, 32).splitlines()[1], "  constructor(private readonly v?: string | number | undefined) {}", "spacing kept")
    assert_fixed(before, once, "TSGOOGLE-C15")


def JT_callback_types() -> None:
    """
        typescript:callback_types (TSCORE-D4, T-61) writes `void` for the `any` return type of a callback type only; a
        return type that is not a callback is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "function fn(x: () => any): void {\n    x();\n}\nfn(() => 1);\n"
    once: str = _fix("callback_types", before, 1, 22)
    Assertion.eq(once, "function fn(x: () => void): void {\n    x();\n}\nfn(() => 1);\n", "callback")
    Assertion.eq(_fix("callback_types", once, 1, 22), once, "idempotent")
    kept: str = "declare function factory(): () => any;\n"
    Assertion.eq(_fix("callback_types", kept, 1, 35), kept, "not a callback")
    assert_fixed(before, once, "TSCORE-D4", "core")


def JT_add_annotation() -> None:
    """
        typescript:add_annotation (TSGOOGLE-T5, T-58) writes the return type of an exported function that returns
        literals of one type (`Promise<...>` when async, parentheses around a bare arrow parameter); refused: values of
        several types or not literals, a body that may end without `return`, generators.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/** Gives a name. */\nexport function name() {\n  return 'x';\n}\n"
    once: str = _fix("add_annotation", before, 2, 8)
    Assertion.eq(once.splitlines()[1], "export function name(): string {", "declaration")
    Assertion.eq(_fix("add_annotation", once, 2, 8), once, "idempotent")
    assert_fixed(before, once, "TSGOOGLE-T5")
    Assertion.eq(_fix("add_annotation", "export const tag = async (value: number) => 'v';\n", 1, 14), "export const tag = async (value: number): Promise<string> => 'v';\n",
                 "async arrow")
    Assertion.eq(_fix("add_annotation", "export const one = x => 1;\n", 1, 14), "export const one = (x): number => 1;\n", "bare parameter")
    for refused, column in (("export function f(a: boolean) {\n  if (a) {\n    return 1;\n  }\n  return 'x';\n}\n", 8),
                            ("export function f(a: boolean) {\n  if (a) {\n    return 1;\n  }\n}\n", 8),
                            ("export function f(a: number) {\n  return a;\n}\n", 8),
                            ("export function* f() {\n  return 1;\n}\n", 8)):
        Assertion.eq(_fix("add_annotation", refused, 1, column), refused, f"refused: {refused.splitlines()[0]}")


def JT_inline_type_parameter() -> None:
    """
        typescript:inline_type_parameter (TSCORE-D2, T-63) removes an unused type parameter and the type argument at its
        position in the file; refused: exported declarations, merged declarations, and a name used as a value.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "declare function make<T>(): void;\nmake<number>();\n\nfunction pair<A, B>(a: A): A {\n    return a;\n}\npair<number, string>(1);\n"
    once: str = _fix("inline_type_parameter", before, 1, 23)
    Assertion.eq(once.splitlines()[:2], ["declare function make(): void;", "make();"], "only parameter")
    twice: str = _fix("inline_type_parameter", once, 4, 18)
    Assertion.eq(twice.splitlines()[3:], ["function pair<A>(a: A): A {", "    return a;", "}", "pair<number>(1);"], "last parameter")
    Assertion.eq(_fix("inline_type_parameter", twice, 4, 18), twice, "idempotent")
    assert_fixed(before, once, "TSCORE-D2", "core")
    boxed: str = "interface Box<T> {\n    size: number;\n}\nlet box: Box<string> | undefined;\nconsole.log(box);\nexport {};\n"
    Assertion.eq(_fix("inline_type_parameter", boxed, 1, 15).splitlines()[0::3], ["interface Box {", "let box: Box | undefined;"], "type references")
    for refused, line, column in (("export interface Named<T> {\n    name: string;\n}\n", 1, 24),
                                  ("interface R<T> {}\ninterface R<T> {\n    a: number;\n}\nexport {};\n", 1, 13),
                                  ("function g<T>(): void {}\nconst h = g;\nh();\nexport {};\n", 1, 12)):
        Assertion.eq(_fix("inline_type_parameter", refused, line, column), refused, f"refused: {refused.splitlines()[0]}")


# ---------------------------------------------------------------------------
# Plan 28, milestone M6
# ---------------------------------------------------------------------------

def JT_add_annotation_new() -> None:
    """
        typescript:add_annotation on TSGOOGLE-T4 (plan 28, T-59): an exported variable initialised with `new C()` of a
        class of the file without type parameters gets `: C`; refused for a generic or imported class, type
        arguments on the `new`, a destructuring declarator and a class property; idempotent, and the `google` preset
        loses the review item and gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "/** Registry. */\nexport class Registry {\n  /** Items. */\n  items: string[] = [];\n}\n\n/** The registry. */\n"
    before: str = head + "export const registry = new Registry();\n"
    after: str = _fix("add_annotation", before, 8, 14)
    Assertion.eq(after, head + "export const registry: Registry = new Registry();\n", "annotated")
    Assertion.eq(_fix("add_annotation", after, 8, 14), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-T4")
    for refused, line, column in (("class Box<T> {}\nexport const box = new Box<string>();\n", 2, 14),
                                  ("class Box<T> {}\nexport const box = new Box();\n", 2, 14),
                                  ("import {Store} from './store';\nexport const store = new Store();\n", 2, 14),
                                  ("export const map = new Map();\n", 1, 14),
                                  ("class P {}\nexport const {a} = new P();\n", 2, 14),
                                  ("export class S {\n  items = new Items();\n}\nclass Items {}\n", 2, 3)):
        Assertion.eq(_fix("add_annotation", refused, line, column), refused, f"refused: {refused.splitlines()[-1]}")


def JT_inline_nullable() -> None:
    """
        typescript:inline_nullable (TSGOOGLE-T6, plan 28 T-60): the keyword leaves the alias and is added at every use,
        parenthesised in an array type, not added where a union holds it or where `?` already holds `undefined`; the
        proof keeps every reference bound. Refused: an exported alias, a use in `extends`, a recursive alias, an alias
        left empty and a member of an inner union; idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("type Coffee = string | undefined;\n\nfunction order(a?: Coffee, b: Coffee | undefined = undefined): Coffee {\n  return a ?? b;\n}\n"
                   "let list: Coffee[] = [];\nlist = [order()];\n")
    after: str = _fix("inline_nullable", before, 1, 24)
    Assertion.eq(after, ("type Coffee = string;\n\nfunction order(a?: Coffee, b: Coffee | undefined = undefined): Coffee | undefined {\n  return a ?? b;\n}\n"
                         "let list: (Coffee | undefined)[] = [];\nlist = [order()];\n"), "moved")
    Assertion.eq(_fix("inline_nullable", after, 1, 24), after, "idempotent")
    nulls: str = "type Name = (null) | string;\nlet n: Name;\nlet m: Name | null;\nconsole.log(n, m);\n"
    Assertion.eq(_fix("inline_nullable", nulls, 1, 14), "type Name = string;\nlet n: Name | null;\nlet m: Name | null;\nconsole.log(n, m);\n", "parenthesised member")
    optional: str = "type Id = number | null;\ninterface User {\n  id?: Id;\n}\n"
    fixed: str = _fix("inline_nullable", optional, 1, 20)
    Assertion.eq(fixed, "type Id = number;\ninterface User {\n  id?: Id | null;\n}\n", "null on an optional property")
    assert_fixed(optional, fixed, "TSGOOGLE-T6")
    for refused, line, column in (("export type A = string | null;\nlet a: A;\n", 1, 26),
                                  ("type A = string | null;\ninterface B extends A {}\n", 1, 19),
                                  ("type T = string | T[] | null;\n", 1, 25),
                                  ("type U = null;\nlet u: U;\n", 1, 10),
                                  ("type V = string | (number | null);\nlet v: V;\n", 1, 29)):
        Assertion.eq(_fix("inline_nullable", refused, line, column), refused, f"refused: {refused.splitlines()[0]}")


def JT_callback_optional() -> None:
    """
        typescript:callback_types on TSCORE-D5 (plan 28, T-62): the `?` of an optional callback parameter is removed;
        refused after another optional parameter, for a function type that is no callback and a rest parameter;
        idempotent, and the `core` preset loses the review item and gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "interface Fetcher {\n  getObject(done: (data: unknown, elapsedTime?: number) => void): void;\n}\n"
    after: str = _fix("callback_types", before, 2, 35)
    Assertion.eq(after, before.replace("elapsedTime?:", "elapsedTime:"), "required")
    Assertion.eq(_fix("callback_types", after, 2, 35), after, "idempotent")
    assert_fixed(before, after, "TSCORE-D5", "core")
    two: str = "declare function on(done: (a?: string, b?: number) => void): void;\n"
    Assertion.eq(_fix("callback_types", two, 1, 40), two, "refused after an optional parameter")
    Assertion.eq(_fix("callback_types", two, 1, 28), two.replace("a?:", "a:"), "first parameter")
    alias: str = "type Handler = (a?: string) => void;\n"
    Assertion.eq(_fix("callback_types", alias, 1, 17), alias, "refused: not a callback")


def JT_inline_type_parameter_once() -> None:
    """
        typescript:inline_type_parameter on TSCORE-H1 (plan 28, T-64): the single use becomes the constraint
        (parenthesised in an array type, `unknown` without one), the parameter and the type arguments of the calls are
        removed; refused for a use in the return type, an exported function and a function used as a value;
        idempotent, and the `core` preset gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "function greet<Str extends string | number>(s: Str[]): void {\n  console.log(s);\n}\n\ngreet<string>(['a']);\n"
    after: str = _fix("inline_type_parameter", before, 1, 16)
    Assertion.eq(after, "function greet(s: (string | number)[]): void {\n  console.log(s);\n}\n\ngreet(['a']);\n", "inlined")
    Assertion.eq(_fix("inline_type_parameter", after, 1, 16), after, "idempotent")
    assert_fixed(before, after, "TSCORE-H1", "core")
    bare: str = "function show<T>(value: T): void {\n  console.log(value);\n}\nshow(1);\n"
    Assertion.eq(_fix("inline_type_parameter", bare, 1, 15), "function show(value: unknown): void {\n  console.log(value);\n}\nshow(1);\n", "unknown")
    for refused, line, column in (("function make<T>(): T {\n  return null as T;\n}\nmake();\n", 1, 15),
                                  ("export function show<T>(value: T): void {\n  console.log(value);\n}\n", 1, 22),
                                  ("function show<T>(value: T): void {\n  console.log(value);\n}\nconst f = show;\nf(1);\n", 1, 15)):
        Assertion.eq(_fix("inline_type_parameter", refused, line, column), refused, f"refused: {refused.splitlines()[0]}")


def JT_function_type() -> None:
    """
        typescript:function_type (TSCORE-H5, plan 28 T-66): `Function` becomes `(...args: unknown[]) => unknown`,
        parenthesised in a union and an array type; refused in an `implements` clause; idempotent, and the `core`
        preset loses the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "function run(f: Function): void {\n  f(1, 2, 3);\n}\nrun(() => 1);\n"
    after: str = _fix("function_type", before, 1, 17)
    Assertion.eq(after, before.replace("f: Function", "f: (...args: unknown[]) => unknown"), "replaced")
    Assertion.eq(_fix("function_type", after, 1, 17), after, "idempotent")
    assert_fixed(before, after, "TSCORE-H5", "core")
    Assertion.eq(_fix("function_type", "let g: Function | null;\n", 1, 8), "let g: ((...args: unknown[]) => unknown) | null;\n", "union")
    Assertion.eq(_fix("function_type", "let h: Function[];\n", 1, 8), "let h: ((...args: unknown[]) => unknown)[];\n", "array")
    heritage: str = "class C implements Function {}\n"
    Assertion.eq(_fix("function_type", heritage, 1, 20), heritage, "refused: implements")


def JT_merge_overloads() -> None:
    """
        typescript:merge_overloads (TSCORE-D8, D6, D9, D7; plan 28 T-65): trailing parameters become optional in the
        longest overload, the longest callback is kept, two overloads become one with a union, the general overload
        moves last; refused for an implementation, a JSDoc per overload, another return type and a diagnostic that is
        not at the longest overload; each result is idempotent and the `core` preset gains no finding.

        Returns
        ----------
        None
            Nothing.
    """
    trailing: str = "interface Example {\n  diff(one: string): number;\n  diff(one: string, two: string): number;\n  diff(one: string, two: string, three: boolean): number;\n}\n"
    merged: str = _fix("merge_overloads", trailing, 4, 3, {"check": "trailing_parameters"})
    Assertion.eq(merged, "interface Example {\n  diff(one: string, two?: string, three?: boolean): number;\n}\n", "trailing")
    Assertion.eq(_fix("merge_overloads", trailing, 3, 3, {"check": "trailing_parameters"}), trailing, "trailing: only at the longest")
    Assertion.eq(_fix("merge_overloads", merged, 2, 3, {"check": "trailing_parameters"}), merged, "trailing: idempotent")
    assert_fixed(trailing, merged, "TSCORE-D8", "core")
    arity: str = ("declare function beforeAll(action: () => void, timeout?: number): void;\n"
                  "declare function beforeAll(action: (done: DoneFn) => void, timeout?: number): void;\n")
    kept: str = _fix("merge_overloads", arity, 2, 1, {"check": "callback_arity"})
    Assertion.eq(kept, arity.splitlines(keepends=True)[1], "arity")
    assert_fixed(arity, kept, "TSCORE-D6", "core")
    union: str = "interface Moment {\n  utcOffset(b: number): Moment;\n  utcOffset(b: string): Moment;\n}\n"
    joined: str = _fix("merge_overloads", union, 3, 3, {"check": "single_position_union"})
    Assertion.eq(joined, "interface Moment {\n  utcOffset(b: number|string): Moment;\n}\n", "union")
    assert_fixed(union, joined, "TSCORE-D9", "core")
    order: str = ("declare function fn(x: unknown): unknown;\ndeclare function fn(x: HTMLElement): number;\n"
                  "declare function fn(x: HTMLDivElement): string;\n")
    moved: str = _fix("merge_overloads", order, 1, 1, {"check": "general_before_specific"})
    Assertion.eq(moved.splitlines(), order.splitlines()[1:] + order.splitlines()[:1], "order")
    Assertion.eq(_fix("merge_overloads", moved, 3, 1, {"check": "general_before_specific"}), moved, "order: idempotent")
    assert_fixed(order, moved, "TSCORE-D7", "core")
    for refused, line, column, check in (
            ("function f(a: string): number;\nfunction f(a: string, b: string): number;\nfunction f(a: string, b?: string): number {\n  return 0;\n}\n", 2, 1,
             "trailing_parameters"),
            ("interface E {\n  /** One. */\n  d(a: string): number;\n  /** Two. */\n  d(a: string, b: string): number;\n}\n", 5, 3, "trailing_parameters"),
            ("interface E {\n  d(a: string): number;\n  d(a: string, b: string): string;\n}\n", 3, 3, "trailing_parameters"),
            ("interface M {\n  u(b: number): M; u(b: string): M;\n}\n", 2, 20, "single_position_union")):
        Assertion.eq(_fix("merge_overloads", refused, line, column, {"check": check}), refused, f"refused: {refused.splitlines()[1]}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.type_fixes: the type fixers of plan 27, section 8.
JTT_TYPESCRIPT_UNITS_Fixers_Types: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Types.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Types.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Types))
