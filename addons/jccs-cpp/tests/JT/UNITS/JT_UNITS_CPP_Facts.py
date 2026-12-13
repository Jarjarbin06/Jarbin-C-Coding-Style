import dataclasses
import json

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.facts import CppFacts
from jccs_cpp.frontend import CppFrontend

from ..helpers import analyse, suite_exit_code


# A header with every kind of fact.
HEADER: str = (
    "#ifndef LIB_SHAPE_H_\n#define LIB_SHAPE_H_\n#include <vector>\n#include \"lib/base.h\"\n#define SQUARE(x) ((x) * (x))\n#define TMP 1\n"
    "#undef TMP\nnamespace lib {\ninline namespace v2 {\nclass Shape : public Base, private virtual Mixin {\npublic:\n  Shape();\n"
    "  virtual ~Shape() = default;\n  virtual double Area() const = 0;\n  static Shape* Make(int sides);\n  void Draw() override final {}\n"
    "  template <class T> void Visit(T t);\nprivate:\n  const int sides_ = 3;\n  static int count_;\n  Base& base_;\n};\n"
    "int Count();\ntemplate <class T> T Twice(T t) { return t + t; }\n}  // namespace v2\nnamespace {\nstatic int Helper() { return 1; }\n}\n}\n"
    "#endif  // LIB_SHAPE_H_\n"
)


def JT_class_facts() -> None:
    """
        Classes: qualified name, key, template flag, bases (access defaults by key), methods with their flags and roles,
        data members with static, const, reference, initialiser and access, in declaration order.

        Returns
        ----------
        None
            Nothing.
    """
    facts: CppFacts = CppFrontend().facts(analyse(HEADER, "lib/shape.h"))  # type: ignore[assignment]
    shape = facts.classes[0]
    Assertion.eq((shape["qualified_name"], shape["key"], shape["template"]), ("lib::v2::Shape", "class", False), "class")
    Assertion.eq(shape["bases"], [{"name": "Base", "access": "public", "virtual": False}, {"name": "Mixin", "access": "private", "virtual": True}], "bases")
    Assertion.eq([(method["name"], method["role"], method["virtual"], method["pure"], method["static"], method["override"], method["final"])
                  for method in shape["methods"]],
                 [("Shape", "constructor", False, False, False, False, False), ("~Shape", "destructor", True, False, False, False, False),
                  ("Area", "method", True, True, False, False, False), ("Make", "method", False, False, True, False, False),
                  ("Draw", "method", False, False, False, True, True), ("Visit", "method", False, False, False, False, False)], "methods")
    Assertion.eq(shape["methods"][5]["template"], True, "member template")
    Assertion.eq([(member["name"], member["static"], member["const"], member["reference"], member["initializer"], member["access"])
                  for member in shape["data_members"]],
                 [("sides_", False, True, False, True, "private"), ("count_", True, False, False, False, "private"),
                  ("base_", False, False, True, False, "private")], "data members")


def JT_file_facts() -> None:
    """
        Functions outside classes, namespaces, includes, macros (with `#undef`), the include guard and the names.

        Returns
        ----------
        None
            Nothing.
    """
    facts: CppFacts = CppFrontend().facts(analyse(HEADER, "lib/shape.h"))  # type: ignore[assignment]
    Assertion.eq([(item["qualified_name"], item["defined"], item["template"], item["static"]) for item in facts.functions],
                 [("lib::v2::Count", False, False, False), ("lib::v2::Twice", True, True, False), ("lib::Helper", True, False, True)], "functions")
    Assertion.eq(facts.namespaces, [{"name": "lib", "unnamed": False, "inline": False}, {"name": "lib::v2", "unnamed": False, "inline": True},
                                    {"name": "lib::", "unnamed": True, "inline": False}], "namespaces")
    Assertion.eq(facts.includes, [{"target": "vector", "angled": True, "order": 0}, {"target": "lib/base.h", "angled": False, "order": 1}], "includes")
    Assertion.eq(facts.macros, [{"name": "LIB_SHAPE_H_", "function_like": False, "undef": False}, {"name": "SQUARE", "function_like": True, "undef": False},
                                {"name": "TMP", "function_like": False, "undef": True}], "macros")
    Assertion.eq(facts.guard, {"style": "guard", "macro": "LIB_SHAPE_H_"}, "guard")
    Assertion.eq(CppFrontend().facts(analyse("#pragma once\nint x;\n", "a.hpp")).guard, {"style": "pragma_once", "macro": ""}, "pragma once")  # type: ignore[union-attr]
    Assertion.eq(CppFrontend().facts(analyse("#ifndef A\n#define A\n#endif\nint after;\n", "a.hpp")).guard["style"], "none", "code after #endif")  # type: ignore[union-attr]
    Assertion("Shape" in facts.names["types"] and "Twice" in facts.names["templates"], "names")


def JT_facts_round_trip() -> None:
    """
        Facts survive JSON, hold no position, and give the names a file defines and uses.

        Returns
        ----------
        None
            Nothing.
    """
    facts: CppFacts = CppFrontend().facts(analyse(HEADER, "lib/shape.h"))  # type: ignore[assignment]
    data = facts.to_dict()
    Assertion.eq(CppFacts.from_dict(json.loads(json.dumps(data))), facts, "round trip")
    Assertion(not any(word in json.dumps(data) for word in ("\"line\"", "\"column\"", "\"offset\"")), "no positions")
    Assertion(facts.names_defined() >= {"lib::v2::Shape", "Shape", "lib::v2::Twice", "SQUARE"}, "names defined")
    Assertion(facts.names_used() >= {"Base", "Mixin", "vector", "lib/base.h"}, "names used")
    Assertion.eq(CppFrontend().facts(object()), None, "foreign unit")
    Assertion(facts.references is not None and {"Shape", "SQUARE", "lib"} <= set(facts.references), "identifier spellings")
    Assertion.eq(facts.references, sorted(facts.references or ()), "spellings sorted")
    Assertion.eq(CppFacts.from_dict({}).references, None, "older facts: spellings unknown")
    Assertion.eq(dataclasses.replace(facts, references=[]).digest(), facts.digest(), "spellings out of the digest")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.facts: the per-file facts of plan 24 section 5.7.
JTT_CPP_UNITS_Facts: JarTest = JarTest()
JTT_CPP_UNITS_Facts.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Facts.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Facts))
