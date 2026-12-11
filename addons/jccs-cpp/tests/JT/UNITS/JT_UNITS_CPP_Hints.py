from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.hints import FileNames, collect_names
from jccs_cpp.lexer import tokenize

from ..helpers import kinds, source, suite_exit_code


def JT_type_names() -> None:
    """
        Names after `class`, `struct`, `union`, `enum` (also `enum class`, after attributes and export macros, the
        last component of a qualified name), `using X =`, `typedef` (pointer names included) are types.

        Returns
        ----------
        None
            Nothing.
    """
    names: FileNames = collect_names(tokenize(
        "class A; struct [[nodiscard]] B {}; union C; enum class D : int; enum E {}; class API_EXPORT F {};\n"
        "using G = int; typedef struct { int x; } H, *PH; typedef void (*Fn)(int count); template class std::vector<int>;\n"
    ))
    Assertion.eq(names.types, {"A", "B", "C", "D", "E", "F", "G", "H", "PH", "Fn", "vector"}, "types")


def JT_template_names() -> None:
    """
        Class, alias, variable and function templates and concepts are template names; type template parameters are
        types, `size_t N` is not.

        Returns
        ----------
        None
            Nothing.
    """
    names: FileNames = collect_names(tokenize(
        "template <typename T, std::size_t N> class Array {};\ntemplate <class K> using Map = std::map<K, int>;\n"
        "template <class T> constexpr bool is_big_v = sizeof(T) > 8;\ntemplate <typename... Ts> auto make(Ts... ts) -> int;\n"
        "template <class T> concept Small = sizeof(T) < 4;\ntemplate <Small S> void use(S s);\n"
    ))
    Assertion.eq(names.templates, {"Array", "Map", "is_big_v", "make", "Small", "use"}, "templates")
    Assertion(names.types >= {"T", "K", "Ts", "S", "Array", "Map"} and "N" not in names.types, "template parameters")


def JT_project_hints() -> None:
    """
        The `hints` hook gathers the names of every file (with the standard) and `analyse` uses them: a type of another
        file makes `Other * p;` a declaration and `Tpl<int> x;` a template id; cached names are reused.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: CppFrontend = CppFrontend()
    header: SourceFile = source("struct Other {};\ntemplate <class T> struct Tpl {};\n", "other.hpp")
    main: SourceFile = source("void f() { Other * p; Tpl<int> x; }\n", "main.cpp")
    hints = frontend.hints((header, main), {})
    Assertion.eq((hints["types"] >= {"Other", "Tpl"}, "Tpl" in hints["templates"], hints["standard"]), (True, True, 20), "hints")
    unit = frontend.analyse(main, hints)
    Assertion.eq([node.fields["name"] for node in kinds(unit, "variable_declaration")], ["p", "x"], "declarations")
    cached = frontend.hints((main,), {"main.cpp": {"types": ["Cached"], "templates": []}})
    Assertion.eq(cached["types"], frozenset({"Cached"}), "cached names")
    Assertion.eq(frontend.with_settings({"standard": "14"}).hints((main,), {})["standard"], 14, "standard from settings")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.hints and the hints hook (plan 24, section 5.6).
JTT_CPP_UNITS_Hints: JarTest = JarTest()
JTT_CPP_UNITS_Hints.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Hints.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Hints))
