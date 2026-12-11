from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageIndex
from jccs_api.primitives import Finding, Primitive
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.primitives.classes import (BaseDestructor, ClassLayout, ClassMembers, EnumValues, ExplicitConstructor, MemberInit, MissingOverride,
                                         SpecialMembers, VirtualCall, VirtualSpecifiers)
from jccs_cpp.unit import CppUnit

from ..helpers import source, suite_exit_code


class FakeView:
    """
        Read-only project view over files held in memory (the `ProjectView` of `jccs_api.primitives`), so that a
        primitive runs without the JCCS engine.

        Attributes
        ----------
        sources : dict[str, SourceFile]
            Files by path.
        units : dict[str, CppUnit]
            Their units.
        cpp_index : LanguageIndex
            Their C++ index.
        addon_settings : Mapping[str, Any]
            `[addon:cpp]` values.
        root : Path
            Project root.
    """

    def __init__(self, files: Mapping[str, str], settings: Mapping[str, Any] | None = None, root: str = "/work/proj") -> None:
        """
            Analyse the files with the C++ frontend.

            Parameters
            ----------
            files : Mapping[str, str]
                Content by path.
            settings : Mapping[str, Any] | None
                `[addon:cpp]` values.
            root : str
                Project root.

            Returns
            ----------
            None
                Nothing.
        """
        frontend: CppFrontend = CppFrontend()
        self.sources: dict[str, SourceFile] = {path: source(text, path) for path, text in files.items()}
        hints = frontend.hints(tuple(self.sources.values()), {})
        self.units: dict[str, CppUnit] = {path: frontend.analyse(file, hints) for path, file in self.sources.items()}
        facts: dict[str, Any] = {path: frontend.facts(unit) for path, unit in self.units.items()}
        self.cpp_index: LanguageIndex = frontend.link(MappingProxyType(facts), MappingProxyType(self.sources))
        self.addon_settings: Mapping[str, Any] = settings or {}
        self.root: Path = Path(root)

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project.

            Parameters
            ----------
            language : str | None
                Ignored: every file is C++.
            kinds : Iterable[str]
                Ignored.

            Returns
            ----------
            tuple[SourceFile, ...]
                The files, sorted by path.
        """
        return tuple(self.sources[path] for path in sorted(self.sources))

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
                The unit.
        """
        return self.units.get(path)

    def index(self, language: str) -> LanguageIndex | None:
        """
            Cross-file index.

            Parameters
            ----------
            language : str
                `cpp`.

            Returns
            ----------
            LanguageIndex | None
                The index.
        """
        return self.cpp_index if language == "cpp" else None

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
                The values.
        """
        return self.addon_settings if addon == "cpp" else {}


def findings(primitive: Primitive, files: Mapping[str, str] | str, settings: Mapping[str, Any] | None = None, **parameters: Any) -> list[Finding]:
    """
        Run a primitive on files held in memory, with the defaults of its parameters overridden by keywords.

        Parameters
        ----------
        primitive : Primitive
            The primitive.
        files : Mapping[str, str] | str
            Content by path, or one text (`a.cpp`).
        settings : Mapping[str, Any] | None
            `[addon:cpp]` values.
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[Finding]
            The findings, in order.
    """
    table: Mapping[str, str] = {"a.cpp": files} if isinstance(files, str) else files
    view: FakeView = FakeView(table, settings)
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


# A class whose layout breaks every check of cpp:class_layout.
LAYOUT: str = (
    "struct Mixed {\n  int x;\nprivate:\n  int y_;\n};\n"
    "class Order : Base {\n  int data_;\npublic:\n  void Run();\n  Order();\n  int open_;\n  static const int kLimit = 1;\n};\n"
)


def JT_class_layout_parameters() -> None:
    """
        cpp:class_layout: each parameter enables its own check; `none` turns the orders off; the core and google kind
        orders differ (Google places static constants right after the types, the core order counts them as data).

        Returns
        ----------
        None
            Nothing.
    """
    off: dict[str, Any] = {"access_order": ("none",), "kind_order": "none"}
    Assertion.eq(findings(ClassLayout(), LAYOUT, **off), [], "every check off")
    Assertion.eq(details(findings(ClassLayout(), LAYOUT, struct_all_public=True, **off)), ["struct Mixed has a private member: use class"], "struct")
    Assertion.eq(places(findings(ClassLayout(), LAYOUT, base_access="public", **off)), [(6, 15)], "implicit private base")
    Assertion.eq(details(findings(ClassLayout(), LAYOUT, data_private=True, **off)), ["data member open_ of Order is public: make it private"],
                 "public data, constant allowed")
    Assertion.eq(len(findings(ClassLayout(), LAYOUT, data_private=True, allow_const_data=False, **off)), 2, "constants reported too")
    Assertion.eq(places(findings(ClassLayout(), LAYOUT, kind_order="none")), [], "private before public: no explicit private section")
    core: list[Finding] = findings(ClassLayout(), LAYOUT, access_order=("none",))
    Assertion.eq(places(core), [(10, 3)], "core kind order: a constructor after a function; a static constant is data")
    google: list[Finding] = findings(ClassLayout(), LAYOUT, access_order=("none",), kind_order="google")
    Assertion.eq(places(google), [(10, 3), (12, 3)], "google kind order: a static constant after data members")


def JT_class_layout_access_order() -> None:
    """
        cpp:class_layout `access_order`: a section ranked before one already seen is reported once.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A {\nprivate:\n  int a_;\nprotected:\n  int b_;\npublic:\n  void F();\n};\n"
    Assertion.eq(places(findings(ClassLayout(), text, kind_order="none")), [(4, 1), (6, 1)], "default order")
    Assertion.eq(places(findings(ClassLayout(), text, kind_order="none", access_order=("private", "protected", "public"))), [], "custom order")


def JT_class_members() -> None:
    """
        cpp:class_members: const and reference members of copyable classes (not when the copy is deleted, not static);
        trivial getter and setter pairs (not a getter alone, not a setter with logic).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "class A {\n  const int a_;\n  int& b_;\n  static const int c_ = 1;\n};\n"
        "class B {\npublic:\n  B(const B&) = delete;\n  B& operator=(const B&) = delete;\nprivate:\n  const int a_;\n};\n"
    )
    Assertion.eq(places(findings(ClassMembers(), text, const_or_reference_data="forbid")), [(2, 13), (3, 8)], "const and reference")
    Assertion.eq(findings(ClassMembers(), text), [], "default: ignore")
    accessors: str = (
        "class P {\npublic:\n  int x() const { return x_; }\n  void set_x(int v) { x_ = v; }\n  int y() const { return this->y_; }\n"
        "  void set_y(int v) { if (v > 0) { y_ = v; } }\nprivate:\n  int x_;\n  int y_;\n};\n"
    )
    Assertion.eq(details(findings(ClassMembers(), accessors, trivial_accessors="forbid")),
                 ["P has a trivial getter and setter for x_: make it a public member or give the accessors a meaning"], "pair only")


def JT_special_members() -> None:
    """
        cpp:special_members: `all_or_none` lists the missing members (and honours `members`); `declared` reports a
        class with data and no copy or move declaration, and an assignment without its constructor; structs skipped.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A {\npublic:\n  A(const A&);\n  ~A();\n  int a_;\n};\nclass B { int b_; };\nstruct C { int c; };\n"
    Assertion.eq(details(findings(SpecialMembers(), text)),
                 ["A declares its copy constructor but not its copy assignment operator, move constructor, move assignment operator: declare all or none"],
                 "all or none")
    Assertion.eq(findings(SpecialMembers(), text, members=("copy_constructor", "destructor")), [], "members narrowed")
    declared: list[Finding] = findings(SpecialMembers(), text + "class D {\npublic:\n  D& operator=(const D&);\nprivate:\n  int d_;\n};\n", mode="declared")
    Assertion.eq([item.name for item in declared], ["B", "D"], "declared mode")
    Assertion.eq(details(declared)[1], "D declares a copy assignment operator without its copy constructor", "assignment without constructor")


def JT_base_destructor() -> None:
    """
        cpp:base_destructor: polymorphic classes and project bases; public virtual and protected non-virtual are fine;
        an inherited virtual destructor counts; a class with an unknown base is not checked.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "base.hpp": "class Base {\npublic:\n  virtual ~Base();\n};\nclass Mixin {\nprotected:\n  ~Mixin();\n};\nclass Bad {\nprotected:\n  virtual ~Bad();\n};\n",
        "derived.hpp": ("class Derived : public Base, public Mixin {\npublic:\n  ~Derived();\n  void F() override;\n};\n"
                        "class Plain {\npublic:\n  virtual void G();\n};\nclass Outside : public std::thread {\npublic:\n  virtual void H();\n};\n"
                        "class Leaf : public Bad {};\n"),
    }
    found: list[Finding] = findings(BaseDestructor(), files)
    Assertion.eq([(item.path, item.name) for item in found], [("base.hpp", "Bad"), ("derived.hpp", "Plain")], "reported classes")


def JT_explicit_constructor() -> None:
    """
        cpp:explicit_constructor: single-argument constructors (defaults after the first count); copy, move and
        initializer_list skipped unless removed from `skip`; conversion operators only on request; deleted and
        out-of-class constructors never.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "class A {\npublic:\n  A(int x);\n  A(int x, int y = 0);\n  A(int x, int y);\n  explicit A(double d);\n  A(const A& o);\n  A(A&& o);\n"
        "  A(std::initializer_list<int> l);\n  A(char c) = delete;\n  operator bool() const;\n};\nA::A(int x) {}\n"
    )
    Assertion.eq(places(findings(ExplicitConstructor(), text)), [(3, 3), (4, 3)], "defaults")
    Assertion.eq(len(findings(ExplicitConstructor(), text, skip=())), 5, "nothing skipped")
    Assertion.eq(places(findings(ExplicitConstructor(), text, conversion_operators=True))[-1], (11, 3), "conversion operator")


def JT_member_init() -> None:
    """
        cpp:member_init: each check; out-of-class constructors through the index; delegating constructors initialise
        everything; class-type members are never reported as uninitialised.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "a.hpp": "#include <string>\nclass A {\npublic:\n  A();\n  A(int v);\n  A(int v, int w) : A(v) {}\nprivate:\n  int a_;\n  int* b_;\n  std::string s_;\n};\n",
        "a.cpp": "#include \"a.hpp\"\nA::A() : b_(nullptr), a_(0) {}\nA::A(int v) : a_(v) { b_ = nullptr; }\n",
    }
    Assertion.eq(places(findings(MemberInit(), files, check="order")), [(2, 23)], "order, out of class")
    Assertion.eq(places(findings(MemberInit(), files, check="constant_in_default_constructor")), [(2, 4)], "constants only")
    Assertion.eq([item.name for item in findings(MemberInit(), files, check="all_members_initialized")], ["b_"], "uninitialised pointer")
    Assertion.eq(places(findings(MemberInit(), files, check="assignment_in_body")), [(3, 23)], "assignment in body")
    Assertion.eq(findings(MemberInit(), "class B { public: B() = default; int x_ = 0; };\n", check="all_members_initialized"), [], "default initialisers")


def JT_virtual_specifiers() -> None:
    """
        cpp:virtual_specifiers: two specifiers, virtual with override (one finding per function), default arguments of
        virtual functions only on request.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class A : public B {\n  virtual void F() override;\n  void G() override final;\n  virtual void H(int x = 1);\n  void I(int x = 1);\n};\n"
    Assertion.eq(places(findings(VirtualSpecifiers(), text)), [(2, 16), (3, 8)], "exactly one")
    Assertion.eq(details(findings(VirtualSpecifiers(), text, exactly_one=False)), ["F has virtual and override: drop virtual"], "virtual with override")
    Assertion.eq(places(findings(VirtualSpecifiers(), text, exactly_one=False, forbid_virtual_with_override=False, forbid_default_arguments=True)),
                 [(4, 22)], "default argument")


def JT_missing_override() -> None:
    """
        cpp:missing_override: overrides of project bases (transitively, destructors included) without override or
        final; same name with another parameter count is not an override; unknown bases are not checked.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "base.hpp": "class A {\npublic:\n  virtual ~A();\n  virtual void F(int x);\n};\nclass B : public A {};\n",
        "c.hpp": "class C : public B {\n  ~C();\n  void F(int x);\n  void F();\n  void G() final;\n};\nclass D : public Unknown {\n  void F(int x);\n};\n",
    }
    Assertion.eq([(item.path, item.line) for item in findings(MissingOverride(), files)], [("c.hpp", 2), ("c.hpp", 3)], "overrides")


def JT_virtual_call() -> None:
    """
        cpp:virtual_call: virtual calls in constructors and destructors (in and out of class), `in` narrows; non-virtual
        calls and calls on other objects are not reported.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "class A {\npublic:\n  A() { F(); G(); other.F(); }\n  ~A();\n  virtual void F();\n  void G();\n};\nA::~A() { this->F(); }\n"
    )
    Assertion.eq(places(findings(VirtualCall(), text)), [(3, 9), (8, 11)], "both")
    Assertion.eq(places(findings(VirtualCall(), text, **{"in": ("constructor",)})), [(3, 9)], "constructor only")


def JT_enum_values() -> None:
    """
        cpp:enum_values: duplicates through implicit values, hex and negative values; all-consecutive explicit values;
        unknown values stop the counting.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "enum A { a = 1, b = 0x1 };\nenum B { c = -1, d, e = 0 };\nenum C { f = 1, g = 2, h = 3 };\nenum D { i = 1, j = 3, k = 4 };\n"
        "enum E { l = X, m, n = 0 };\n"
    )
    Assertion.eq(places(findings(EnumValues(), text, forbid_all_consecutive=False)), [(1, 17), (2, 21)], "duplicates")
    Assertion.eq(places(findings(EnumValues(), text, forbid_duplicates=False)), [(3, 6)], "consecutive")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.primitives.classes: the class primitives of plan 24 section 7.4.
JTT_CPP_UNITS_Classes: JarTest = JarTest()
JTT_CPP_UNITS_Classes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Classes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Classes))
