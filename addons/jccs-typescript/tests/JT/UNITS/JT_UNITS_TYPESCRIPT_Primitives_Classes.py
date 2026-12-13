from types import SimpleNamespace

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.primitives import Layer
from jccs_typescript.primitives.classes import CLASS_CHECKS, Classes, Decorators

from ..helpers import suite_exit_code
from .run_primitive import findings, positions


# Broken input every check must survive.
BROKEN: str = "class A extends {\n  constructor(private = ) { this. }\n  get x( { return\n  static [ = 1;\n}\nnew\n@\n"


def _at(text: str, check: str, path: str = "a.ts") -> list[tuple[int, int]]:
    """
        Positions of the findings of one check of `typescript:classes` on one file.

        Parameters
        ----------
        text : str
            The content.
        check : str
            The check.
        path : str
            The file name.

        Returns
        ----------
        list[tuple[int, int]]
            The positions.
    """
    return positions({path: text}, Classes(), check=check)


def JT_classes_layers() -> None:
    """
        `check` defaults to `static_only`; only the checks that read the module index need the PROJECT layer.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Classes = Classes()
    Assertion.eq(primitive.parameters[0].default, "static_only", "default check")
    Assertion.eq(len(CLASS_CHECKS), 18, "every check of the plan")

    def check(value: str | None) -> SimpleNamespace:
        """
            A check definition whose `check` parameter is written as a value (None: not written).

            Parameters
            ----------
            value : str | None
                The value.

            Returns
            ----------
            SimpleNamespace
                The check.
        """
        return SimpleNamespace(parameters={} if value is None else {"check": SimpleNamespace(value=value, reference=None)})

    Assertion.eq([primitive.required_layer(check(value)) for value in (None, "static_this", "static_dispatch", "bracket_visibility_bypass")],
                 [Layer.SYNTAX, Layer.SYNTAX, Layer.PROJECT, Layer.PROJECT], "layers")


def JT_classes_shape_checks() -> None:
    """
        Container classes, constructor-only members, static `this`, `new` without parentheses, useless constructors.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_at("class A {\n  static x = 1;\n}\nclass B extends A {\n  static y = 1;\n}\nclass C {\n  static x = 1;\n  y = 2;\n}\n", "static_only"),
                 [(1, 7)], "static_only: bases and instance members exempt")
    only: str = ("class A {\n  private a = 1;\n  private b = 2;\n  constructor(private c: number, private d: number) {\n"
                 "    console.log(this.a, c);\n  }\n  m(): number {\n    return this.b + this.d;\n  }\n}\n")
    Assertion.eq(findings({"a.ts": only}, Classes(), check="constructor_only_members"), [("a.ts", 2, 11, "a"), ("a.ts", 4, 23, "c")], "constructor only")
    statics: str = ("class A {\n  static a = 1;\n  static b = this.a;\n  c = this.a;\n  static m(): number {\n    const f = () => this.a;\n"
                    "    return function(this: unknown) { return this; }.call(null) ? f() : 0;\n  }\n  static {\n    this.a = 2;\n  }\n}\n")
    Assertion.eq(_at(statics, "static_this"), [(6, 21), (10, 5), (3, 14)], "static this (nested functions excluded)")
    Assertion.eq(_at("const a = new Date;\nconst b = new Date();\nconst c = new Map<string, number>;\n", "new_without_arguments"), [(1, 11), (3, 11)], "new")
    useless: str = ("class A {}\nclass B extends A {\n  constructor(...args: number[]) {\n    super(...args);\n  }\n}\n"
                    "class C extends A {\n  constructor(a: number) {\n    super(a, 1);\n  }\n}\nclass D {\n  protected constructor() {}\n}\n"
                    "class E {\n  constructor(@Inject() a: number) {}\n}\n")
    Assertion.eq(_at(useless, "useless_constructor"), [(3, 3)], "useless constructors")


def JT_classes_member_checks() -> None:
    """
        Readonly candidates, parameter property and field initialiser candidates, optional parameter properties,
        initialisers reading parameter properties, stable shape.

        Returns
        ----------
        None
            Nothing.
    """
    readonly: str = ("export class A {\n  private a = 1;\n  private b = 1;\n  c = 1;\n  constructor(private d: number, private readonly e: number) {\n"
                     "    this.b = 2;\n  }\n  m(): void {\n    this.a++;\n  }\n}\nclass B {\n  c = 1;\n  static s = 1;\n  static {\n    B.s = 2;\n  }\n}\n"
                     "console.log(new B());\n")
    Assertion.eq(findings({"a.ts": readonly}, Classes(), check="readonly_candidates"),
                 [("a.ts", 3, 11, "b"), ("a.ts", 5, 23, "d"), ("a.ts", 13, 3, "c"), ("a.ts", 14, 10, "s")], "readonly")
    plumbing: str = ("class A {\n  private a: number;\n  private b: number;\n  private c = 0;\n  constructor(a: number, b: number) {\n    this.a = a;\n"
                     "    this.b = 1;\n    this.c = a;\n    if (a) {\n      this.b = b;\n    }\n  }\n}\nconsole.log(A);\n")
    Assertion.eq(_at(plumbing, "parameter_property_candidates"), [(6, 5)], "parameter properties")
    Assertion.eq(_at(plumbing, "field_initializer_candidates"), [(7, 5)], "field initialisers")
    optional: str = ("export class A {\n  constructor(private a?: number, private b?: number|undefined, c?: number) {}\n}\n"
                     "class B {\n  constructor(private a?: number) {}\n}\nconsole.log(B);\n")
    Assertion.eq(_at(optional, "optional_parameter_property_undefined"), [(2, 23)], "exported classes only")
    reads: str = "class A {\n  x = this.p + 1;\n  static y = 1;\n  z = this.y;\n  constructor(private p: number, y: number) {}\n}\nconsole.log(A);\n"
    Assertion.eq(_at(reads, "initializer_reads_parameter_property"), [(2, 7)], "initialisers")
    shape: str = "class A {\n  a?: number;\n  b?: number = undefined;\n  declare c?: number;\n  m(): void {\n    delete this.b;\n  }\n}\nconsole.log(A);\n"
    Assertion.eq(_at(shape, "deleted_properties"), [(2, 3), (6, 5)], "stable shape")


def JT_classes_accessor_and_misc_checks() -> None:
    """
        Visibility bypass (project classes), pure getters, trivial accessors, defineProperty accessors, `public`,
        prototype manipulation with built-ins shadowed or not.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.ts": "export class Vault {\n  protected key = 1;\n  m(): number {\n    return this['key'];\n  }\n}\n",
                             "b.ts": "import {Vault} from './a';\n\nexport const k = (new Vault() as any)['key'] + ({} as any)['other'];\n"}
    Assertion.eq(findings(files, Classes(), check="bracket_visibility_bypass"), [("b.ts", 3, 18, "key")], "visibility bypass")
    getters: str = ("let n = 0;\nclass A {\n  private c = 0;\n  get a(): number {\n    let x = 1;\n    x++;\n    n++;\n    return x;\n  }\n"
                    "  get b(): number {\n    const f = () => { this.c = 1; };\n    return this.c;\n  }\n}\nconsole.log(A);\n")
    Assertion.eq(_at(getters, "pure_getters"), [(7, 5)], "pure getters")
    trivial: str = ("class A {\n  private x = 0;\n  get v(): number {\n    return this.x;\n  }\n  set v(w: number) {\n    this.x = w;\n  }\n"
                    "  get u(): number {\n    return this.x;\n  }\n}\nconsole.log(A);\n")
    Assertion.eq(_at(trivial, "trivial_accessors"), [(3, 7)], "trivial pair only")
    define: str = ("Object.defineProperty(o, 'a', {get: () => 1});\nObject.defineProperties(o, {b: {set(v: number) {}}});\n"
                   "Object.defineProperty(o, 'c', {value: 1});\nconst o = {};\n")
    Assertion.eq(_at(define, "define_property_accessors"), [(1, 1), (2, 1)], "defineProperty")
    Assertion.eq(_at("const Object = {defineProperty(a: unknown, b: unknown, c: unknown): void {}};\nObject.defineProperty(1, 2, {get() {}});\n",
                     "define_property_accessors"), [], "shadowed Object")
    public: str = "class A {\n  public a = 1;\n  public constructor(public b: number, public readonly c: number) {}\n}\nconsole.log(A);\n"
    Assertion.eq(_at(public, "public_modifier"), [(2, 3), (3, 3), (3, 40)], "public")
    prototypes: str = ("function F() {}\nF.prototype.m = function() {};\nArray.prototype.x = 1;\nObject.setPrototypeOf(F, null);\n"
                       "Object.assign(F.prototype, {});\n")
    Assertion.eq(_at(prototypes, "prototype_manipulation"), [(2, 1), (4, 1), (5, 1)], "prototypes; built-ins left to TSGOOGLE-X14")
    Assertion.eq(_at("class Array {}\nArray.prototype.x = 1;\n", "prototype_manipulation"), [(2, 1)], "shadowed built-in")


def JT_classes_static_dispatch() -> None:
    """
        `static_dispatch` reads the bases and static members of project classes from the module index, across files.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "base.ts": "export class Base {\n  static create(): Base {\n    return new Base();\n  }\n}\n",
        "sub.ts": "import {Base} from './base';\n\nexport class Sub extends Base {\n  static other(): void {}\n}\n",
        "use.ts": "import {Base} from './base';\nimport {Sub} from './sub';\n\nBase.create();\nSub.create();\nSub.other();\n",
    }
    Assertion.eq(findings(files, Classes(), check="static_dispatch"), [("use.ts", 5, 1, "Sub.create")], "inherited static")


def JT_decorators() -> None:
    """
        `typescript:decorators`: local, global and project decorators are reported; packages of `allow_packages`
        (default `@angular/*`, `@polymer/*`) are not; the parameter changes the allowed packages.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("import {Component, Input} from '@angular/core';\nimport {custom} from './custom';\nimport * as lit from 'lit/decorators';\n"
                 "function local(): void {}\n\n@Component({})\n@custom\n@local\n@lit.customElement('x')\n@unknownGlobal\nexport class A {\n"
                 "  @Input() a = 1;\n}\n")
    Assertion.eq(Decorators().parameters[0].default, ("@angular/*", "@polymer/*"), "default packages")
    Assertion.eq(findings({"a.ts": text}, Decorators()), [("a.ts", 7, 1, "custom"), ("a.ts", 8, 1, "local"), ("a.ts", 9, 1, "lit"),
                                                          ("a.ts", 10, 1, "unknownGlobal")], "defaults")
    Assertion.eq(positions({"a.ts": text}, Decorators(), allow_packages=("lit/*", "./custom")), [(6, 1), (8, 1), (10, 1), (12, 3)], "own list")


def JT_classes_tolerance() -> None:
    """
        Every check of `typescript:classes` and `typescript:decorators` survives broken input.

        Returns
        ----------
        None
            Nothing.
    """
    for check in CLASS_CHECKS:
        for _, line, column, _ in findings({"broken.ts": BROKEN}, Classes(), check=check):
            Assertion(line >= 1 and column >= 1, f"{check}: position")
    findings({"broken.ts": BROKEN}, Decorators())


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.classes (plan 27, sections 7.4 and 7.5): every check of typescript:classes and
# typescript:decorators.
JTT_TYPESCRIPT_UNITS_Primitives_Classes: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Classes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Classes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Classes))
