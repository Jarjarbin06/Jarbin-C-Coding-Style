from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.names import FIXERS, PrivateModifier, Rename
from jccs_typescript.fixers.proofs import apply_edits
from jccs_typescript.verifier import TypeScriptVerifier, renamed_comments_problem

from ..helpers import analyse, source, suite_exit_code
from .run_primitive import unit_of


# The verifier of the frontend.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()


class FakeIndex:
    """
        Module index of a project, reduced to what the rename fixers read: the class table (`data["classes"]`,
        `base_chain`) and the public entry points.

        Attributes
        ----------
        data : Mapping[str, Any]
            `classes`: class facts by name.
        entry_points : frozenset[str]
            Paths of the public modules.
    """

    def __init__(self, classes: Mapping[str, tuple[Mapping[str, Any], ...]], entry_points: frozenset[str] = frozenset()) -> None:
        """
            Keep the class table and the entry points.

            Parameters
            ----------
            classes : Mapping[str, tuple[Mapping[str, Any], ...]]
                Class facts by name.
            entry_points : frozenset[str]
                Paths of the public modules.

            Returns
            ----------
            None
                Nothing.
        """
        self.data: Mapping[str, Any] = {"classes": classes}
        self.entry_points: frozenset[str] = entry_points

    def base_chain(self, name: str) -> tuple[Mapping[str, Any], ...]:
        """
            Facts of a class (one level is enough for the tests).

            Parameters
            ----------
            name : str
                The class name.

            Returns
            ----------
            tuple[Mapping[str, Any], ...]
                The facts.
        """
        return tuple(self.data["classes"].get(name, ()))

    def is_entry_point(self, path: str) -> bool:
        """
            Whether a file is a public module.

            Parameters
            ----------
            path : str
                The path.

            Returns
            ----------
            bool
                True for an entry point.
        """
        return path in self.entry_points


def fix(fixer: Any, text: str, line: int, column: int, rename: str = "", index: Any = None) -> str:
    """
        Text after the edits a fixer proposes for a diagnostic at a position, with the `rename` data of the naming
        check and an optional project index (unchanged when it proposes none).

        Parameters
        ----------
        fixer : Any
            The fixer.
        text : str
            The content.
        line : int
            1-based line.
        column : int
            1-based column.
        rename : str
            The `rename` data of the diagnostic.
        index : Any
            The module index of the project view (None: no project).

        Returns
        ----------
        str
            The fixed text.
    """
    project: Any = SimpleNamespace(available=index is not None, index=lambda language: index)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({"rename": rename}))
    context: Any = SimpleNamespace(source=source(text), unit=None, parameters=MappingProxyType({}), eol="\n", diagnostic=diagnostic, project=project)
    return apply_edits(text, fixer.propose(context))


def assert_renamed(text: str, line: int, column: int, rename: str, expected: str, label: str, fixer: Any = None, index: Any = None) -> None:
    """
        Assert a fix gives the expected text, that a second pass at the same place changes nothing (idempotence) and
        that the bindings proof holds.

        Parameters
        ----------
        text : str
            The content.
        line : int
            1-based line.
        column : int
            1-based column.
        rename : str
            The `rename` data.
        expected : str
            The fixed text.
        label : str
            Assertion label.
        fixer : Any
            The fixer (None: `Rename`).
        index : Any
            The module index (None: no project).

        Returns
        ----------
        None
            Nothing.
    """
    used: Any = fixer if fixer is not None else Rename()
    once: str = fix(used, text, line, column, rename, index)
    Assertion.eq(once, expected, label)
    Assertion.eq(fix(used, once, line, column, rename, index), once, f"{label}: idempotent")


def JT_fixers_declared() -> None:
    """
        Kinds and languages of the naming fixers.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["rename", "private_modifier"], "kinds")
    for fixer in FIXERS:
        Assertion.eq(fixer.languages, ("typescript",), f"{fixer.kind}: language")


def JT_rename_bindings() -> None:
    """
        `rename` renames a binding and every reference form of the file (T-10): plain uses, shorthand properties and
        destructuring shorthands written out, type references, `typeof` queries, JSDoc `@param` and `{@link}`, a
        namespace import, a type parameter, a function, `arguments`; a second pass changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("/**\n * Area.\n * @param side_length The side.\n */\nexport function area(side_length: number): number {\n"
                 "  const {size} = {size: side_length};\n  const o = {side_length};\n  return side_length * size + o.side_length;\n}\n")
    expected: str = ("/**\n * Area.\n * @param sideLength The side.\n */\nexport function area(sideLength: number): number {\n"
                     "  const {size} = {size: sideLength};\n  const o = {side_length: sideLength};\n  return sideLength * size + o.side_length;\n}\n")
    assert_renamed(text, 5, 22, "sideLength", expected, "parameter, JSDoc and shorthand property")
    text = "export function f(): number {\n  const {Size} = {Size: 1};\n  let n: typeof Size = Size;\n  return n;\n}\n"
    assert_renamed(text, 2, 10, "size", "export function f(): number {\n  const {Size: size} = {Size: 1};\n  let n: typeof size = size;\n  return n;\n}\n",
                   "destructuring shorthand and typeof")
    text = "export function first<item>(items: item[]): item {\n  return items[0];\n}\n"
    assert_renamed(text, 1, 23, "Item", "export function first<Item>(items: Item[]): Item {\n  return items[0];\n}\n", "type parameter")
    text = "import * as FooBar from './foo';\n\n/** Uses {@link FooBar}. */\nexport const used = FooBar;\n"
    assert_renamed(text, 1, 13, "fooBar", "import * as fooBar from './foo';\n\n/** Uses {@link fooBar}. */\nexport const used = fooBar;\n", "namespace import")
    text = "function Load_Value(): number {\n  return 1;\n}\n\nexport const used = Load_Value();\n"
    assert_renamed(text, 1, 10, "loadValue", "function loadValue(): number {\n  return 1;\n}\n\nexport const used = loadValue();\n", "function")
    text = "export function sum(values: number[]): number {\n  const arguments = values;\n  return arguments.length;\n}\n"
    assert_renamed(text, 2, 9, "args", "export function sum(values: number[]): number {\n  const args = values;\n  return args.length;\n}\n", "arguments")
    text = "export function f(): number {\n  const Total = 1;\n  return Total;\n}\nexport function g(): number {\n  const Total = 2;\n  return Total;\n}\n"
    assert_renamed(text, 2, 9, "total", "export function f(): number {\n  const total = 1;\n  return total;\n}\nexport function g(): number {\n  const Total = 2;\n  return Total;\n}\n",
                   "only the binding at the diagnostic")


def JT_rename_binding_refusals() -> None:
    """
        `rename` proposes nothing for names other files see (exported, `export {x}`, a script global, `declare`), a
        new name declared in a scope a reference sits in, a new name that captures a global, a reserved word, an
        overload set, a named import, an ambiguous `{@link}`, a file with `eval` or `with`, a missing `rename` data, or
        a position that is not a declaring name.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str, str], ...] = (
        ("export function Load_Value(): number {\n  return 1;\n}\n", 1, 17, "loadValue", "exported"),
        ("function Load_Value(): number {\n  return 1;\n}\nexport {Load_Value};\n", 1, 10, "loadValue", "export {x}"),
        ("function Load_Value(): number {\n  return 1;\n}\n", 1, 10, "loadValue", "global of a script"),
        ("export {};\ndeclare const Some_Value: number;\nconsole.log(Some_Value);\n", 2, 15, "someValue", "declare"),
        ("export function f(): number {\n  const Total = 1;\n  {\n    const total = 2;\n    return Total + total;\n  }\n}\n", 2, 9, "total", "collision in an inner scope"),
        ("export function f(): number {\n  const Total = 1;\n  return Total + total;\n}\n", 2, 9, "total", "captures a global"),
        ("export function f(): number {\n  const Total = 1;\n  return Total;\n}\n", 2, 9, "delete", "reserved word"),
        ("export {};\nfunction Over(a: number): number;\nfunction Over(a: string): number;\nfunction Over(a: unknown): number {\n  return 1;\n}\n"
         "console.log(Over(1));\n", 2, 10, "over", "overload set"),
        ("import {Foo_Bar} from './foo';\n\nexport const used = Foo_Bar;\n", 1, 9, "fooBar", "named import"),
        ("/** See {@link Total}. */\nexport function f(): number {\n  const Total = 1;\n  return Total;\n}\nexport function g(): number {\n  const Total = 2;\n"
         "  return Total;\n}\n", 3, 9, "total", "ambiguous JSDoc link"),
        ("export function f(): number {\n  const Total = 1;\n  return eval('Total');\n}\n", 2, 9, "total", "eval"),
        ("export function f(): number {\n  const Total = 1;\n  return Total;\n}\n", 2, 9, "", "no rename data"),
        ("export function f(): number {\n  const Total = 1;\n  return Total;\n}\n", 3, 10, "total", "a reference, not the declaration"),
    )
    for text, line, column, rename, label in cases:
        Assertion.eq(fix(Rename(), text, line, column, rename), text, label)


def JT_rename_enum_members() -> None:
    """
        `rename` renames an enum member, its references inside the enum, `Enum.x`, `Enum['x']` and `Enum.x` types
        (T-12); refused for an exported, ambient or merged enum, a key read through the enum value, an index that is
        not a string literal, a quoted key and a new name of another member.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "enum Color {\n  Red,\n  Blue = Red + 1,\n}\n\nexport const used: Color.Red[] = [Color.Red, Color['Red']];\n"
    expected: str = "enum Color {\n  RED,\n  Blue = RED + 1,\n}\n\nexport const used: Color.RED[] = [Color.RED, Color['RED']];\n"
    assert_renamed(text, 2, 3, "RED", expected, "enum member")
    text = "enum Mode {\n  Fast = 'Fast',\n}\n\nexport const mode = Mode.Fast;\n"
    assert_renamed(text, 2, 3, "FAST", "enum Mode {\n  FAST = 'Fast',\n}\n\nexport const mode = Mode.FAST;\n", "string member: the value stays")
    cases: tuple[tuple[str, int, int, str, str], ...] = (
        ("export enum Color {\n  Red,\n}\n", 2, 3, "RED", "exported enum"),
        ("export {};\ndeclare enum Color {\n  Red,\n}\nconsole.log(Color.Red);\n", 3, 3, "RED", "declare enum"),
        ("enum Color {\n  Red,\n}\nenum Color {\n  Blue = 1,\n}\nexport const used = Color.Red;\n", 2, 3, "RED", "merged enum"),
        ("enum Color {\n  Red,\n}\nexport const keys = Object.keys(Color);\n", 2, 3, "RED", "keys read"),
        ("enum Color {\n  Red,\n}\nexport function f(key: 'Red'): Color {\n  return Color[key];\n}\n", 2, 3, "RED", "dynamic index"),
        ("enum Color {\n  'Red' = 1,\n}\nexport const used = Color.Red;\n", 2, 3, "RED", "quoted key"),
        ("enum Color {\n  Red,\n  RED,\n}\nexport const used = Color.Red;\n", 2, 3, "RED", "collision"),
    )
    for case, line, column, rename, label in cases:
        Assertion.eq(fix(Rename(), case, line, column, rename), case, label)


def JT_rename_members() -> None:
    """
        `rename` renames a private member with its `this.x` accesses (a get and set pair, a parameter property and its
        constructor uses), and a static member of a class that is not exported with its `Class.x` accesses (T-13).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export class Counter {\n  private _count = 0;\n\n  bump(): number {\n    const step = (): number => this._count++;\n    return step();\n  }\n}\n"
    assert_renamed(text, 2, 11, "count",
                   "export class Counter {\n  private count = 0;\n\n  bump(): number {\n    const step = (): number => this.count++;\n    return step();\n  }\n}\n",
                   "private property", index=FakeIndex({}))
    text = "class Box {\n  constructor(private _size: number) {\n    console.log(_size);\n  }\n\n  area(): number {\n    return this._size * this._size;\n  }\n}\n" \
           "export const box = new Box(2);\n"
    assert_renamed(text, 2, 23, "size",
                   "class Box {\n  constructor(private size: number) {\n    console.log(size);\n  }\n\n  area(): number {\n    return this.size * this.size;\n  }\n}\n"
                   "export const box = new Box(2);\n", "parameter property")
    text = "export function f(): number {\n  class Local {\n    static MAX_SIZE = 1;\n  }\n  Local.MAX_SIZE++;\n  return Local.MAX_SIZE;\n}\n"
    assert_renamed(text, 3, 12, "maxSize", "export function f(): number {\n  class Local {\n    static maxSize = 1;\n  }\n  Local.maxSize++;\n  return Local.maxSize;\n}\n",
                   "static member of a local class")
    text = "class Temp {\n  private get _value(): number {\n    return 1;\n  }\n\n  private set _value(v: number) {}\n\n  read(): number {\n    return this._value;\n  }\n}\n" \
           "export const t = new Temp();\n"
    assert_renamed(text, 2, 15, "value",
                   "class Temp {\n  private get value(): number {\n    return 1;\n  }\n\n  private set value(v: number) {}\n\n  read(): number {\n    return this.value;\n  }\n}\n"
                   "export const t = new Temp();\n", "accessor pair")


def JT_rename_member_refusals() -> None:
    """
        `rename` proposes nothing for a public member, a decorated or `override` member, a class with a base outside the
        project, a member name the class already has, a bracket access, a receiver that is not provably the class, a
        destructuring of the member, a subclass that declares the new name, an exported class without project index,
        or whose subclass in another file declares the new name, and a static member of a class used as a value.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str, str, Any], ...] = (
        ("export class A {\n  Value = 1;\n}\n", 2, 3, "value", "public member of an exported class", None),
        ("class A {\n  @Input() private _v = 1;\n}\nexport const a = new A();\n", 2, 20, "v", "decorated", None),
        ("class A extends B {\n  private _v = 1;\n}\nexport const a = new A();\n", 2, 11, "v", "base outside the project", None),
        ("class A {\n  private _v = 1;\n  v(): number {\n    return this._v;\n  }\n}\nexport const a = new A();\n", 2, 11, "v", "member collision", None),
        ("class A {\n  private _v = 1;\n  get(): number {\n    return this['_v'];\n  }\n}\nexport const a = new A();\n", 2, 11, "v", "bracket access", None),
        ("class A {\n  private _v = 1;\n  same(o: A): boolean {\n    return o._v === this._v;\n  }\n}\nexport const a = new A();\n", 2, 11, "v",
         "receiver not provably the class", None),
        ("class A {\n  private _v = 1;\n  get(): number {\n    const {_v} = this;\n    return _v;\n  }\n}\nexport const a = new A();\n", 2, 11, "v", "destructuring", None),
        ("class A {\n  private _v = 1;\n}\nclass B extends A {\n  v = 2;\n}\nexport const b = new B();\n", 2, 11, "v", "subclass declares the name", None),
        ("export class A {\n  private _v = 1;\n}\n", 2, 11, "v", "exported class without index", None),
        ("export class A {\n  private _v = 1;\n}\n", 2, 11, "v", "subclass in another file",
         FakeIndex({"B": ({"path": "src/b.ts", "bases": ("A",), "members": ({"name": "v"},)},)})),
        ("export class A {\n  private _v = 1;\n}\n", 2, 11, "v", "public entry point", FakeIndex({}, frozenset({"sample.ts"}))),
        ("export function f(): unknown {\n  class Local {\n    static MAX_SIZE = 1;\n  }\n  return Local;\n}\n", 3, 12, "maxSize", "class used as a value", None),
        ("interface Shape {\n  Side: number;\n}\nexport const s: Shape = {Side: 1};\n", 2, 3, "side", "interface member", None),
        ("export const point = {\n  X_Value: 1,\n};\n", 2, 3, "xValue", "object literal property", None),
        ("class A {\n  private _v = 1;\n  override read(): number {\n    return this._v;\n  }\n}\nexport const a = new A();\n", 3, 12, "readValue",
         "override method", None),
    )
    for text, line, column, rename, label, index in cases:
        Assertion.eq(fix(Rename(), text, line, column, rename, index), text, label)


def JT_private_modifier() -> None:
    """
        `private_modifier` turns `#x` into `private x` on every declaration (a get and set pair together) and every
        access of the class body (T-52), and proposes nothing for a static private member, a brand check, a member `x`
        the class has, a subclass or a nested class with `x` or `#x`, a decorated member, a base outside the project.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class Counter {\n  #value = 0;\n\n  bump(o: Counter): number {\n    this.#value += o.#value;\n    return this.#value;\n  }\n}\n" \
                "export const c = new Counter();\n"
    expected: str = "class Counter {\n  private value = 0;\n\n  bump(o: Counter): number {\n    this.value += o.value;\n    return this.value;\n  }\n}\n" \
                    "export const c = new Counter();\n"
    assert_renamed(text, 2, 3, "", expected, "field", PrivateModifier())
    Assertion.eq(VERIFIER.bindings_proof(unit_of(text), unit_of(expected), {"#value": "value"}, frozenset({"private"}), True), None, "bindings proof")
    text = "class T {\n  readonly #v = 1;\n  get #g(): number {\n    return this.#v;\n  }\n  set #g(x: number) {}\n  read(): number {\n    return this.#g;\n  }\n}\n" \
           "export const t = new T();\n"
    assert_renamed(text, 3, 3, "", "class T {\n  readonly #v = 1;\n  private get g(): number {\n    return this.#v;\n  }\n  private set g(x: number) {}\n"
                   "  read(): number {\n    return this.g;\n  }\n}\nexport const t = new T();\n", "accessor pair", PrivateModifier())
    assert_renamed(text, 2, 3, "", "class T {\n  private readonly v = 1;\n  get #g(): number {\n    return this.v;\n  }\n  set #g(x: number) {}\n"
                   "  read(): number {\n    return this.#g;\n  }\n}\nexport const t = new T();\n", "after a modifier", PrivateModifier())
    cases: tuple[tuple[str, int, int, str], ...] = (
        ("class A {\n  static #v = 1;\n}\nexport const a = new A();\n", 2, 3, "static"),
        ("class A {\n  #v = 1;\n  static is(o: object): boolean {\n    return #v in o;\n  }\n}\nexport const a = new A();\n", 2, 3, "brand check"),
        ("class A {\n  #v = 1;\n  v = 2;\n}\nexport const a = new A();\n", 2, 3, "member x exists"),
        ("class A {\n  #v = 1;\n}\nclass B extends A {\n  v = 2;\n}\nexport const b = new B();\n", 2, 3, "subclass declares x"),
        ("class A {\n  #v = 1;\n  make(): object {\n    return class {\n      #v = 2;\n    };\n  }\n}\nexport const a = new A();\n", 2, 3, "nested class with #x"),
        ("class A {\n  @Input() #v = 1;\n}\nexport const a = new A();\n", 2, 3, "decorated"),
        ("class A extends B {\n  #v = 1;\n}\nexport const a = new A();\n", 2, 3, "base outside the project"),
        ("export class A {\n  #v = 1;\n}\n", 2, 3, "exported class without index"),
    )
    for case, line, column, label in cases:
        Assertion.eq(fix(PrivateModifier(), case, line, column), case, label)


def JT_rename_mentions() -> None:
    """
        A rename rewrites the backticked mentions `` `old` `` of the comments of its scope: the enclosing function for
        a local (a mention outside it stays), the whole file for a module binding; mentions stay when another binding
        of the file has the name; the proof refuses any other change of a comment.

        Returns
        ----------
        None
            Nothing.
    """
    local: str = ("// Not `Total`.\nexport function f(): number {\n  // Holds `Total`, not Total.\n  const Total = 1;\n  return Total;\n}\n")
    assert_renamed(local, 4, 9, "total", local.replace("Holds `Total`", "Holds `total`").replace("const Total", "const total").replace("return Total", "return total"),
                   "local: mentions of the function")
    module: str = "/**\n * Describes `Big_value`.\n */\nconst Big_value = 1;\n\n/** Uses `Big_value`. */\nexport const used = Big_value;\n"
    assert_renamed(module, 4, 7, "bigValue", module.replace("Big_value", "bigValue"), "module: mentions of the file")
    twice: str = "export function f(): number {\n  // Holds `Total`.\n  const Total = 1;\n  return Total;\n}\n\nexport function g(Total: number): number {\n  return Total;\n}\n"
    once: str = fix(Rename(), twice, 3, 9, "total")
    Assertion("const total = 1;\n  return total;" in once and "Holds `Total`" in once, "another binding of the name: mentions stay")
    before: Any = analyse("// Holds `a`.\nconst a = 1;\n")
    Assertion.eq(renamed_comments_problem(before, analyse("// Holds `b`.\nconst b = 1;\n"), {"a": "b"}), None, "mention renamed")
    Assertion.eq(renamed_comments_problem(before, analyse("// Keeps `b`.\nconst b = 1;\n"), {"a": "b"}), "the comment at line 1 changed other than by the rename",
                 "other comment change")


def JT_bindings_proof_renames() -> None:
    """
        `bindings_proof` with a `renames` mapping (TS2): it accepts a consistent rename with a shorthand written out,
        and refuses a rename that captures a reference, a token changed outside the mapping, a member name renamed
        without `members`, and a rename of one use only; without a mapping it still compares positions one for one.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "export function f(): number {\n  const Total = 1;\n  const o = {Total};\n  return Total + o.Total;\n}\n"
    good: str = "export function f(): number {\n  const total = 1;\n  const o = {Total: total};\n  return total + o.Total;\n}\n"
    Assertion.eq(VERIFIER.bindings_proof(unit_of(before), unit_of(good), {"Total": "total"}), None, "consistent rename")
    capture: str = "export function f(total: number): number {\n  {\n    const Total = 1;\n    return Total + total;\n  }\n}\n"
    captured: str = "export function f(total: number): number {\n  {\n    const total = 1;\n    return total + total;\n  }\n}\n"
    Assertion(VERIFIER.bindings_proof(unit_of(capture), unit_of(captured), {"Total": "total"}) is not None, "capture refused")
    changed: str = "export function f(): number {\n  const total = 1;\n  const o = {Total: total};\n  return total - o.Total;\n}\n"
    Assertion(VERIFIER.bindings_proof(unit_of(before), unit_of(changed), {"Total": "total"}) is not None, "other token changed")
    member: str = "export function f(): number {\n  const total = 1;\n  const o = {Total: total};\n  return total + o.total;\n}\n"
    Assertion(VERIFIER.bindings_proof(unit_of(before), unit_of(member), {"Total": "total"}) is not None, "member renamed without members")
    partial: str = "export function f(): number {\n  const total = 1;\n  const o = {Total: total};\n  return Total + o.Total;\n}\n"
    Assertion(VERIFIER.bindings_proof(unit_of(before), unit_of(partial), {"Total": "total"}) is not None, "one use left")
    Assertion.eq(VERIFIER.bindings_proof(unit_of("export {};\nvar a = 1;\na++;\n"), unit_of("export {};\nlet a = 1;\na++;\n")), None, "keyword swap")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.names and jccs_typescript.fixers.rename (plan 28, T-10, T-12, T-13, T-52, TS1, TS2):
# file-local renames of bindings, enum members and class members, the private modifier, and the rename proof.
JTT_TYPESCRIPT_UNITS_Fixers_Names: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Names.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Names.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Names))
