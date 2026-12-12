from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageIndex
from jccs_cpp.facts import resolve_include, transitive_includes
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.unit import CppUnit, project_memo

from ..helpers import source, suite_exit_code


# A small project: a header chain, an out-of-class definition, a derived class, an external include.
PROJECT: dict[str, str] = {
    "include/lib/base.hpp": "#pragma once\nnamespace lib { class Base { public: virtual ~Base(); }; }\n",
    "include/lib/shape.hpp": "#pragma once\n#include \"base.hpp\"\nnamespace lib { class Shape : public Base { public: void Draw(); }; }\n",
    "src/shape.cpp": "#include \"lib/shape.hpp\"\n#include <vector>\nnamespace lib { void Shape::Draw() {} }\n",
    "src/util/base.hpp": "#pragma once\n",
    "src/main.cpp": "#include \"util/base.hpp\"\n#include \"missing.hpp\"\nint main() {}\n",
}


def _index() -> tuple[CppFrontend, dict[str, SourceFile], LanguageIndex]:
    """
        Frontend, sources and index of PROJECT.

        Returns
        ----------
        tuple[CppFrontend, dict[str, SourceFile], LanguageIndex]
            The three.
    """
    frontend: CppFrontend = CppFrontend()
    sources: dict[str, SourceFile] = {path: source(text, path) for path, text in PROJECT.items()}
    hints = frontend.hints(tuple(sources.values()), {})
    facts: dict[str, Any] = {path: frontend.facts(frontend.analyse(file, hints)) for path, file in sources.items()}
    return frontend, sources, frontend.link(MappingProxyType(facts), MappingProxyType(sources))


def JT_include_resolution() -> None:
    """
        An include resolves relative to the including file, then to the unique project file whose path ends with it;
        several candidates or none: unresolved.

        Returns
        ----------
        None
            Nothing.
    """
    paths: frozenset[str] = frozenset(PROJECT)
    Assertion.eq(resolve_include("include/lib/shape.hpp", "base.hpp", paths), "include/lib/base.hpp", "relative")
    Assertion.eq(resolve_include("src/shape.cpp", "lib/shape.hpp", paths), "include/lib/shape.hpp", "unique suffix")
    Assertion.eq(resolve_include("other.cpp", "base.hpp", paths), None, "two candidates")
    Assertion.eq(resolve_include("src/main.cpp", "missing.hpp", paths), None, "external")


def JT_index_content() -> None:
    """
        The index holds classes by qualified and simple name, out-of-class members linked to their class, the include
        graph, files by stem and the fact digests; transitive includes follow the graph.

        Returns
        ----------
        None
            Nothing.
    """
    _, _, index = _index()
    data = index.data
    Assertion.eq(dict(data["classes"]), {"lib::Base": ("include/lib/base.hpp",), "lib::Shape": ("include/lib/shape.hpp",)}, "classes")
    Assertion.eq(data["classes_by_name"]["Shape"], ("lib::Shape",), "by simple name")
    Assertion.eq(data["members"]["Shape"], (("src/shape.cpp", "lib::Shape::Draw", "method"),), "out-of-class members")
    Assertion.eq(data["includes"]["src/shape.cpp"], ("include/lib/shape.hpp", None), "include graph")
    Assertion.eq(data["includes"]["src/main.cpp"], ("src/util/base.hpp", None), "relative first")
    Assertion.eq(data["files_by_stem"]["base"], ("include/lib/base.hpp", "src/util/base.hpp"), "stems")
    Assertion.eq(transitive_includes(index, "src/shape.cpp"), ["include/lib/shape.hpp", "include/lib/base.hpp"], "transitive")
    Assertion.eq(len(data["digests"]), len(PROJECT), "digests")


def JT_dependency_digest() -> None:
    """
        The dependency digest of a file changes with its transitively included headers, the files of its base classes
        and the files of the classes it defines members of (included or not), and is empty for a file that depends on
        nothing.

        Returns
        ----------
        None
            Nothing.
    """
    class Project:
        """
            Minimal project context: the files and their units.
        """

        def __init__(self, files: dict[str, str]) -> None:
            """
                Analyse the files.

                Parameters
                ----------
                files : dict[str, str]
                    Content by path.

                Returns
                ----------
                None
                    Nothing.
            """
            frontend: CppFrontend = CppFrontend()
            self.files: dict[str, SourceFile] = {path: source(text, path) for path, text in files.items()}
            hints = frontend.hints(tuple(self.files.values()), {})
            self.units: dict[str, Any] = {path: frontend.analyse(file, hints) for path, file in self.files.items()}
            self.languages = SimpleNamespace(frontend=lambda name: frontend if name == "cpp" else None)

        def language_unit(self, path: str) -> Any:
            """
                Unit of a file.

                Parameters
                ----------
                path : str
                    The path.

                Returns
                ----------
                Any
                    The unit.
            """
            return self.units.get(path)

        def files_of_language(self, language: str) -> tuple[SourceFile, ...]:
            """
                Files of a language.

                Parameters
                ----------
                language : str
                    The language.

                Returns
                ----------
                tuple[SourceFile, ...]
                    The files.
            """
            return tuple(file for file in self.files.values() if file.language == language)

    first: str = CppFrontend().dependency_digest("src/shape.cpp", Project(PROJECT))
    changed: dict[str, str] = {**PROJECT, "include/lib/base.hpp": "#pragma once\nnamespace lib { class Base { int added; }; }\n"}
    second: str = CppFrontend().dependency_digest("src/shape.cpp", Project(changed))
    Assertion(first != "" and first != second, "the digest follows the included headers")
    Assertion.eq(CppFrontend().dependency_digest("include/lib/base.hpp", Project(PROJECT)), "", "no dependency")
    unincluded: dict[str, str] = {
        **PROJECT,
        "src/circle.hpp": "#pragma once\nnamespace lib { class Circle : public Base {}; }\n",
        "src/draw.cpp": "namespace lib { void Shape::Draw() {} }\n",
    }
    edited: dict[str, str] = {**unincluded, "include/lib/base.hpp": changed["include/lib/base.hpp"],
                              "include/lib/shape.hpp": PROJECT["include/lib/shape.hpp"].replace("void Draw();", "void Draw(); void Fill();")}
    for path, reason in (("src/circle.hpp", "base class"), ("src/draw.cpp", "class of an out-of-class member")):
        before: str = CppFrontend().dependency_digest(path, Project(unincluded))
        after: str = CppFrontend().dependency_digest(path, Project(edited))
        Assertion(before != "" and before != after, f"the digest follows the file of the {reason}, not included")


def JT_unit_nodes_memoised() -> None:
    """
        `CppUnit.nodes` gives the nodes of the kinds asked in source order, the same as a walk of the tree, built once
        per unit and kinds (whatever their order), as a new list on every call.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: CppFrontend = CppFrontend()
    file: SourceFile = source(PROJECT["include/lib/shape.hpp"], "include/lib/shape.hpp")
    unit: CppUnit = frontend.analyse(file, frontend.hints((file,), {}))
    walked: list[Any] = [node for node in unit.tree.walk() if node.kind in ("class_definition", "namespace_definition")]
    first: list[Any] = unit.nodes("class_definition", "namespace_definition")
    Assertion(len(walked) == 2 and first == walked, "nodes of two kinds, in source order")
    Assertion(unit.nodes() == list(unit.tree.walk()), "every node without kinds")
    first.clear()
    Assertion(unit.nodes("namespace_definition", "class_definition") == walked, "a new list per call, kinds in any order")
    Assertion(set(unit.memo) == {"nodes:", "nodes:class_definition,namespace_definition"}, "one memo entry per kinds")


def JT_project_memo() -> None:
    """
        `project_memo` builds a model once per project (the context behind the view, or the view itself) and builds it
        again for another project.

        Returns
        ----------
        None
            Nothing.
    """
    calls: list[int] = []

    def build() -> int:
        """
            Count the builds.

            Returns
            ----------
            int
                The build number.
        """
        calls.append(len(calls))
        return len(calls)

    first: SimpleNamespace = SimpleNamespace(context=object())
    same: SimpleNamespace = SimpleNamespace(context=first.context)
    Assertion((project_memo(first, "model", build), project_memo(same, "model", build)) == (1, 1), "one build per project")
    Assertion(project_memo(first, "other", build) == 2, "one build per key")
    Assertion(project_memo(SimpleNamespace(context=object()), "model", build) == 3, "a new project builds again")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the cross-file index (link hook), include resolution and dependency digests (plan 24, section 5.7).
JTT_CPP_UNITS_Index: JarTest = JarTest()
JTT_CPP_UNITS_Index.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Index.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Index))
