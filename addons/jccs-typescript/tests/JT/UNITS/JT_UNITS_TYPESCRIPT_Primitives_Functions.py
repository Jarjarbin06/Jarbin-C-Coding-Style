from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_api.primitives import Finding, Layer, Primitive
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.primitives.functions import FUNCTION_CHECKS, FUNCTION_SKIPS, Functions, dotted_name, global_root, unwrap
from jccs_typescript.scopes import scopes
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, kinds, source, suite_exit_code


class CodeView:
    """
        Read-only project view over TypeScript files held in memory (the `ProjectView` of `jccs_api.primitives`), with
        the module index of the frontend, so that the function, expression and control-flow primitives run without the
        JCCS engine.

        Attributes
        ----------
        sources : dict[str, SourceFile]
            Files by path.
        units : dict[str, TypeScriptUnit]
            Their units.
        module_index : Any
            Their module index.
        root : Path
            Project root.
    """

    def __init__(self, files: Mapping[str, str], root: str = "/work/proj") -> None:
        """
            Analyse the files with the TypeScript frontend and link their facts.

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
        facts: dict[str, Any] = {path: frontend.facts(unit) for path, unit in self.units.items()}
        self.module_index: Any = frontend.link(MappingProxyType(facts), MappingProxyType(self.sources))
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

    def index(self, language: str) -> Any:
        """
            Cross-file index.

            Parameters
            ----------
            language : str
                `typescript`.

            Returns
            ----------
            Any
                The module index (None for another language).
        """
        return self.module_index if language == "typescript" else None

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
                Empty.
        """
        return {}


def run_primitive(primitive: Primitive, files: Mapping[str, str] | str, **parameters: Any) -> list[Finding]:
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
    view: CodeView = CodeView(table)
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


# A file that holds one case of every check of typescript:functions.
SAMPLE: str = (
    "const f = function () { return 1; };\n"
    "const g = function named() { return this; };\n"
    "const h = function* () {};\n"
    "export const arrow = () => 1;\n"
    "const typed: () => number = () => 1;\n"
    "const set = (v: number) => x = v;\n"
    "class A { p = () => 1; static q = () => 2; m() { const s = this; const r = this.m; arr.map(this.m); this.m(); } }\n"
    "el.addEventListener('click', this.h.bind(this));\n"
    "function two(a: number, b: number) {}\n"
    "[1].map(two); ['1'].map(parseInt);\n"
    "function d(x = f()) { return arguments[0]; }\n"
    "f.apply(null, args);\n"
    "function t() { return this.x; }\n"
    "function u(this: A) { return this.x; }\n"
)


def JT_functions_declaration() -> None:
    """
        typescript:functions declares its kind, layer, language, parameters and their defaults (`check` defaults to
        `function_expressions`, `skip` to generators and `this` users).

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Functions = Functions()
    defaults: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    Assertion.eq(primitive.kind, "functions", "kind")
    Assertion.eq(primitive.layer, Layer.SYNTAX, "layer")
    Assertion.eq(tuple(primitive.languages), ("typescript",), "languages")
    Assertion.eq(defaults, {"check": ("function_expressions",), "skip": FUNCTION_SKIPS, "anonymous_only": False}, "defaults")
    Assertion.eq(len(FUNCTION_CHECKS), 13, "every check of the plan")


def JT_functions_expressions_and_declarations() -> None:
    """
        `function_expressions` skips generators and `this` (or `new.target`) users by default, reports them with `skip` empty, and only
        anonymous ones with `anonymous_only`; `prefer_declarations` reports module-level arrow and function constants
        without a type annotation.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Functions(), SAMPLE)), [(1, 11)], "defaults: generator and this user skipped")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, skip=())), [(1, 11), (2, 11), (3, 11)], "nothing skipped")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, skip=(), anonymous_only=True)), [(1, 11), (3, 11)], "anonymous only")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("prefer_declarations",))), [(1, 7), (3, 7), (4, 14), (6, 7)],
                 "named functions, the typed one exempt, the this user skipped")
    target: str = "const make = function () { return new.target; };\n"
    Assertion.eq(run_primitive(Functions(), target), [], "new.target has no arrow form: skipped with uses_this")
    nested: str = "function outer() {\n  const inner = () => 1;\n  return inner();\n}\n"
    Assertion.eq(run_primitive(Functions(), nested, check=("prefer_declarations",)), [], "nested functions are free")


def JT_functions_bodies_and_this() -> None:
    """
        `concise_body_value`, `this_rebinding`, `bind_this`, `this_usage`: the reported places, and the `this` uses
        that are allowed (methods, arrows in methods, a declared `this` parameter, a function given to `call`).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("concise_body_value",))), [(6, 28)], "assignment body")
    Assertion.eq(run_primitive(Functions(), "const f = (x: number) => void (y = x);\nconst g = () => h();\n", check=("concise_body_value",)), [],
                 "void and calls are not reported")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("this_rebinding",))), [(7, 56)], "const s = this")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("bind_this",))), [(8, 30)], "bind(this)")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("this_usage",))), [(2, 37), (8, 30), (8, 42), (13, 23)],
                 "this in plain functions and at the top level")
    rebinding: str = "const r = function () { return this.x; }.call(obj);\n"
    Assertion.eq(run_primitive(Functions(), rebinding, check=("this_usage",)), [], "a function given to call exists to rebind this")


def JT_functions_callbacks_and_methods() -> None:
    """
        `callback_references`, `arrow_properties`, `method_references`, `event_handler_bind`: the reported places and
        what is left alone (static arrow properties, method calls, a shadowed `parseInt`).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("callback_references",))), [(10, 9), (10, 25)], "two-parameter function and parseInt")
    shadowed: str = "function f(parseInt: (x: string) => number) { return ['1'].map(parseInt); }\n"
    Assertion.eq(run_primitive(Functions(), shadowed, check=("callback_references",)), [], "a parameter named parseInt is not reported")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("arrow_properties",))), [(7, 11)], "instance arrow property, static skipped")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("method_references",))), [(7, 76), (7, 92)], "method read without a call")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("event_handler_bind",))), [(8, 30)], "bind in addEventListener")


def JT_functions_parameters_arguments_apply() -> None:
    """
        `parameter_initializer_effects` (calls outside nested functions), `arguments_object` (a parameter named
        `arguments` is not the object) and `apply_calls` (two arguments).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("parameter_initializer_effects",))), [(11, 16)], "call in a default")
    lazy: str = "function f(cb = () => g(), n = 1, o = {}) { cb(); }\n"
    Assertion.eq(run_primitive(Functions(), lazy, check=("parameter_initializer_effects",)), [], "calls inside a default callback run later")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("arguments_object",))), [(11, 30)], "arguments object")
    Assertion.eq(places(run_primitive(Functions(), SAMPLE, check=("apply_calls",))), [(12, 1)], "apply with two arguments")
    Assertion.eq(run_primitive(Functions(), "f.apply(x);\n", check=("apply_calls",)), [], "one argument is not a spread candidate")


def JT_functions_errors_tolerated() -> None:
    """
        A file with error nodes is checked without raising, and every check runs on it.

        Returns
        ----------
        None
            Nothing.
    """
    broken: str = "const f = function ( { return this;\nclass { m( }\nfunction g(x = ) { arguments\n"
    found: list[Finding] = run_primitive(Functions(), broken, check=FUNCTION_CHECKS)
    Assertion(isinstance(found, list), "no exception on broken code")


def JT_functions_helpers() -> None:
    """
        `unwrap` removes parentheses and type wrappers; `dotted_name` reads identifier chains only; `global_root`
        drops a leading global object and refuses a shadowed root.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("((x as any))!;\nwindow.eval(a);\nfunction f(window: any) { window.eval(b); }\na?.b;\n")
    statements: list[Any] = kinds(unit, "expression_statement")
    Assertion.eq(unwrap(statements[0].fields["expression"]).kind, "identifier", "unwrapped")
    calls: list[Any] = kinds(unit, "call")
    model: Any = scopes(unit)
    Assertion.eq(dotted_name(calls[0].fields["callee"])[1], "window.eval", "dotted name")
    Assertion.eq(global_root(model, calls[0].fields["callee"]), "eval", "global object dropped")
    Assertion.eq(global_root(model, calls[1].fields["callee"]), "", "shadowed root refused")
    Assertion.eq(dotted_name(statements[-1].fields["expression"]), (None, ""), "optional chains are not dotted names")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.functions: typescript:functions and the helpers of the family (plan 27, section 7.5).
JTT_TYPESCRIPT_UNITS_Primitives_Functions: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Functions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Functions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Functions))
