from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.primitives.declarations import BooleanProperties, DeclarationOrder, Declarations, Destructuring, ObjectKeys, PRIMITIVES, Spread

from ..helpers import suite_exit_code
from .run_primitive import findings, positions


# Broken input every primitive of the family must survive (error nodes, unterminated constructs).
BROKEN: str = "let = ;\nclass { [ }\nfunction (a, {b: } = ) {\nconst {x: {y}} = ;\nexport let\nvar\n"


def _spec(primitive: object, name: str) -> object:
    """
        The parameter specification of a primitive by name.

        Parameters
        ----------
        primitive : object
            The primitive.
        name : str
            The parameter name.

        Returns
        ----------
        object
            The ArgumentSpec.
    """
    return next(spec for spec in primitive.parameters if spec.name == name)  # type: ignore[attr-defined]


def JT_declarations_var() -> None:
    """
        `check = var` (the default): `var` statements and `for` headers; ambient `declare var` and declaration files are
        not reported.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Declarations = Declarations()
    Assertion.eq(_spec(primitive, "check").default, "var", "default check")
    text: str = "var a = 1;\nfor (var i = 0; i < 2; i++) {}\ndeclare var b: number;\ndeclare namespace N {\n  var c: number;\n}\nlet d = a;\n"
    Assertion.eq(positions({"a.ts": text}, primitive), [(1, 1), (2, 6)], "var statements")
    Assertion.eq(positions({"g.d.ts": "var e: number;\n"}, primitive), [], "declaration file")


def JT_declarations_prefer_const() -> None:
    """
        `prefer_const`: a `let` whose names all have a value and are never written; writes of any kind, a missing
        initialiser, a partly written destructuring or a namespace export keep `let`; `for...of` heads count as a value.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("let a = 1;\nlet b = 1;\nb++;\nlet c;\nc = 2;\nlet [d, e] = [1, 2];\ne = 3;\nlet {f} = {f: 1};\n"
                 "for (let g of [1]) {}\nfor (let h = 0; h < 1; h++) {}\nlet k = 0;\n[k] = [1];\nconsole.log(a, b, c, d, e, f, k);\n"
                 "namespace N {\n  export let n = 1;\n}\n")
    Assertion.eq(findings({"a.ts": text}, Declarations(), check="prefer_const"),
                 [("a.ts", 1, 5, "a"), ("a.ts", 8, 5, "pattern"), ("a.ts", 9, 10, "g")], "candidates")


def JT_declarations_use_before() -> None:
    """
        `use_before_declaration`: a read or a write before the declaration in the same function; uses inside a nested
        function and type positions are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("console.log(a);\nconst a = 1;\nfunction f(): number {\n  return b;\n}\nconst b = 2;\nlet t: typeof c;\nconst c = 3;\n"
                 "x = 1;\nvar x: number;\nconsole.log(f, t);\n")
    Assertion.eq(findings({"a.ts": text}, Declarations(), check="use_before_declaration"), [("a.ts", 1, 13, "a"), ("a.ts", 9, 1, "x")], "early uses")


def JT_declarations_one_per_statement() -> None:
    """
        `one_per_statement`: several declarators in one statement; `exempt_for_initializer` leaves `for` initialisers
        alone (TSCORE-S7) and is off by default (TSGOOGLE-V4).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a = 1, b = 2;\nfor (let i = 0, j = 1; i < j; i++) {}\nexport const c = 1, d = 2;\n"
    Assertion.eq(_spec(Declarations(), "exempt_for_initializer").default, False, "default exemption")
    Assertion.eq(positions({"a.ts": text}, Declarations(), check="one_per_statement"), [(1, 1), (2, 6), (3, 8)], "no exemption")
    Assertion.eq(positions({"a.ts": text}, Declarations(), check="one_per_statement", exempt_for_initializer=True), [(1, 1), (3, 8)], "for exempt")


def JT_destructuring_checks() -> None:
    """
        Every `check` of `typescript:destructuring`, with what each must not report.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Destructuring = Destructuring()
    holes: str = "export function f(): void {\n  const [a, b, , c] = [1, 2, 3, 4];\n  console.log(a, c);\n}\nexport const [x, y] = [1, 2];\n"
    Assertion.eq(findings({"a.ts": holes}, primitive), [("a.ts", 2, 13, "b")], "array_holes (default): exported names are used")
    exported: str = "const pair = [1, 2];\nexport const [p, q] = pair;\nexport const {length} = pair;\nconst [r] = pair;\nexport {r};\n"
    Assertion.eq(positions({"a.ts": exported}, primitive, check="export"), [(2, 14), (3, 14)], "export")
    parameters: str = ("export function f([a, b] = [1], [c] = [], {d} = {d: 1}, {e} = {}, {g: {h}, 'i': j, [k]: l, m = 1, ...n}: any = {}): void {}\n"
                       "const k = 'k';\n")
    Assertion.eq(positions({"a.ts": parameters}, primitive, check="array_parameter_default"), [(1, 28)], "array default")
    Assertion.eq(positions({"a.ts": parameters}, primitive, check="object_parameter_default"), [(1, 49)], "object default")
    Assertion.eq(findings({"a.ts": parameters}, primitive, check="parameter_depth"), [("a.ts", 1, 71, "g")], "nested pattern")
    Assertion.eq([name for _, _, _, name in findings({"a.ts": parameters}, primitive, check="parameter_shorthand")], ["i", "k"],
                 "renamed, quoted and computed keys; nested ones left to parameter_depth")


def JT_object_keys_checks() -> None:
    """
        `typescript:object_keys`: mixed quoting (numbers and computed keys not counted), computed non-symbol keys with
        unquoted keys, class member names; a shadowed `Symbol` is not a symbol.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: ObjectKeys = ObjectKeys()
    text: str = ("const k = 'k';\nconst s = Symbol('s');\nconst a = {x: 1, 'y': 2, 3: 4};\nconst b = {'y': 2, 3: 4, [k]: 1};\n"
                 "const c = {x: 1, [k]: 2, [s]: 3, [Symbol.iterator]: 4};\nconsole.log(a, b, c);\n")
    Assertion.eq(findings({"a.ts": text}, primitive), [("a.ts", 3, 18, "y")], "mixed_quoting (default)")
    Assertion.eq(positions({"a.ts": text}, primitive, check="computed_non_symbol"), [(5, 19)], "computed with unquoted keys")
    members: str = "const k = 'k';\nexport class A {\n  'q' = 1;\n  [k] = 2;\n  [Symbol.iterator](): void {}\n}\n"
    Assertion.eq(positions({"a.ts": members}, primitive, check="class_member_names"), [(3, 3), (4, 4)], "class members")
    shadowed: str = "const Symbol = {iterator: 'x'};\nexport class A {\n  [Symbol.iterator](): void {}\n}\n"
    Assertion.eq(positions({"a.ts": shadowed}, primitive, check="class_member_names"), [(3, 4)], "shadowed Symbol")


def JT_declaration_order() -> None:
    """
        `typescript:declaration_order`: types after code, at module level and in namespace bodies; imports, re-exports
        and directives are neutral; `enums = types` makes enums types; `types_first = false` turns it off.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("'use strict';\nimport {x} from './x';\nexport * from './y';\ninterface A {}\nenum E {}\nconst c = x;\n"
                 "type B = number;\nnamespace N {\n  interface C {}\n  const d = 1;\n  export interface D {}\n}\nenum F {}\n")
    Assertion.eq(findings({"a.ts": text}, DeclarationOrder()), [("a.ts", 7, 6, "B"), ("a.ts", 11, 20, "D")], "defaults")
    Assertion.eq(positions({"a.ts": text}, DeclarationOrder(), enums="types"), [(7, 6), (13, 6), (11, 20)], "enums as types: file first, then namespaces")
    Assertion.eq(positions({"a.ts": text}, DeclarationOrder(), types_first=False), [], "off")


def JT_boolean_properties() -> None:
    """
        `typescript:boolean_properties`: interfaces, type literals and classes (parameter properties included) with
        more than `max` booleans (default 2).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("interface A {\n  a: boolean;\n  b: boolean;\n  c: boolean;\n}\ntype T = {a: boolean, b: boolean};\n"
                 "class K {\n  a = true;\n  b: boolean = false;\n  constructor(private c: boolean) {}\n}\nconsole.log(K);\n")
    Assertion.eq(_spec(BooleanProperties(), "max").default, 2, "default max")
    Assertion.eq(findings({"a.ts": text}, BooleanProperties()), [("a.ts", 1, 11, "A"), ("a.ts", 7, 7, "K")], "default")
    Assertion.eq(positions({"a.ts": text}, BooleanProperties(), max=1), [(1, 11), (6, 10), (7, 7)], "max 1")


def JT_spread() -> None:
    """
        `typescript:spread`: categories of `forbid_non_plain`, arrays on and off; names and calls are unknown and
        never reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("const o = {a: 1};\nconst a = {...[1], ...new Map(), ...'s', ...o, ...f(), ...(() => 1)};\n"
                 "const b = [...o, ...{a: 1}, ...'abc', ...1];\nfunction f(): object {\n  return {};\n}\nconsole.log(a, b);\n")
    Assertion.eq(positions({"a.ts": text}, Spread()), [(2, 12), (2, 20), (2, 34), (2, 56), (3, 18), (3, 39)], "defaults")
    Assertion.eq(positions({"a.ts": text}, Spread(), forbid_non_plain=("primitive",), arrays=False), [(2, 34)], "primitives only")
    Assertion.eq(positions({"a.ts": "const undefined = {a: 1};\nconst c = {...undefined};\nconsole.log(c);\n"}, Spread()), [], "shadowed undefined")


def JT_refusals_and_tolerance() -> None:
    """
        An unknown `check` value is refused when the rule loads (the enum coercion raises); every primitive of the
        family survives broken input and gives findings only at real positions.

        Returns
        ----------
        None
            Nothing.
    """
    for primitive in PRIMITIVES:
        Assertion.eq(primitive.languages, ("typescript",), f"{primitive.kind}: language")
        check: object = next((spec for spec in primitive.parameters if spec.name == "check"), None)
        if check is not None:
            try:
                check.coerce("nope")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - any refusal of the value is fine here
                pass
            else:
                Assertion(False, f"{primitive.kind}: unknown check accepted")
            for value in check.choices:  # type: ignore[attr-defined]
                for _, line, column, _ in findings({"broken.ts": BROKEN}, primitive, check=value):
                    Assertion(line >= 1 and column >= 1, f"{primitive.kind}/{value}: position")
        else:
            findings({"broken.ts": BROKEN}, primitive)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.declarations (plan 27, section 7.4): declarations, destructuring, object keys,
# declaration order, boolean properties, spread.
JTT_TYPESCRIPT_UNITS_Primitives_Declarations: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Declarations.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Declarations.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Declarations))
