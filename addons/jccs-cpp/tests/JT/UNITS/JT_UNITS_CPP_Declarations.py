import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_api.testing import CheckResult, run_check
from jccs_cpp.addon import ADDON
from jccs_cpp.errors import CppArgumentError
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.primitives.declarations import (CppDeclarators, CppGlobalVariables, CppHeaderContent, CppInitialization, CppNaming,
                                              CppParameterPassing, CppShadowing, CppTemplateConstraints, CppUsingDirective, Entity,
                                              ScanContext, collect_entities, style_matches)
from jccs_cpp.unit import CppUnit

from ..helpers import analyse, source, suite_exit_code


def scan(primitive: Any, text: str, path: str = "a.cpp", target: str | None = None, settings: Mapping[str, Any] | None = None,
         root: str = "proj", standard: int | None = None, **parameters: Any) -> list[tuple[int, int, str]]:
    """
        Scan one text with a primitive of the declarations family, its parameter defaults overridden by keywords.

        Parameters
        ----------
        primitive : Any
            The primitive.
        text : str
            Content of the file.
        path : str
            Relative path (`*.cpp` is a source, any other one a header).
        target : str | None
            `target` of the check (None: the default).
        settings : Mapping[str, Any] | None
            `[addon:cpp]` values.
        root : str
            Name of the project root directory.
        standard : int | None
            Standard the file is analysed with (None: the default).
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[int, int, str]]
            (line, column, name) of every finding, in order.
    """
    unit: CppUnit = analyse(text, path, standard)
    selection: Any = SimpleNamespace(target=target, name=None, storage_matches=lambda storage: True)
    context: ScanContext = ScanContext(MappingProxyType(parameters), selection, MappingProxyType(dict(settings or {})), root)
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


class MemoryView:
    """
        Read-only project view over one file held in memory (the `ProjectView` of `jccs_api.primitives`).

        Attributes
        ----------
        file : SourceFile
            The file.
        cpp_unit : CppUnit
            Its unit.
        addon_settings : Mapping[str, Any]
            `[addon:cpp]` values.
        root : Path
            Project root.
    """

    def __init__(self, text: str, path: str, settings: Mapping[str, Any]) -> None:
        """
            Analyse the file.

            Parameters
            ----------
            text : str
                Content.
            path : str
                Relative path.
            settings : Mapping[str, Any]
                `[addon:cpp]` values.

            Returns
            ----------
            None
                Nothing.
        """
        frontend: CppFrontend = CppFrontend()
        self.file: SourceFile = source(text, path)
        self.cpp_unit: CppUnit = frontend.analyse(self.file, frontend.hints((self.file,), {}))
        self.addon_settings: Mapping[str, Any] = settings
        self.root: Path = Path("/work/demo-lib")

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project.

            Parameters
            ----------
            language : str | None
                Ignored.
            kinds : Iterable[str]
                Ignored.

            Returns
            ----------
            tuple[SourceFile, ...]
                The file.
        """
        return (self.file,)

    def unit(self, path: str) -> CppUnit | None:
        """
            Unit of a file.

            Parameters
            ----------
            path : str
                Relative path.

            Returns
            ----------
            CppUnit | None
                The unit, or None for another path.
        """
        return self.cpp_unit if path == self.file.path else None

    def index(self, language: str) -> None:
        """
            Cross-file index (none).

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
            `[addon:<name>]` values.

            Parameters
            ----------
            addon : str
                Addon name.

            Returns
            ----------
            Mapping[str, Any]
                The values of `cpp`, else empty.
        """
        return self.addon_settings if addon == "cpp" else {}


# A file that declares one name of every entity kind.
ENTITIES: str = (
    "#define LIMIT 4\n"
    "namespace app::core {\n"
    "int counter = 0;\n"
    "constexpr int kMax = 3;\n"
    "class Widget {\n"
    "public:\n"
    "    int size() const;\n"
    "    void Resize(int new_size) override;\n"
    "private:\n"
    "    int size_ = 0;\n"
    "    static const int kCap = 9;\n"
    "};\n"
    "enum class Color { red };\n"
    "template <typename T, int N> struct Box {};\n"
    "template <typename T> concept Small = sizeof(T) < 4;\n"
    "using Count = int;\n"
    "typedef int Size;\n"
    "int Widget::size() const { const int local = 1; return local; }\n"
    "}\n"
)


def JT_style_matches() -> None:
    """
        Each style accepts its own spelling only; `upper_camel` refuses ALL_CAPS words but accepts one-letter names,
        `upper_snake` accepts leading underscores, `any` accepts everything.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, str, bool]] = [
        ("max_size", "snake_case", True), ("maxSize", "snake_case", False), ("max__size", "snake_case", False), ("size_", "snake_case", False),
        ("MaxSize", "upper_camel", True), ("T", "upper_camel", True), ("HTTP", "upper_camel", False), ("Max_size", "upper_camel", False),
        ("maxSize", "lower_camel", True), ("Max_size", "capitalized", True), ("MaxSize", "capitalized", True),
        ("MAX_SIZE", "upper_snake", True), ("_GNU_SOURCE", "upper_snake", True), ("Max", "upper_snake", False),
        ("kMaxSize", "k_camel", True), ("kmax", "k_camel", False), ("whatever_Name", "any", True),
    ]
    for name, style, expected in cases:
        Assertion.eq(style_matches(name, style), expected, f"{name} as {style}")


def JT_collect_entities() -> None:
    """
        Every declared name becomes one entity with its kind and its attributes: constants are const objects of static
        storage, a const local is a variable, an overriding method and a qualified definition are skipped, nested
        namespaces give one entity per component.

        Returns
        ----------
        None
            Nothing.
    """
    entities: list[Entity] = collect_entities(analyse(ENTITIES))
    table: dict[str, str] = {entity.name: entity.target for entity in entities}
    Assertion.eq(table, {
        "LIMIT": "macro", "app": "namespace", "core": "namespace", "counter": "variable", "kMax": "constant", "Widget": "type",
        "size": "method", "new_size": "parameter", "size_": "data_member", "kCap": "constant", "Color": "type", "red": "enumerator",
        "T": "template_parameter", "N": "template_parameter", "Box": "type", "Small": "concept", "Count": "type", "Size": "type",
        "local": "variable",
    }, "targets")
    by_name: dict[str, Entity] = {entity.name: entity for entity in entities}
    Assertion.eq((by_name["size_"].key, by_name["size_"].access, by_name["size"].access), ("class", "private", "public"), "member attributes")
    Assertion.eq((by_name["kCap"].const, by_name["kCap"].static_storage, by_name["local"].const, by_name["local"].static_storage),
                 (True, True, True, False), "constness and storage")
    Assertion.eq((by_name["N"].parameter_kind, by_name["Count"].key, by_name["Size"].key, by_name["Color"].key), ("non_type", "alias", "typedef", "enum"), "kinds")
    Assertion.eq((by_name["Widget"].token.line, by_name["Widget"].token.column), (5, 7), "name token")


def JT_naming_styles() -> None:
    """
        A required style is checked on the names of the target only; several styles accept any of them; the default
        target `any` covers every name but macros; the message data name the kind and the expected style.

        Returns
        ----------
        None
            Nothing.
    """
    naming: CppNaming = CppNaming()
    text: str = "#define max_v 1\nint TotalCount = 0;\nclass my_widget {};\nvoid DoIt(int someValue);\n"
    Assertion.eq(scan(naming, text, target="variable", style=("snake_case",)), [(2, 5, "TotalCount")], "variables")
    Assertion.eq(scan(naming, text, target="type", style=("upper_camel",)), [(3, 7, "my_widget")], "types")
    Assertion.eq(names(scan(naming, text, style=("snake_case",))), ["TotalCount", "DoIt", "someValue"], "any target, macros excluded")
    Assertion.eq(scan(naming, text, target="parameter", style=("snake_case", "lower_camel")), [], "any of several styles")
    unit: CppUnit = analyse(text)
    context: ScanContext = ScanContext(MappingProxyType({"style": ("snake_case",)}), SimpleNamespace(target="variable", name=None, storage_matches=lambda storage: True))
    data: Mapping[str, Any] = next(iter(naming.scan("a.cpp", unit, context))).data
    Assertion.eq((data["class"], data["expected"], data["problem"]), ("variable", "snake_case", "is not snake_case"), "message data")


def JT_naming_forbidden() -> None:
    """
        `forbid_style = upper_snake` reports ALL_CAPS names of two letters or more (not `T`), `forbid_names` is
        case-sensitive, `forbid_pattern` searches the name, `forbid_confusable` reports the second of two names that
        differ only by 1/l/I or 0/O in one scope (not in two scopes).

        Returns
        ----------
        None
            Nothing.
    """
    naming: CppNaming = CppNaming()
    caps: str = "template <typename T> struct Box {};\nenum class Kind { NONE, Some };\nconstexpr int MAX = 2;\n"
    Assertion.eq(names(scan(naming, caps, forbid_style=("upper_snake",))), ["NONE", "MAX"], "ALL_CAPS")
    Assertion.eq(names(scan(naming, "int l = 0; int L = 1; int i = 2;\n", forbid_names=("l", "O", "I"))), ["l"], "forbidden names")
    hungarian: re.Pattern[str] = re.compile(r"^(?:sz|i|b)[A-Z]")
    Assertion.eq(names(scan(naming, "int iCount = 0; bool isValid = true; char* szName = nullptr;\n", forbid_pattern=hungarian)), ["iCount", "szName"], "pattern")
    confusable: str = "void f() { int value0 = 1; int valueO = 2; }\nvoid g() { int item1 = 1; }\nvoid h() { int iteml = 1; }\n"
    Assertion.eq(scan(naming, confusable, forbid_confusable=True), [(1, 32, "valueO")], "confusable in one scope")


def JT_naming_affixes() -> None:
    """
        A required suffix is stripped before the style is checked, an optional one may be absent; `{PROJECT}` in a
        prefix is `project_name` (else the root name) in upper case, and is not checked without any name; an unknown
        placeholder and a prefix with `style = any` are refused (`cpp:E0002`).

        Returns
        ----------
        None
            Nothing.
    """
    naming: CppNaming = CppNaming()
    members: str = "class A {\n    int count_ = 0;\n    int total = 0;\n    int maxSize_ = 0;\n};\n"
    Assertion.eq(names(scan(naming, members, target="data_member", style=("snake_case",), suffix="_")), ["total", "maxSize_"], "required suffix")
    Assertion.eq(names(scan(naming, members, target="data_member", style=("snake_case",), suffix="_", suffix_required=False)), ["maxSize_"], "optional suffix")
    macros: str = "#define DEMO_LIB_MAX 1\n#define OTHER_MAX 2\n#define DEMO_LIB_min 3\n"
    Assertion.eq(names(scan(naming, macros, target="macro", style=("upper_snake",), prefix="{PROJECT}_", root="demo-lib")), ["OTHER_MAX", "DEMO_LIB_min"], "root name")
    Assertion.eq(names(scan(naming, macros, target="macro", style=("upper_snake",), prefix="{PROJECT}_", settings={"project_name": "other"})), ["DEMO_LIB_MAX", "DEMO_LIB_min"], "project_name")
    Assertion.eq(names(scan(naming, macros, target="macro", style=("upper_snake",), prefix="{PROJECT}_", root="")), ["DEMO_LIB_min"], "no project name")
    refused: list[str] = []
    for parameters in ({"prefix": "{NAME}_", "style": ("upper_snake",)}, {"prefix": "X_", "style": ("any",)}):
        try:
            naming.validate(parameters, None)
        except ValueError:
            refused.append("validate")
        try:
            scan(naming, macros, target="macro", **parameters)
        except CppArgumentError as error:
            refused.append(error.code)
    Assertion.eq(refused, ["validate", "cpp:E0002", "validate", "cpp:E0002"], "refused affixes")


def JT_naming_filters() -> None:
    """
        `key`, `access`, `constness`, `storage_duration`, `parameter_kind` and `allow_names` narrow the names checked;
        `allow_accessors` accepts `count()` and `set_count()` for a member `count_`, not another snake_case method.

        Returns
        ----------
        None
            Nothing.
    """
    naming: CppNaming = CppNaming()
    text: str = ("class C { public: int Pub = 0; private: int Priv = 0; };\nstruct S { int Field = 0; };\n"
                 "const int Fixed = 1;\nint main() { const int Local = 2; int Moving = 3; return 0; }\ntemplate <typename Type, int Count> struct B {};\n")
    Assertion.eq(names(scan(naming, text, target="data_member", key=("struct",), style=("snake_case",))), ["Field"], "key")
    Assertion.eq(names(scan(naming, text, target="data_member", access=("private",), style=("snake_case",))), ["Priv"], "access")
    Assertion.eq(names(scan(naming, text, target="variable", constness="const", style=("snake_case",))), ["Local"], "constness")
    Assertion.eq(names(scan(naming, text, target="constant", storage_duration="static", style=("snake_case",))), ["Fixed"], "storage duration")
    Assertion.eq(names(scan(naming, text, target="template_parameter", parameter_kind=("non_type",), style=("snake_case",))), ["Count"], "parameter kind")
    Assertion.eq(names(scan(naming, text, target="variable", style=("snake_case",))), ["Local", "Moving"], "without allowed names")
    Assertion.eq(names(scan(naming, text, target="variable", style=("snake_case",), allow_names=("Local",))), ["Moving"], "allowed names")
    accessors: str = ("class T {\npublic:\n    int count() const;\n    void set_count(int v);\n    void reset_all();\nprivate:\n    int count_ = 0;\n};\n")
    Assertion.eq(names(scan(naming, accessors, target="method", style=("upper_camel",), allow_accessors=True)), ["reset_all"], "accessors")
    Assertion.eq(names(scan(naming, accessors, target="method", style=("upper_camel",))), ["count", "set_count", "reset_all"], "no accessor exception")


def JT_declarators_names() -> None:
    """
        `max_names` reports the first name over the limit (a structured binding counts as one name);
        `forbid_pointer_in_multi` reports a pointer or a reference among several names; a check with no aspect on is
        refused.

        Returns
        ----------
        None
            Nothing.
    """
    declarators: CppDeclarators = CppDeclarators()
    text: str = "struct P { int x, y; };\nvoid f() { int* p, q = 2; auto [a, b] = P{}; int one = 1; int m, n; }\n"
    Assertion.eq(scan(declarators, text, max_names=1), [(1, 19, "y"), (2, 20, "q"), (2, 66, "n")], "max names")
    Assertion.eq(scan(declarators, text, max_names=2), [], "limit of two")
    Assertion.eq(scan(declarators, text, forbid_pointer_in_multi=True), [(2, 17, "p")], "pointer among names")
    try:
        declarators.validate({"max_names": 0, "void_parameter": "ignore"}, None)
        refused: bool = False
    except ValueError:
        refused = True
    Assertion(refused, "no aspect")


def JT_declarators_void_and_const() -> None:
    """
        `void_parameter = forbid` reports the `void` of `f(void)`; `const_position = west` reports `const` after the type
        in variables, parameters, return types and aliases, but not the `const` of a pointer nor one inside template
        arguments.

        Returns
        ----------
        None
            Nothing.
    """
    declarators: CppDeclarators = CppDeclarators()
    Assertion.eq(scan(declarators, "int f(void);\nint g();\nint h(void) { return 0; }\n", void_parameter="forbid"), [(1, 7, "f"), (3, 7, "h")], "void")
    east: str = ("int const a = 1;\nconst int b = 2;\nint* const c = nullptr;\nstd::vector<const int*> d;\nvoid e(char const* text);\n"
                 "std::string const& name();\nusing Ref = int const&;\nauto const& g = a;\n")
    Assertion.eq([(line, column) for line, column, _ in scan(declarators, east, const_position="west")], [(1, 5), (5, 13), (6, 13), (7, 17), (8, 6)], "east const")


def JT_declarators_other_aspects() -> None:
    """
        `empty_parens_declaration` reports `T x();` in a block only; `trailing_return = only_when_needed` reports a
        trailing type without `decltype` on an unqualified function (not a lambda); `thread_local_constinit = require`
        reports namespace and class `thread_local` variables without `constinit`, `constexpr` or an accepted macro.

        Returns
        ----------
        None
            Nothing.
    """
    declarators: CppDeclarators = CppDeclarators()
    vexing: str = "struct W {};\nW make();\nvoid f() { W w(); W v{}; int n(int); }\n"
    Assertion.eq(scan(declarators, vexing, empty_parens_declaration="forbid"), [(3, 14, "w")], "vexing parse")
    trailing: str = ("auto a() -> int;\ntemplate <class T> auto b(T t) -> decltype(t + 1);\nauto C::d() -> Inner;\n"
                     "auto e = [](int x) -> int { return x; };\nint f();\n")
    Assertion.eq(scan(declarators, trailing, trailing_return="only_when_needed"), [(1, 6, "a")], "trailing return")
    local: str = ("thread_local int a = 0;\nconstinit thread_local int b = 0;\nABSL_CONST_INIT thread_local int c = 0;\n"
                  "struct S { static thread_local int d; };\nvoid f() { thread_local int e = 0; }\n")
    Assertion.eq(names(scan(declarators, local, thread_local_constinit="require", constinit_macros=("ABSL_CONST_INIT",))), ["a", "d"], "thread_local")


def JT_initialization() -> None:
    """
        Uninitialised locals of built-in, pointer and enumeration types are reported; class types, statics, range-for
        variables, structured bindings and globals are not, unless `builtin_only` is false (class types too).

        Returns
        ----------
        None
            Nothing.
    """
    initialization: CppInitialization = CppInitialization()
    text: str = ("enum Mode { on, off };\nint global;\nvoid f() {\n    int a;\n    unsigned long b = 0;\n    char* c;\n    Mode d;\n"
                 "    std::string e;\n    static int g;\n    for (int item : {1, 2}) {}\n    int h[4];\n}\n")
    Assertion.eq(names(scan(initialization, text)), ["a", "c", "d", "h"], "built-in types")
    Assertion.eq(names(scan(initialization, text, builtin_only=False)), ["a", "c", "d", "e", "h"], "every type")


def JT_shadowing() -> None:
    """
        `function` reports a local or a lambda parameter that hides a name of an enclosing scope (not one of a sibling
        scope, nor a variable declared later); `class` a local named like a data member (not a parameter); `global` a
        local or a data member named like a namespace-scope variable of the file.

        Returns
        ----------
        None
            Nothing.
    """
    shadowing: CppShadowing = CppShadowing()
    nested: str = ("int f(int count) {\n    { int count = 1; }\n    { int other = 2; }\n    { int other = 3; }\n"
                   "    auto g = [](int count) { return count; };\n    { int later = 4; }\n    int later = 5;\n    return later;\n}\n")
    Assertion.eq(scan(shadowing, nested), [(2, 11, "count"), (5, 21, "count")], "nested scopes")
    members: str = "struct S {\n    int value = 0;\n    void set(int value) { int other = value; }\n    void get() { int value = 1; }\n};\n"
    Assertion.eq(scan(shadowing, members, scopes=("class",)), [(4, 22, "value")], "members")
    Assertion.eq(scan(shadowing, members), [], "members not compared by default")
    globals_: str = "int limit = 1;\nstruct T { int limit = 2; };\nvoid f() { int limit = 3; }\n"
    Assertion.eq(scan(shadowing, globals_, scopes=("global",)), [(2, 16, "limit"), (3, 16, "limit")], "globals")


def JT_global_variables() -> None:
    """
        `mutable` reports non-const globals and globals that point or refer to non-const data (not extern
        declarations, not locals); `non_trivial` reports static objects of the listed types, pointers excepted.

        Returns
        ----------
        None
            Nothing.
    """
    globals_: CppGlobalVariables = CppGlobalVariables()
    text: str = ("int a = 0;\nconst int b = 1;\nconstexpr int c = 2;\nconst char* d = \"x\";\nconst char* const e = \"x\";\nint* const f = nullptr;\n"
                 "extern int g;\nnamespace n { static int h = 0; }\nvoid k() { int local = 0; }\nint& r = a;\n")
    Assertion.eq(names(scan(globals_, text)), ["a", "d", "f", "h", "r"], "mutable")
    statics: str = ("const std::string kName = \"x\";\nconst std::string* const kPointer = nullptr;\nstd::vector<int> values;\n"
                    "void f() { static std::map<int, int> cache; std::string local; }\nstruct S { static inline std::string label; static std::string name; };\n")
    Assertion.eq(names(scan(globals_, statics, aspect="non_trivial", non_trivial_types=frozenset({"std::string", "std::vector", "std::map"}))),
                 ["kName", "values", "cache", "label"], "non trivial")


def JT_using_directive() -> None:
    """
        `scope` selects file scope, namespace bodies, both, or every scope; `allow_namespaces` accepts a namespace and
        its nested namespaces.

        Returns
        ----------
        None
            Nothing.
    """
    directive: CppUsingDirective = CppUsingDirective()
    text: str = ("using namespace std;\nusing namespace lib;\nnamespace a { using namespace lib::detail; }\n"
                 "void f() { using namespace lib; }\nusing namespace std::literals;\n")
    Assertion.eq([line for line, _, _ in scan(directive, text)], [1, 2, 3, 4, 5], "any")
    Assertion.eq([line for line, _, _ in scan(directive, text, scope="global")], [1, 2, 5], "global")
    Assertion.eq([line for line, _, _ in scan(directive, text, scope="namespace")], [3], "namespace")
    Assertion.eq([line for line, _, _ in scan(directive, text, scope="nonlocal")], [1, 2, 3, 5], "nonlocal")
    Assertion.eq([line for line, _, _ in scan(directive, text, scope="global", allow_namespaces=("std::literals",))], [1, 2], "allowed")
    Assertion.eq([line for line, _, _ in scan(directive, text, allow_namespaces=("lib", "std"))], [], "nested allowed")


def JT_header_content() -> None:
    """
        Non-inline functions and object definitions at namespace scope are reported, out-of-class members and explicit
        specialisations included; inline, constexpr, const, templates, extern declarations and in-class members are
        accepted, unless their switch is off.

        Returns
        ----------
        None
            Nothing.
    """
    content: CppHeaderContent = CppHeaderContent()
    text: str = ("int counter = 0;\nextern int declared;\nconst int limit = 4;\nconstexpr int cap = 8;\ninline int one() { return 1; }\n"
                 "int two() { return 2; }\ntemplate <class T> T id(T t) { return t; }\ntemplate <> int id<int>(int t) { return t; }\n"
                 "struct S { int get() { return 0; } static int count; };\nint S::count = 0;\nvoid S2::run() {}\n")
    Assertion.eq(names(scan(content, text, "a.hpp")), ["counter", "two", "id<int>", "count", "S2::run"], "definitions")
    Assertion.eq(names(scan(content, text, "a.hpp", allow_inline=False, allow_const=False)), ["counter", "limit", "one", "two", "id<int>", "count", "S2::run"],
                 "switches off")


def JT_parameter_passing() -> None:
    """
        By-value parameters of expensive types are reported, not references, pointers, cheap types nor parameters the
        body moves (sinks); declarations without a body are not checked.

        Returns
        ----------
        None
            Nothing.
    """
    passing: CppParameterPassing = CppParameterPassing()
    text: str = ("int a(std::string s, const std::vector<int>& v, int n, std::map<int, int>* m) { return n; }\n"
                 "struct P { std::string name; void set(std::string value) { name = std::move(value); } };\n"
                 "int b(const std::string s);\nint c(string s) { return 0; }\n")
    Assertion.eq(names(scan(passing, text, expensive_types=frozenset({"std::string", "std::vector", "std::map"}))), ["s", "s"], "by value")


def JT_template_constraints() -> None:
    """
        `typename T` without a requires clause that names it is reported from C++20; constrained and non-type
        parameters and explicit specialisations are not; nothing is reported below `min_standard`.

        Returns
        ----------
        None
            Nothing.
    """
    constraints: CppTemplateConstraints = CppTemplateConstraints()
    text: str = ("template <typename T> T a(T t);\ntemplate <std::integral U> U b(U u);\ntemplate <typename V> requires Small<V> V c(V v);\n"
                 "template <class W, int N> struct D {};\ntemplate <> struct D<int, 1> {};\ntemplate <typename X> X e(X x) requires Small<X>;\n")
    Assertion.eq(scan(constraints, text), [(1, 20, "T"), (4, 17, "W")], "unconstrained")
    Assertion.eq(scan(constraints, text, settings={"standard": "17"}, min_standard=20), [], "below the standard")


def JT_run_through_view() -> None:
    """
        `run` reads the units and the `[addon:cpp]` settings through the project view: the root name gives `{PROJECT}`.

        Returns
        ----------
        None
            Nothing.
    """
    view: MemoryView = MemoryView("#define DEMO_LIB_OK 1\n#define WRONG 2\n", "a.cpp", {})
    naming: CppNaming = CppNaming()
    parameters: dict[str, Any] = {spec.name: spec.default for spec in naming.parameters}
    parameters.update(style=("upper_snake",), prefix="{PROJECT}_")
    selection: Any = SimpleNamespace(target="macro", name=None, storage_matches=lambda storage: True)
    run: Any = SimpleNamespace(files=view.files(), parameters=MappingProxyType(parameters), project=view, selection=selection, check=None, rule=None)
    Assertion.eq([(item.line, item.name) for item in naming.run(run)], [(2, "WRONG")], "run")


def JT_rulesets_end_to_end() -> None:
    """
        Through `jccs check`, the naming rules of both rulesets report the same file differently: `core` wants
        snake_case functions and UpperCamelCase types, `google` UpperCamelCase functions and kCamelCase constants.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"main.cpp": "constexpr int max_size = 4;\n\nint ComputeTotal() { return max_size; }\n"}
    core: CheckResult = run_check(files, "[rulesets]\ncpp = core\n", addons=(ADDON,), languages=("cpp",),
                                  only=("cpp:core/naming_and_layout/underscore_names", "cpp:core/naming_and_layout/capitalized_types"))
    Assertion.eq(core.codes, ("main.cpp:3:cpp:core/naming_and_layout/underscore_names",), "core")
    google: CheckResult = run_check(files, "[rulesets]\ncpp = google\n", addons=(ADDON,), languages=("cpp",),
                                    only=("cpp:google/naming/function_names", "cpp:google/naming/constant_names"))
    Assertion.eq(google.codes, ("main.cpp:1:cpp:google/naming/constant_names",), "google")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.primitives.declarations (plan 24, section 7.3).
JTT_CPP_UNITS_Declarations: JarTest = JarTest()
JTT_CPP_UNITS_Declarations.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Declarations.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Declarations))
