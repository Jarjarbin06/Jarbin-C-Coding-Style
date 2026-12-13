import re
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.primitives.comments import ScanContext
from jccs_typescript.primitives.naming import ENTITIES_KEY, PRIMITIVES, TsNaming, naming_entities, returns_jsx, style_matches
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, corpus, suite_exit_code


class FakeIndex:
    """
        Module index of a project, reduced to the class table `typescript:naming` reads (`base_chain`).

        Attributes
        ----------
        classes : Mapping[str, tuple[Mapping[str, Any], ...]]
            Class facts by name.
    """

    def __init__(self, classes: Mapping[str, tuple[Mapping[str, Any], ...]]) -> None:
        """
            Keep the class table.

            Parameters
            ----------
            classes : Mapping[str, tuple[Mapping[str, Any], ...]]
                Class facts by name.

            Returns
            ----------
            None
                Nothing.
        """
        self.classes: Mapping[str, tuple[Mapping[str, Any], ...]] = classes

    def base_chain(self, name: str) -> tuple[Mapping[str, Any], ...]:
        """
            Facts of a class and of its bases (one level is enough for the tests).

            Parameters
            ----------
            name : str
                The class name.

            Returns
            ----------
            tuple[Mapping[str, Any], ...]
                The facts.
        """
        return self.classes.get(name, ())


def scan(text: str, target: str | None = None, path: str = "sample.ts", settings: Mapping[str, Any] | None = None, index: Any = None,
         name: str | None = None, **parameters: Any) -> list[tuple[int, int, str]]:
    """
        Scan one text with `typescript:naming`, its parameter defaults overridden by keywords.

        Parameters
        ----------
        text : str
            Content of the file.
        target : str | None
            `target` of the check (None: `any`).
        path : str
            Relative path (its name gives the kind).
        settings : Mapping[str, Any] | None
            `[addon:typescript]` values.
        index : Any
            Module index (None: no project).
        name : str | None
            `where.name` substring (None: every name).
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[int, int, str]]
            (line, column, name) of every finding, in order.
    """
    primitive: TsNaming = TsNaming()
    unit: TypeScriptUnit = analyse(text, path)
    selection: Any = SimpleNamespace(target=target, name_matches=lambda value: name is None or (value is not None and name in value))
    context: ScanContext = ScanContext.build(primitive.bound(MappingProxyType(parameters)), selection, MappingProxyType(dict(settings or {})), index)
    return [(item.line, item.column, item.name or "") for item in primitive.scan(path, unit, context)]


def names(found: list[tuple[int, int, str]]) -> list[str]:
    """
        Names of findings.

        Parameters
        ----------
        found : list[tuple[int, int, str]]
            Findings of `scan`.

        Returns
        ----------
        list[str]
            The names, in order.
    """
    return [item[2] for item in found]


def JT_declared_primitive() -> None:
    """
        One primitive, `naming`, for TypeScript, with the defaults of the plan.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: TsNaming = PRIMITIVES[0]
    Assertion.eq((len(PRIMITIVES), primitive.kind, primitive.languages), (1, "naming", ("typescript",)), "declared")
    defaults: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    Assertion.eq((defaults["ascii_only"], defaults["max_consecutive_capitals"], defaults["short_name_max_scope_lines"], defaults["underscore"]),
                 (False, 0, 0, "ignore"), "defaults off")
    Assertion.eq((defaults["skip_overrides"], defaults["skip_quoted"], defaults["skip_tests"]), (True, True, True), "skips on")
    Assertion.eq(primitive.targets[0], "any", "default target")


def JT_styles() -> None:
    """
        Styles ignore leading and trailing `_` and a trailing `$`; UpperCamelCase refuses long ALL_CAPS words.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, str, bool]] = [
        ("FooBar", "upper_camel", True), ("fooBar", "upper_camel", False), ("ID", "upper_camel", True), ("HTTP", "upper_camel", False),
        ("fooBar", "lower_camel", True), ("foo_bar", "lower_camel", False), ("_unused", "lower_camel", True), ("clicks$", "lower_camel", True),
        ("FOO_BAR", "constant_case", True), ("FOO__BAR", "constant_case", False), ("Foo", "constant_case", False),
        ("T", "single_upper_or_upper_camel", True), ("TKey", "single_upper_or_upper_camel", True), ("t", "single_upper_or_upper_camel", False),
        ("anything_Goes", "any", True),
    ]
    for value, style, expected in cases:
        Assertion.eq(style_matches(value, style), expected, f"{value} {style}")


def JT_entities() -> None:
    """
        Entities are collected once per unit with their targets, scope, member modifiers and aliases.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("export class Foo {\n  static readonly MAX = Other.MAX;\n  constructor(private readonly bar: number) {}\n}\n"
                 "const LIMIT = 1;\nlet counter = 0;\nfunction run(): void {\n  const {VALUE} = Config;\n  for (const item of []) {}\n}\n"
                 "import * as ns from './ns';\nenum E { A }\ninterface I { m(): void; }\ntype T = string;\n")
    unit: TypeScriptUnit = analyse(text)
    found: dict[str, tuple[str, ...]] = {entity.name: tuple(sorted(entity.targets)) + (entity.scope,) for entity in naming_entities(unit)}
    Assertion.eq(found["Foo"], ("class", "module"), "class")
    Assertion.eq(found["MAX"], ("alias", "constant", "property", "module"), "static readonly alias")
    Assertion.eq(found["bar"], ("parameter", "property", "local"), "parameter property")
    Assertion.eq(found["LIMIT"], ("constant", "module_variable", "module"), "module const")
    Assertion.eq(found["counter"], ("module_variable", "module"), "module let")
    Assertion.eq(found["VALUE"], ("alias", "local_variable", "local"), "destructured alias")
    Assertion.eq(found["item"], ("local_variable", "local"), "loop variable")
    Assertion.eq(found["ns"], ("namespace_import", "module"), "namespace import")
    Assertion.eq((found["E"], found["A"], found["I"], found["m"], found["T"]),
                 (("enum", "module"), ("enum_member", "module"), ("interface", "module"), ("method", "module"), ("type_alias", "module")), "types")
    Assertion.eq(naming_entities(unit) is unit.memo[ENTITIES_KEY], True, "memoised")


def JT_components_and_decorators() -> None:
    """
        In `.tsx` files, functions that return JSX are components; functions used as decorators are decorators.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function card() { return (<div />); }\nconst list = () => cond ? <ul /> : null;\nfunction helper() { const f = () => <b />; return f; }\n"
                 "function logged(t: unknown) {}\n@logged class A {}\n")
    Assertion.eq(names(scan(text, "component", "view.tsx", style=("upper_camel",))), ["card", "list", "f"], "components")
    Assertion.eq(names(scan(text, "function", "view.tsx", style=("upper_camel",))), ["helper"], "functions")
    Assertion.eq(names(scan(text, "decorator", "view.tsx", style=("upper_camel",))), ["logged"], "decorators")
    Assertion.eq(names(scan("function card() { return 1; }\n", "component", "view.ts", style=("upper_camel",))), [], "no component in .ts")
    unit: TypeScriptUnit = analyse("const f = () => <div />;", "a.tsx")
    Assertion.eq(returns_jsx(unit.nodes("arrow_function")[0]), True, "concise JSX")


def JT_affixes_patterns_names() -> None:
    """
        `forbid_prefix`, `forbid_suffix`, `forbid_pattern`, `forbid_names`, `allow_names`, `ascii_only`,
        `forbid_style` and `where.name`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A {\n  private _a = 1;\n  b_ = 2;\n}\ninterface IUser {}\ninterface UserInterface {}\ninterface IPAddress {}\nconst café = 1;\nfunction f(arguments: number, opt_x?: number) {}\n"
    Assertion.eq(names(scan(text, "property", forbid_prefix=("_",), forbid_suffix=("_",))), ["_a", "b_"], "affixes")
    Assertion.eq(names(scan(text, "interface", forbid_pattern=re.compile("^I[A-Z][a-z]"), forbid_suffix=("Interface",))), ["IUser", "UserInterface"], "pattern")
    Assertion.eq(names(scan(text, "parameter", forbid_names=("arguments",))), ["arguments"], "forbidden name")
    Assertion.eq(names(scan(text, "parameter", forbid_prefix=("opt_",))), ["opt_x"], "opt_")
    Assertion.eq(names(scan(text, ascii_only=True)), ["café"], "ascii")
    Assertion.eq(names(scan(text, "interface", style=("upper_camel",), allow_names=("IUser",), forbid_pattern=re.compile("^I"))), ["IPAddress"], "allow names")
    Assertion.eq(names(scan(text, "interface", forbid_pattern=re.compile("I"), name="User")), ["IUser", "UserInterface"], "where.name")
    local: str = "function f(): void {\n  const MAX_COUNT = 1;\n  const N = 2;\n  const {LIMIT} = Config;\n}\n"
    Assertion.eq(names(scan(local, "local_variable", forbid_style=("constant_case",))), ["MAX_COUNT", "LIMIT"], "forbid style")
    Assertion.eq(names(scan(local, "local_variable", forbid_style=("constant_case",), skip_aliases=True)), ["MAX_COUNT"], "skip aliases")


def JT_filters() -> None:
    """
        `scope`, `visibility`, `static`, `readonly`, `exported`, `optional` and `skip_quoted`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("export class A {\n  private p = 1;\n  static S = 2;\n  static readonly R = 3;\n  o?: number;\n  'quoted-name' = 4;\n}\n"
                 "function f(): void {\n  class B {\n    static T = 1;\n  }\n}\nclass C {}\n")
    Assertion.eq(names(scan(text, "property", visibility=("private",), forbid_pattern=re.compile("."))), ["p"], "visibility")
    Assertion.eq(names(scan(text, "property", static="true", readonly="false", forbid_pattern=re.compile("."))), ["S", "T"], "static")
    Assertion.eq(names(scan(text, "property", static="true", scope=("local",), forbid_pattern=re.compile("."))), ["T"], "scope")
    Assertion.eq(names(scan(text, "property", optional="true", forbid_pattern=re.compile("."))), ["o"], "optional")
    Assertion.eq(names(scan(text, "class", exported="false", forbid_pattern=re.compile("."))), ["B", "C"], "exported")
    Assertion.eq(names(scan(text, "property", style=("lower_camel",))), ["S", "R", "T"], "quoted skipped")
    Assertion.eq(names(scan(text, "property", style=("lower_camel",), skip_quoted=False)), ["S", "R", "quoted-name", "T"], "quoted checked")
    Assertion.eq(names(scan(text, "constant", style=("lower_camel",))), ["R"], "constant target")


def JT_overrides() -> None:
    """
        `skip_overrides`: `override`, names of a project base (index or same file), an external base, and members of
        object literals typed by their context.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("class Local {\n  Shared(): void {}\n}\nclass A extends Local {\n  Shared(): void {}\n  Own(): void {}\n}\n"
                 "class B extends Project {\n  FromBase(): void {}\n  Mine(): void {}\n}\nclass C extends External {\n  Any_Name(): void {}\n}\n"
                 "class D {\n  override Over(): void {}\n}\nconst typed: T = {Key: 1};\nconst plain = {Key: 1};\ncall({Arg: 1});\n")
    index: FakeIndex = FakeIndex({"Project": ({"name": "Project", "bases": [], "members": [{"name": "FromBase"}]},)})
    found: list[str] = names(scan(text, "method", style=("lower_camel",), index=index))
    Assertion.eq(found, ["Shared", "Own", "Mine"], "methods")
    Assertion.eq(names(scan(text, "property", style=("lower_camel",), index=index)), ["Key"], "object literals")
    Assertion.eq(len(scan(text, "method", style=("lower_camel",), index=index, skip_overrides=False)), 7, "not skipped")


def JT_capitals_and_short_names() -> None:
    """
        `max_consecutive_capitals` (CONSTANT_CASE exempt) and `short_name_max_scope_lines`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "function loadHTTPURL(userID: string): void {}\nconst MAX_HTTP = 1;\nclass IOError {}\n"
    Assertion.eq(names(scan(text, max_consecutive_capitals=2)), ["loadHTTPURL", "IOError"], "capitals")
    Assertion.eq(names(scan(text, max_consecutive_capitals=4)), ["loadHTTPURL"], "capitals 4")
    Assertion.eq(names(scan(text, max_consecutive_capitals=8)), [], "capitals 8")
    body: str = "\n".join(f"  step({number});" for number in range(10))
    short: str = f"function f(a: number): void {{\n  const n = a;\n{body}\n}}\nconst double = [1].map((x) => x * 2);\nfor (let i = 0; i < 2; i++) {{}}\n"
    Assertion.eq(names(scan(short, short_name_max_scope_lines=10)), ["f", "a", "n"], "short names")
    Assertion.eq(names(scan(short, short_name_max_scope_lines=20)), [], "longer limit")


def JT_underscores() -> None:
    """
        `underscore`: used `_` names, trailing `_`, unused trailing parameters, and test files (`skip_tests`).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("function f(_used: number, b: number, _c: number, _d: number): number {\n  const _e = 1;\n  return _used + b;\n}\n"
                 "const g = (_a: number, x: number) => x;\nabstract class A {\n  m(_x: number): void {}\n}\nclass B {\n  override m(_x: number): void {}\n  n(_y: number): void {}\n}\n"
                 "declare function h(_z: number): void;\nconst value_ = 1;\nconst _ = 2;\n")
    Assertion.eq(names(scan(text, underscore="unused_only")), ["_used"], "unused only")
    Assertion.eq(names(scan(text, underscore="forbid_trailing")), ["value_"], "trailing")
    Assertion.eq(names(scan(text, "parameter", underscore="trailing_unused")), ["_c", "_d", "_y"], "trailing unused")
    Assertion.eq(names(scan(text, underscore="unused_only", path="a.spec.ts")), [], "test file skipped")
    Assertion.eq(names(scan(text, underscore="unused_only", path="a.spec.ts", skip_tests=False)), ["_used"], "test file checked")
    tests: str = "function testX_whenY_doesZ(): void {}\nfunction bad_Name(): void {}\nconst some_value = 1;\n"
    Assertion.eq(names(scan(tests, "function", "a_test.ts", style=("lower_camel",))), ["bad_Name"], "test names")
    Assertion.eq(names(scan(tests, "module_variable", "a_test.ts", style=("lower_camel",))), ["some_value"], "test variables")
    Assertion.eq(names(scan(tests, "function", "a.ts", style=("lower_camel",))), ["testX_whenY_doesZ", "bad_Name"], "not a test file")
    Assertion.eq(names(scan(tests, "function", "unit/a.ts", {"test_files": ("unit/**",)}, style=("lower_camel",))), ["bad_Name"], "test_files setting")


def JT_aliases() -> None:
    """
        `alias_form`: an alias that changes the format of its source, a `let` alias never reassigned, a field alias
        without `readonly`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("class A {\n  static readonly OK = Src.OK;\n  static BAD = Src.BAD;\n}\nconst fooBar = Src.FOO_BAR;\nlet COUNT = Src.COUNT;\n"
                 "let moved = Src.moved;\nmoved = 2;\nconst other = Src.unrelated;\nconst call = make().call;\n")
    Assertion.eq(names(scan(text, "alias", alias_form=True)), ["BAD", "fooBar", "COUNT"], "aliases")
    Assertion.eq(names(scan(text, "alias")), [], "alias_form off")


def JT_error_tolerance() -> None:
    """
        The naming primitive runs on broken input and on the valid corpus without raising, with every check enabled.

        Returns
        ----------
        None
            Nothing.
    """
    broken: list[str] = ["class {", "function (", "const {a: } = ", "enum { A", "interface I extends {", "import * as from", "@ class", "let [a, , ...] ="]
    texts: list[tuple[str, str]] = [(text, "sample.ts") for text in broken] + [(content.decode("utf-8", "replace"), name) for name, content in corpus().items()]
    for text, path in texts:
        for underscore in ("ignore", "unused_only", "forbid_trailing", "trailing_unused"):
            found: list[tuple[int, int, str]] = scan(text, None, path, style=("lower_camel",), ascii_only=True, max_consecutive_capitals=2,
                                                     short_name_max_scope_lines=10, underscore=underscore, alias_form=True)
            Assertion.eq(isinstance(found, list), True, f"{path}: {underscore}")


def renames(text: str, target: str | None = None, path: str = "sample.ts", **parameters: Any) -> list[tuple[str, str]]:
    """
        (name, `rename` data) of every finding of `typescript:naming` on one text (plan 28, TS9).

        Parameters
        ----------
        text : str
            Content of the file.
        target : str | None
            `target` of the check (None: `any`).
        path : str
            Relative path.
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[str, str]]
            The names and the names a rename fix writes, in order.
    """
    primitive: TsNaming = TsNaming()
    unit: TypeScriptUnit = analyse(text, path)
    selection: Any = SimpleNamespace(target=target, name_matches=lambda value: True)
    context: ScanContext = ScanContext.build(primitive.bound(MappingProxyType(parameters)), selection, MappingProxyType({}), None)
    return [(item.name or "", item.data["rename"]) for item in primitive.scan(path, unit, context)]


def JT_rename_data() -> None:
    """
        Each finding carries in its data the name the `rename` fixer writes (TS9): the expected style through the
        shared converter, the name without a forbidden prefix or suffix, acronyms as words, `$` dropped but the
        observable suffix, the `I` marker of an interface dropped, `args` for `arguments`, the `_` dropped on a used
        binding; "" when no name is proposed.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export function f(side_length: number, MAX_SIZE: number, opt_x: number, value_: number, $el: number, a$b$: number): number {\n" \
                "  const loadHTTPURL = side_length + MAX_SIZE + opt_x + value_ + $el + a$b$;\n  return loadHTTPURL;\n}\n"
    Assertion.eq(renames(text, "parameter", style=("lower_camel", "constant_case")),
                 [("side_length", "sideLength"), ("opt_x", "optX"), ("$el", ""), ("a$b$", "aB$")], "style ('$el' keeps its affix: no new name)")
    Assertion.eq(renames(text, "parameter", forbid_style=("constant_case",)), [("MAX_SIZE", "maxSize")], "forbidden constant case")
    Assertion.eq(renames(text, "parameter", forbid_prefix=("opt_",)), [("opt_x", "x")], "prefix")
    Assertion.eq(renames(text, "parameter", underscore="forbid_trailing"), [("value_", "value")], "trailing underscore")
    Assertion.eq(renames(text, "parameter", forbid_pattern=re.compile(r"\$.")), [("$el", "el"), ("a$b$", "ab$")], "dollar")
    Assertion.eq(renames(text, "local_variable", max_consecutive_capitals=2), [("loadHTTPURL", "loadHttpUrl")], "acronyms")
    Assertion.eq(renames("export function f(): number {\n  const arguments = 1;\n  return arguments;\n}\n", "local_variable", forbid_names=("arguments",)),
                 [("arguments", "args")], "arguments")
    Assertion.eq(renames("export function f(_used: number): number {\n  return _used;\n}\n", "parameter", underscore="unused_only"), [("_used", "used")],
                 "used underscore")
    Assertion.eq(renames("export enum E {\n  darkBlue,\n}\n", "enum_member", style=("constant_case",)), [("darkBlue", "DARK_BLUE")], "constant case")
    Assertion.eq(renames("export function f<item>(x: item): item {\n  return x;\n}\n", "type_parameter", style=("single_upper_or_upper_camel",)),
                 [("item", "Item")], "type parameter")
    Assertion.eq(renames("export const x = 1;\n", "constant", forbid_names=("x",)), [("x", "")], "no name for another forbidden name")
    Assertion.eq(renames("export interface IUser {}\nexport interface UserInterface {}\n", "interface", forbid_pattern=re.compile(r"^I[A-Z][a-z]")),
                 [("IUser", "User")], "interface marker prefix")
    Assertion.eq(renames("export interface UserInterface {}\n", "interface", forbid_suffix=("Interface",)), [("UserInterface", "User")], "interface marker suffix")
    Assertion.eq(renames("export function f(x86_64: number): number {\n  return x86_64;\n}\n", "parameter", style=("lower_camel",)), [("x86_64", "")],
                 "not reversible")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.naming (plan 27, section 7.3): styles, entities, targets, components, affixes,
# patterns, filters, overrides, capitals, short names, underscores, aliases, test files and error tolerance.
JTT_TYPESCRIPT_UNITS_Primitives_Naming: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Naming.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Naming.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Naming))
