from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentType, Finding, Primitive
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.primitives.type_rules import (ApiAnnotations, ArrayType, Assertions, CallbackTypes, Overloads, TypeParameters, Types,
                                                   overload_groups, type_key, type_parameter_uses)
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, kinds, source, suite_exit_code


class FakeView:
    """
        Read-only project view over TypeScript files held in memory (the `ProjectView` of `jccs_api.primitives`), so
        that a primitive runs without the JCCS engine.

        Attributes
        ----------
        sources : dict[str, SourceFile]
            Files by path.
        units : dict[str, TypeScriptUnit]
            Their units.
        root : Path
            Project root.
    """

    def __init__(self, files: Mapping[str, str], root: str = "/work/proj") -> None:
        """
            Analyse the files with the TypeScript frontend.

            Parameters
            ----------
            files : Mapping[str, str]
                Content by path.
            root : str
                Project root.

            Returns
            ----------
            None
                Nothing.
        """
        frontend: TypeScriptFrontend = TypeScriptFrontend()
        self.sources: dict[str, SourceFile] = {path: source(text, path) for path, text in files.items()}
        hints: Any = frontend.hints(tuple(self.sources.values()), {})
        self.units: dict[str, TypeScriptUnit] = {path: frontend.analyse(file, hints) for path, file in self.sources.items()}
        self.root: Path = Path(root)

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project.

            Parameters
            ----------
            language : str | None
                Ignored: every file is TypeScript.
            kinds : Iterable[str]
                Ignored.

            Returns
            ----------
            tuple[SourceFile, ...]
                The files, sorted by path.
        """
        return tuple(self.sources[path] for path in sorted(self.sources))

    def unit(self, path: str) -> TypeScriptUnit | None:
        """
            Unit of a file.

            Parameters
            ----------
            path : str
                Relative path.

            Returns
            ----------
            TypeScriptUnit | None
                The unit.
        """
        return self.units.get(path)

    def index(self, language: str) -> None:
        """
            Cross-file index (none: the primitives of this family read single files).

            Parameters
            ----------
            language : str
                Ignored.

            Returns
            ----------
            None
                Nothing.
        """
        return None

    def settings(self, addon: str) -> Mapping[str, Any]:
        """
            `[addon:<name>]` values (none).

            Parameters
            ----------
            addon : str
                Addon name.

            Returns
            ----------
            Mapping[str, Any]
                The values.
        """
        return {}


def findings(primitive: Primitive, files: Mapping[str, str] | str, **parameters: Any) -> list[Finding]:
    """
        Run a primitive on files held in memory, with the defaults of its parameters overridden by keywords.

        Parameters
        ----------
        primitive : Primitive
            The primitive.
        files : Mapping[str, str] | str
            Content by path, or one text (`a.ts`).
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[Finding]
            The findings, in order.
    """
    table: Mapping[str, str] = {"a.ts": files} if isinstance(files, str) else files
    view: FakeView = FakeView(table)
    bound: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    bound.update(parameters)
    run: Any = SimpleNamespace(files=view.files(), parameters=MappingProxyType(bound), project=view, selection=None, check=None, rule=None)
    return list(primitive.run(run))


def places(found: list[Finding]) -> list[tuple[int, int]]:
    """
        Lines and columns of findings.

        Parameters
        ----------
        found : list[Finding]
            The findings.

        Returns
        ----------
        list[tuple[int, int]]
            (line, column) pairs.
    """
    return [(item.line, item.column) for item in found]


def details(found: list[Finding]) -> list[str]:
    """
        Rendered details of findings.

        Parameters
        ----------
        found : list[Finding]
            The findings.

        Returns
        ----------
        list[str]
            Their `detail` data.
    """
    return [str(item.data.get("detail", "")) for item in found]


def JT_declarations() -> None:
    """
        Every primitive of section 7.6 is declared for `typescript` only, with its `check` choices and the defaults of
        the plan (the first choice is the default).

        Returns
        ----------
        None
            Nothing.
    """
    expected: dict[str, tuple[str, ...]] = {
        "types": ("inferrable_annotations", "redundant_type_arguments", "nullable_aliases", "type_literal_aliases", "index_key_names", "any",
                  "any_explanation", "empty_object_type", "wrapper_types", "function_type", "structural_classes"),
        "type_parameters": ("unused", "return_only", "used_once"),
        "assertions": ("angle_syntax", "double_through_any", "object_literal"),
        "api_annotations": ("exported_values", "return_types"),
        "overloads": ("callback_arity", "trailing_parameters", "single_position_union", "general_before_specific", "signature_count"),
        "callback_types": ("any_return", "optional_parameters"),
    }
    for primitive in (Types(), TypeParameters(), Assertions(), ApiAnnotations(), Overloads(), CallbackTypes()):
        spec: Any = next(item for item in primitive.parameters if item.name == "check")
        Assertion.eq((primitive.languages, spec.type, tuple(spec.choices), spec.default),
                     (("typescript",), ArgumentType.ENUM, expected[primitive.kind], expected[primitive.kind][0]), primitive.kind)
    defaults: dict[str, Any] = {spec.name: spec.default for primitive in (Types(), ArrayType(), TypeParameters(), Assertions(), ApiAnnotations(), Overloads())
                                for spec in primitive.parameters if spec.name != "check"}
    Assertion.eq(defaults, {"wrapper_names": ("Number", "String", "Boolean", "Symbol", "Object"), "any_allow_with_suppression": True, "simple": "brackets",
                            "complex": "generic", "readonly": "same", "respect_merging": True, "allow_as_const": True,
                            "literal_initializers_infer": True, "same_return_required": True, "object_type": "none"}, "defaults")


def JT_inferrable_annotations() -> None:
    """
        typescript:types inferrable_annotations: literal kinds (signed numbers, templates without substitution,
        regular expressions with an unshadowed RegExp), `new` of the annotated class; exported variables, wider
        annotations, templates with substitutions and destructuring are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("let a: string = 'x';\nexport const b: number = 1;\nfunction f(c: boolean = true, d: RegExp = /a/, e: number = -1) {}\n"
                 "const g: Foo = new Foo();\nlet h: string = `a${b}`;\nlet i: string = `b`;\nlet j: string | undefined = 'x';\n"
                 "const {k}: {k: number} = {k: 1};\nlet l: number = 'x';\n")
    Assertion.eq(places(findings(Types(), text)), [(1, 8), (3, 15), (3, 34), (3, 51), (4, 10), (6, 8)], "defaults")
    Assertion.eq(findings(Types(), "class RegExp {}\nlet r: RegExp = /a/;\n"), [], "shadowed RegExp")


def JT_redundant_type_arguments() -> None:
    """
        typescript:types redundant_type_arguments: type arguments repeated, or written on the annotation only; other
        classes and other type arguments are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("const a: Set<string> = new Set<string>();\nconst b: Map<string, number> = new Map();\nconst c: Set<string> = new Set<number>();\n"
                 "const d: ReadonlySet<string> = new Set<string>();\nconst e = new Set<string>();\n")
    found: list[Finding] = findings(Types(), text, check="redundant_type_arguments")
    Assertion.eq(places(found), [(1, 10), (2, 10)], "places")
    Assertion("repeats" in details(found)[0] and "new expression" in details(found)[1], "details")


def JT_aliases_and_keys() -> None:
    """
        typescript:types nullable_aliases (top-level union, parentheses and nested unions), type_literal_aliases and
        index_key_names.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("type A = string | null | (undefined | B);\ntype C = Array<string | null>;\ntype D = {a: 1};\ntype E<T> = {value: T};\n"
                 "type F = {a: 1} | null;\ninterface G { [key: string]: number; [userName: string]: number }\n")
    Assertion.eq(places(findings(Types(), text, check="nullable_aliases")), [(1, 19), (1, 27), (5, 19)], "nullable")
    Assertion.eq(places(findings(Types(), text, check="type_literal_aliases")), [(3, 1), (4, 1)], "type literals")
    Assertion.eq(places(findings(Types(), text, check="index_key_names")), [(6, 16)], "keys")


def JT_any() -> None:
    """
        typescript:types any: every `any` without the exemption; with it, an `any` introduced by a suppression comment
        (line above the statement, line above the `any`, same line) is accepted; any_explanation reports only the
        suppressed ones without an explaining comment or `--` reason. A JCCS directive exempts nothing in the rule (JCCS
        suppresses the finding itself) but still needs an explanation.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("let a: any;\n// eslint-disable-next-line no-any\nlet b: any;\n// The mock is partial.\n// tslint:disable-next-line:no-any\n"
                 "const c = {\n  x: 1 as any,\n};\nlet d: any; // eslint-disable-line -- legacy payload\n// any in a comment\nlet e = 'any';\n")
    Assertion.eq(places(findings(Types(), text, check="any")), [(1, 8)], "suppressions accepted")
    Assertion.eq(places(findings(Types(), text, check="any", any_allow_with_suppression=False)), [(1, 8), (3, 8), (7, 11), (9, 8)], "every any")
    Assertion.eq(places(findings(Types(), text, check="any_explanation")), [(3, 8)], "unexplained suppression")
    jccs: str = "// jccs: ignore-next[TSGOOGLE-T15]\nlet f: any;\nlet g: any; // jccs: ignore[TSGOOGLE-K20] -- not about any\n"
    Assertion.eq(places(findings(Types(), jccs, check="any")), [(2, 8), (3, 8)], "a JCCS directive exempted an any in the rule")
    Assertion.eq(places(findings(Types(), jccs, check="any_explanation")), [(2, 8)], "unexplained JCCS directive")


def JT_named_types() -> None:
    """
        typescript:types wrapper_types, function_type and empty_object_type: names count only when the file does not
        declare them as types (a value parameter named String does not shadow the type; an interface or an import
        does); `wrapper_names` narrows the set.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("let a: String;\nlet b: Object;\nlet c: Symbol;\nfunction f(String: number) { let x: String; }\ninterface Number {}\n"
                 "let n: Number;\nlet g: Function;\nlet h: {} = 1;\nconst i = {};\nlet j: ns.String;\n")
    Assertion.eq(places(findings(Types(), text, check="wrapper_types")), [(1, 8), (2, 8), (3, 8), (4, 37)], "every wrapper")
    Assertion.eq(places(findings(Types(), text, check="wrapper_types", wrapper_names=("String", "Boolean", "Number", "Object"))), [(1, 8), (2, 8), (4, 37)],
                 "Google names")
    Assertion.eq(places(findings(Types(), text, check="function_type")), [(7, 8)], "Function")
    Assertion.eq(findings(Types(), "import {Function} from './f';\nlet g: Function;\n", check="function_type"), [], "imported Function")
    Assertion.eq(places(findings(Types(), text, check="empty_object_type")), [(8, 8)], "empty object type")


def JT_structural_classes() -> None:
    """
        typescript:types structural_classes: an object literal typed by a class of the file; interfaces and `new`
        are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("class Foo { a = 1; }\nconst foo: Foo = {a: 1};\nconst bar: Foo = new Foo();\ninterface Bar { a: number }\n"
                 "const baz: Bar = ({a: 1});\nclass K { p: Foo = {a: 2}; }\n")
    Assertion.eq(places(findings(Types(), text, check="structural_classes")), [(2, 12), (6, 14)], "classes")


def JT_array_type() -> None:
    """
        typescript:array_type: the examples of the guide in both directions, readonly forms, the parameters, and a
        shadowed Array.

        Returns
        ----------
        None
            Nothing.
    """
    bad: str = ("let a: Array<string>;\nlet b: ReadonlyArray<string>;\nlet c: Array<ns.MyObj>;\nlet d: Array<string[]>;\nlet e: {n: number}[];\n"
                "let f: (string | number)[];\nlet g: readonly (string | number)[];\nlet h: X<Array<string>>;\nlet i: readonly string[][];\n"
                "let j: (readonly string[])[];\n")
    found: list[Finding] = findings(ArrayType(), bad)
    Assertion.eq([line for line, _ in places(found)], list(range(1, 11)), "every bad form")
    Assertion.eq(details(found)[5], "(string | number)[] is an array of a complex type: write Array<string | number>", "replacement")
    good: str = ("let a: string[];\nlet b: readonly string[];\nlet c: ns.MyObj[];\nlet d: string[][];\nlet e: Array<{n: number}>;\n"
                 "let f: Array<string | number>;\nlet g: ReadonlyArray<string | number>;\nlet h: X<string[]>;\nlet i: ReadonlyArray<string[]>;\n"
                 "let j: Array<readonly string[]>;\nlet k: Array<string, number>;\n")
    Assertion.eq(findings(ArrayType(), good), [], "every good form")
    Assertion.eq(findings(ArrayType(), "class Array<T> {}\nlet a: Array<string>;\n"), [], "shadowed Array")
    Assertion.eq(places(findings(ArrayType(), "let a: readonly (A | B)[];\nlet b: Array<string>;\n", readonly="ignore")), [(2, 8)], "readonly ignored")
    Assertion.eq(places(findings(ArrayType(), "let a: string[];\nlet b: Array<A | B>;\n", simple="generic", complex="brackets")), [(1, 8), (2, 8)],
                 "reversed forms")
    Assertion.eq(findings(ArrayType(), "let a: string[];\nlet b: (A | B)[];\n", simple="ignore", complex="ignore"), [], "both ignored")


def JT_type_parameters() -> None:
    """
        typescript:type_parameters: unused (merging respected or not), return_only (body uses ignored, other
        constraints count), used_once (signature only).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("export {};\nfunction a<T>(): void {}\nfunction b<T>(x: T): T { return x; }\nfunction c<T>(): T { return null as T; }\n"
                 "function d<Str extends string>(s: Str) {}\nclass K<T> { x: T; }\ninterface I<T> {}\ninterface I<T> { y: T }\ntype Box<T> = {};\n"
                 "function e<T, U extends T>(u: U): T { return u; }\ndeclare function f<T>(): T;\nconst g = <T,>(): T => null!;\n"
                 "declare global { interface Window<T> {} }\n")
    Assertion.eq(places(findings(TypeParameters(), text)), [(2, 12), (9, 10)], "unused")
    Assertion.eq(places(findings(TypeParameters(), text, respect_merging=False)), [(2, 12), (7, 13), (9, 10), (13, 35)], "merging ignored")
    Assertion.eq(places(findings(TypeParameters(), text, check="return_only")), [(4, 12), (11, 20), (12, 12)], "return only")
    Assertion.eq(places(findings(TypeParameters(), text, check="used_once")), [(4, 12), (5, 12), (10, 15), (11, 20), (12, 12)], "used once")
    Assertion.eq(places(findings(TypeParameters(), "interface Script<T> {}\n")), [], "global interface of a script file")
    Assertion.eq(places(findings(TypeParameters(), "function f<T>(): void {\n  {\n    type T = number;\n    let y: T;\n  }\n}\n")), [(1, 12)], "shadowed in the body")


def JT_assertions() -> None:
    """
        typescript:assertions: angle syntax, double assertions through `any` (parentheses and angle forms), object
        literals (`as const` accepted unless refused).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("const a = <Foo>x;\nconst b = x as any as Foo;\nconst c = (<any>x) as Foo;\nconst d = {a: 1} as Foo;\nconst e = {a: 1} as const;\n"
                 "const f = <Foo>{a: 1};\nconst g = x as unknown as Foo;\nconst h = ({a: 1}) as Foo;\n")
    Assertion.eq(places(findings(Assertions(), text)), [(1, 11), (3, 12), (6, 11)], "angle syntax")
    Assertion.eq(places(findings(Assertions(), text, check="double_through_any")), [(2, 16), (3, 13)], "double")
    Assertion.eq(places(findings(Assertions(), text, check="object_literal")), [(4, 11), (6, 11), (8, 11)], "object literals")
    Assertion.eq(places(findings(Assertions(), text, check="object_literal", allow_as_const=False)), [(4, 11), (5, 11), (6, 11), (8, 11)], "as const refused")
    Assertion.eq(findings(Assertions(), {"a.tsx": "const a = x as Foo;\nconst b = <div />;\n"}), [], "tsx")


def JT_api_annotations() -> None:
    """
        typescript:api_annotations: exported variables and non-private properties of exported classes without
        annotation (literals, functions and assertions accepted), exported functions that return a value; overload
        implementations and declaration files skipped.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("export const a = foo();\nexport const b = 1;\nexport const c = () => 1;\nexport const d = {x: 1} as const;\nconst e = bar();\n"
                 "export {e};\nexport class K { p = foo(); private q = foo(); #r = foo(); s: number = foo(); t = 2; }\nclass L { p = foo(); }\n"
                 "export function f() { return 1; }\nexport function g(): number { return 1; }\nexport function h() { const z = () => 2; }\n"
                 "function i() { return 1; }\nexport default function () { return 2; }\nexport function o(x: string): string;\n"
                 "export function o(x: any) { return x; }\nexport const p = function () { return 3; };\n")
    Assertion.eq(places(findings(ApiAnnotations(), text)), [(1, 14), (5, 7), (7, 18)], "values")
    Assertion.eq(places(findings(ApiAnnotations(), text, literal_initializers_infer=False)), [(1, 14), (2, 14), (5, 7), (7, 18), (7, 79)], "literals")
    Assertion.eq(places(findings(ApiAnnotations(), text, check="return_types")), [(3, 14), (9, 8), (13, 16), (16, 14)], "returns")
    Assertion.eq(findings(ApiAnnotations(), {"a.d.ts": "export declare const a: number;\n"}), [], "declaration file")


# Overload groups exercised by JT_overloads.
OVERLOADS: str = (
    "declare function a(cb: () => void): void;\ndeclare function a(cb: (data: any) => void): void;\n"
    "declare function b(x: unknown): unknown;\ndeclare function b(x: HTMLElement): number;\n"
    "declare function c(x: string): void;\ndeclare function c(x: string, y: number): void;\n"
    "declare function d(x: string): number;\ndeclare function d(x: number): number;\n"
    "function e(x: string): void;\nfunction e(x: any) {}\n"
    "interface I {\n  m(x: string): void;\n  m(x: number,): void;\n  (a: string): void;\n  (a: string, b?: number): void;\n}\n"
    "function f(...x: string[]): void;\nfunction f(...x: number[]): void;\nfunction f(...x: any[]) {}\n"
    "declare function g(x: string): string;\ndeclare function g(x: number): number;\n"
    "class C {\n  static s(x: string): void;\n  static s(x: number): void;\n  static s(x: any) {}\n  s(x: string): void {}\n}\n"
)


def JT_overloads() -> None:
    """
        typescript:overloads: each check on the groups above (rest parameters skipped, static and instance methods
        apart, call signatures grouped), and same_return_required.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(findings(Overloads(), OVERLOADS)), [(2, 1)], "callback arity")
    Assertion.eq(places(findings(Overloads(), OVERLOADS, check="trailing_parameters")), [(6, 1), (15, 3)], "trailing parameters")
    Assertion.eq(places(findings(Overloads(), OVERLOADS, check="single_position_union")), [(8, 1), (13, 3), (24, 3)], "single position")
    Assertion.eq(places(findings(Overloads(), OVERLOADS, check="single_position_union", same_return_required=False)),
                 [(4, 1), (8, 1), (13, 3), (21, 1), (24, 3)], "returns ignored")
    Assertion.eq(places(findings(Overloads(), OVERLOADS, check="general_before_specific")), [(3, 1)], "general first")
    Assertion.eq(places(findings(Overloads(), OVERLOADS, check="signature_count")), [(9, 1)], "single overload")
    unit: TypeScriptUnit = analyse(OVERLOADS)
    Assertion(overload_groups(unit) is overload_groups(unit), "groups built once per unit")
    Assertion.eq([len(group) for group in overload_groups(unit)], [2, 2, 2, 2, 2, 2, 2, 3, 2, 3], "groups")


def JT_callback_types() -> None:
    """
        typescript:callback_types: function types of parameters and properties (through parentheses and unions);
        return types are not callbacks.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("interface F { on(cb: (x?: number) => any): void; handler?: ((e: E) => any) | undefined; }\n"
                 "declare function k(): (x?: number) => any;\nclass C { p: (a?: string) => void; }\n")
    Assertion.eq(places(findings(CallbackTypes(), text)), [(1, 38), (1, 71)], "any returns")
    Assertion.eq(places(findings(CallbackTypes(), text, check="optional_parameters")), [(1, 23), (3, 15)], "optional parameters")


def JT_type_key() -> None:
    """
        Normalised type text: whitespace, parameter names, `;` separators and trailing commas do not count; order and
        optionality do.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("type A = [(data: any) => void, (x: any,) => void, {a: string; b: number}, {a: string, b: number,}, (x?: any) => void];\n")
    elements: list[Any] = list(kinds(unit, "tuple_type")[0].children)
    keys: list[str] = [type_key(unit, element) for element in elements]
    Assertion.eq((keys[0] == keys[1], keys[2] == keys[3], keys[0] == keys[4]), (True, True, False), "equalities")
    Assertion.eq(type_key(unit, None), "", "missing type")


def JT_error_tolerance() -> None:
    """
        Every primitive runs on broken code without raising, and still reports in the parsed parts.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "let a: String = ;\nfunction f<T>(): T {\n  return <any>(x as any as T;\n}\ntype N = string | null;\nclass K { m( }\n"
    every: list[tuple[Primitive, dict[str, Any]]] = [
        (Types(), {"check": check}) for check in ("inferrable_annotations", "redundant_type_arguments", "nullable_aliases", "type_literal_aliases",
                                                  "index_key_names", "any", "any_explanation", "empty_object_type", "wrapper_types",
                                                  "function_type", "structural_classes")
    ] + [(ArrayType(), {}), (CallbackTypes(), {}), (ApiAnnotations(), {}), (ApiAnnotations(), {"check": "return_types"})] + [
        (TypeParameters(), {"check": check}) for check in ("unused", "return_only", "used_once")
    ] + [(Assertions(), {"check": check}) for check in ("angle_syntax", "double_through_any", "object_literal")] + [
        (Overloads(), {"check": check}) for check in ("callback_arity", "trailing_parameters", "single_position_union", "general_before_specific",
                                                      "signature_count")
    ]
    for primitive, parameters in every:
        findings(primitive, text, **parameters)
    Assertion.eq(places(findings(Types(), text, check="nullable_aliases")), [(5, 19)], "parsed part still checked")
    Assertion(len(type_parameter_uses(analyse(text))) >= 1, "type parameters read")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.type_rules: the type primitives of plan 27, section 7.6.
JTT_TYPESCRIPT_UNITS_Primitives_Types: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Types.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Types.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Types))
