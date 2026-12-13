from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON

from ..helpers import suite_exit_code
from .JT_UNITS_CPP_CodeFixers import _check
from .JT_UNITS_CPP_Fixers import _fix


# A class whose constructor initialises its members out of order (CPPCORE-C47).
WIDGET: str = "struct Base {};\nclass W : public Base {\n public:\n  W(int a, int b) : b_(b), Base(), a_(a) {}\n\n private:\n  int a_;\n  int b_;\n};\n"


def JT_drop_enum_values() -> None:
    """
        C-14: the values after the first of consecutive enumerators go; a value that is not an integer literal, values
        that are not consecutive and a comment inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("drop_enum_values", "enum C { kA = 0, kB = 1, kC = 2 };\n", 1, 6, "enum C { kA = 0, kB, kC };\n", "consecutive")
    _check("drop_enum_values", "enum class C : int { kA = -1, kB = 0x0, kC = 1 };\n", 1, 12, "enum class C : int { kA = -1, kB, kC };\n", "signed and hex")
    _check("drop_enum_values", "enum C { kA = 1, kB = kA + 1 };\n", 1, 6, "enum C { kA = 1, kB = kA + 1 };\n", "expression")
    _check("drop_enum_values", "enum C { kA = 0, kB = 2 };\n", 1, 6, "enum C { kA = 0, kB = 2 };\n", "not consecutive")
    _check("drop_enum_values", "enum C { kA = 0, /* x */ kB = 1 };\n", 1, 6, "enum C { kA = 0, /* x */ kB = 1 };\n", "comment")


def JT_order_initializers() -> None:
    """
        C-15: the member initialisers in declaration order, the bases first; a delegating constructor, an unknown name,
        a comment between the items and a list already in order are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("order_initializers", WIDGET, 4, 22, WIDGET.replace("b_(b), Base(), a_(a)", "Base(), a_(a), b_(b)"), "bases and members")
    split: str = WIDGET.replace("b_(b), Base(), a_(a)", "b_(b),\n        a_(a)")
    _check("order_initializers", split, 4, 22, split.replace("b_(b),\n        a_(a)", "a_(a),\n        b_(b)"), "separator layout kept")
    comment: str = WIDGET.replace("b_(b), Base(), a_(a)", "b_(b), /* first */ a_(a)")
    _check("order_initializers", comment, 4, 22, comment, "comment")
    unknown: str = WIDGET.replace("b_(b), Base(), a_(a)", "b_(b), c_(a)")
    _check("order_initializers", unknown, 4, 22, unknown, "unknown name")
    delegating: str = WIDGET.replace("b_(b), Base(), a_(a)", "W(a)")
    _check("order_initializers", delegating, 4, 22, delegating, "delegating")


def JT_default_member_initializer() -> None:
    """
        C-18: `{}` after the uninitialised member a constructor leaves; references, const members, unions and members of
        a class type are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    detail: dict[str, str] = {"detail": "constructor of P leaves member x_ uninitialized"}
    text: str = "class P {\n public:\n  P() {}\n\n private:\n  int x_;\n  int* y_, z_;\n};\n"
    Assertion.eq(_fix_with(text, detail), text.replace("int x_;", "int x_{};"), "built-in member")
    pointer: str = _fix_with(text, {"detail": "constructor of P leaves member y_ uninitialized"})
    Assertion.eq(pointer, text.replace("int* y_, z_;", "int* y_{}, z_;"), "one declarator of several")
    Assertion.eq(_fix_with(pointer, {"detail": "constructor of P leaves member y_ uninitialized"}), pointer, "idempotent")
    constant: str = text.replace("int x_;", "const int x_;")
    Assertion.eq(_fix_with(constant, detail), constant, "const member")
    union: str = text.replace("class P", "union P")
    Assertion.eq(_fix_with(union, detail), union, "union")
    typed: str = text.replace("int x_;", "Widget x_;")
    Assertion.eq(_fix_with(typed, detail), typed, "class type")


def _fix_with(text: str, data: dict[str, str]) -> str:
    """
        Text after `cpp:default_member_initializer` at the constructor of line 3, with diagnostic data.

        Parameters
        ----------
        text : str
            The C++ text.
        data : dict[str, str]
            Data of the diagnostic.

        Returns
        ----------
        str
            The fixed text.
    """
    return _fix("default_member_initializer", text, 3, 3, data=data)


def JT_struct_to_class() -> None:
    """
        C-19: `struct` becomes `class`, `public:` before the first members, `public` on the bases and the forward
        declarations of the file follow; `extern "C"`, an anonymous struct and a header without a project are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "struct B {};\nstruct H;\nstruct H : B {\n  int open = 0;\n\n private:\n  int secret = 0;\n};\n"
    _check("struct_to_class", text, 7, 3, "struct B {};\nclass H;\nclass H : public B {\n public:\n  int open = 0;\n\n private:\n  int secret = 0;\n};\n",
           "members before the first access specifier")
    first: str = "struct H {\n private:\n  int secret = 0;\n};\n"
    _check("struct_to_class", first, 3, 3, first.replace("struct", "class"), "access specifier first")
    linkage: str = 'extern "C" {\nstruct H {\n private:\n  int secret = 0;\n};\n}\n'
    _check("struct_to_class", linkage, 4, 3, linkage, "extern C")
    Assertion.eq(_fix("struct_to_class", first, 3, 3, path="h.h"), first, "header without a project")


def JT_vexing_parse() -> None:
    """
        C-16: `Widget w();` becomes `Widget w{};`; a name called later in its block is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("vexing_parse", "void F() {\n  Widget w();\n  w.Run();\n}\n", 2, 10, "void F() {\n  Widget w{};\n  w.Run();\n}\n", "declaration")
    called: str = "void F() {\n  Widget w();\n  w();\n}\n"
    _check("vexing_parse", called, 2, 10, called, "called later")


def JT_value_initialize() -> None:
    """
        C-17: `int a;` becomes `int a{};`; arrays, `auto`, `extern`, an initialised declarator and a `for` header are
        left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("value_initialize", "void F() {\n  int a;\n}\n", 2, 7, "void F() {\n  int a{};\n}\n", "built-in")
    _check("value_initialize", "void F() {\n  int a, b = 1;\n}\n", 2, 7, "void F() {\n  int a{}, b = 1;\n}\n", "one declarator of several")
    _check("value_initialize", "void F() {\n  int a[3];\n}\n", 2, 7, "void F() {\n  int a[3];\n}\n", "array")
    _check("value_initialize", "extern int a;\n", 1, 12, "extern int a;\n", "extern")
    _check("value_initialize", "void F() {\n  for (int i; i < 3;) {}\n}\n", 2, 12, "void F() {\n  for (int i; i < 3;) {}\n}\n", "for header")


def JT_leading_return_type() -> None:
    """
        C-20: a trailing return type replaces `auto`; a `decltype` type, a parameter name, an out-of-class member and a
        function type are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("leading_return_type", "auto Add(int x, int y) -> int {\n  return x + y;\n}\n", 1, 6, "int Add(int x, int y) {\n  return x + y;\n}\n", "definition")
    _check("leading_return_type", "[[nodiscard]] static auto Get() -> const char*;\n", 1, 27, "[[nodiscard]] static const char* Get();\n", "attribute and specifier")
    _check("leading_return_type", "struct S {\n  auto Size() const -> int;\n};\n", 2, 8, "struct S {\n  int Size() const;\n};\n", "member")
    decltype: str = "auto Add(int x) -> decltype(x) {\n  return x;\n}\n"
    _check("leading_return_type", decltype, 1, 6, decltype, "decltype")
    member: str = "auto S::Size() const -> Index {\n  return 0;\n}\n"
    _check("leading_return_type", member, 1, 9, member, "out of class")


def JT_make_smart_pointer() -> None:
    """
        C-21: a smart pointer built from `new` becomes its factory, `<memory>` added at its sorted place; a custom
        deleter, `new T[n]`, `new T{...}` and a private constructor are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "#include <string>\n\nvoid F() {\n  std::unique_ptr<W> p(new W(1, 2));\n}\n"
    _check("make_smart_pointer", text, 4, 24, "#include <memory>\n#include <string>\n\nvoid F() {\n  std::unique_ptr<W> p = std::make_unique<W>(1, 2);\n}\n",
           "declaration")
    shared: str = '#include "w.h"\n\nvoid F() {\n  auto s = std::shared_ptr<W>(new W);\n}\n'
    _check("make_smart_pointer", shared, 4, 31, '#include <memory>\n\n#include "w.h"\n\nvoid F() {\n  auto s = std::make_shared<W>();\n}\n', "functional form")
    deleter: str = "#include <memory>\nvoid F() {\n  std::unique_ptr<W, D> p(new W, D());\n}\n"
    _check("make_smart_pointer", deleter, 3, 27, deleter, "custom deleter")
    array: str = "#include <memory>\nvoid F() {\n  std::unique_ptr<int[]> p(new int[3]);\n}\n"
    _check("make_smart_pointer", array, 3, 28, array, "array")
    braced: str = "#include <memory>\nvoid F() {\n  std::unique_ptr<W> p(new W{1});\n}\n"
    _check("make_smart_pointer", braced, 3, 24, braced, "braced initialiser")
    private: str = "#include <memory>\nclass W {\n  W();\n};\nvoid F() {\n  std::unique_ptr<W> p(new W());\n}\n"
    _check("make_smart_pointer", private, 6, 24, private, "private constructor")


def JT_make_inline() -> None:
    """
        C-22: `inline` before a definition of a header; a source file, `extern "C"` and a template are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_fix("make_inline", "int Twice(int x) { return 2 * x; }\n", 1, 5, path="a.h"), "inline int Twice(int x) { return 2 * x; }\n", "function")
    Assertion.eq(_fix("make_inline", "int counter = 0;\n", 1, 5, path="a.h"), "inline int counter = 0;\n", "variable")
    Assertion.eq(_fix("make_inline", "inline int counter = 0;\n", 1, 12, path="a.h"), "inline int counter = 0;\n", "idempotent")
    Assertion.eq(_fix("make_inline", "int counter = 0;\n", 1, 5), "int counter = 0;\n", "source file")
    linkage: str = 'extern "C" {\nint Twice(int x) { return 2 * x; }\n}\n'
    Assertion.eq(_fix("make_inline", linkage, 2, 5, path="a.h"), linkage, "extern C")
    result = run_fix({"a.h": "#pragma once\nint counter = 0;\n"}, "[rulesets]\ncpp = core\n[files]\n*.h = cpp:header\n[addon:cpp]\nstandard = 14\n", (ADDON,), ("cpp",),
                     only=("CPPCORE-SF2",), unsafe=True)
    Assertion.eq(result.files["a.h"], "#pragma once\nint counter = 0;\n", "inline variable below C++17")


def JT_add_default_case() -> None:
    """
        C-23: `default:` and `break;` before the closing brace of a switch; a switch on an enumeration, one whose last
        case falls through and one with a default are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "void F(int v) {\n  switch (v) {\n    case 1:\n      G();\n      break;\n  }\n}\n"
    _check("add_default_case", text, 2, 3, text.replace("      break;\n  }", "      break;\n    default:\n      break;\n  }"), "switch")
    falls: str = "void F(int v) {\n  switch (v) {\n    case 1:\n      G();\n  }\n}\n"
    _check("add_default_case", falls, 2, 3, falls, "last case falls through")
    enumeration: str = "enum Color { kRed, kBlue };\nvoid F(Color v) {\n  switch (v) {\n    case kRed:\n      break;\n  }\n}\n"
    _check("add_default_case", enumeration, 3, 3, enumeration, "enumeration")
    header: str = '#include "color.h"\n\nvoid F(int v) {\n  switch (v) {\n    case kRed:\n      break;\n  }\n}\n'
    result = run_fix({"a.cc": header, "color.h": "#pragma once\nenum Color { kRed, kBlue };\n"}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",),
                     only=("CPPGOOGLE-X14",), unsafe=True)
    Assertion.eq(result.files["a.cc"], header, "enumeration of an included header")


def JT_class_fix_run() -> None:
    """
        `jccs check --fix --unsafe-fixes` on a file with every class and declaration fix of plan 28 M4: each one
        applied, the run converges.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("#include <memory>\n\nenum Color { kRed = 0, kGreen = 1 };\n\n" + WIDGET.replace("int a_;", "int a_;\n  int c_;").replace("W(int a, int b) :", "W(int a, int b) :")
                 + "\nint Use() {\n  W w();\n  int count;\n  std::unique_ptr<W> p(new W(1, 2));\n  count = 1;\n  return count;\n}\n")
    result = run_fix({"a.cpp": text}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-ENUM8", "CPPCORE-C47", "CPPCORE-C48", "CPPCORE-ES23", "CPPCORE-ES20",
                                                                                          "CPPCORE-R23"), unsafe=True)
    fixed: str = result.files["a.cpp"]
    for piece in ("kGreen };", "Base(), a_(a), b_(b)", "int c_{};", "W w{};", "int count{};", "std::make_unique<W>(1, 2)"):
        Assertion(piece in fixed, f"applied: {piece}")
    Assertion(result.converged, "converged")


def JT_virtual_destructor() -> None:
    """
        C-25: `virtual ` before the public non-virtual destructor of a class with virtual functions; a class without
        virtual functions, a protected destructor, a deleted one and a missing one are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    shape: str = "class Shape {\n public:\n  ~Shape();\n  virtual double Area() const = 0;\n};\n"
    _check("virtual_destructor", shape, 3, 3, shape.replace("  ~Shape();", "  virtual ~Shape();"), "polymorphic class")
    plain: str = shape.replace("virtual double", "double").replace(" = 0", "")
    _check("virtual_destructor", plain, 3, 3, plain, "no virtual function")
    protected: str = shape.replace(" public:\n  ~Shape();", " protected:\n  ~Shape();\n\n public:")
    _check("virtual_destructor", protected, 3, 3, protected, "protected")
    deleted: str = shape.replace("~Shape();", "~Shape() = delete;")
    _check("virtual_destructor", deleted, 3, 3, deleted, "deleted")
    missing: str = "class Shape {\n public:\n  virtual double Area() const = 0;\n};\n"
    _check("virtual_destructor", missing, 1, 7, missing, "no destructor declared")


def JT_member_initializer_list() -> None:
    """
        C-27: a leading `member = expression;` of a constructor body moves into the member initialiser list in
        declaration order; an assignment after another statement, `this->`, a call, another member on the right side,
        a parameter hiding the member and a member already initialised are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    widget: str = "class W {\n public:\n  explicit W(int size) {\n    size_ = size;\n  }\n\n private:\n  int size_;\n};\n"
    _check("member_initializer_list", widget, 4, 5, widget.replace("W(int size) {\n    size_ = size;\n", "W(int size) : size_(size) {\n"), "empty list")
    listed: str = widget.replace("explicit W(int size) {", "W(int a, int size) : a_(a), c_(0) {").replace("int size_;", "int a_;\n  int size_;\n  int c_;")
    _check("member_initializer_list", listed, 4, 5, listed.replace("a_(a), c_(0) {\n    size_ = size;\n", "a_(a), size_(size), c_(0) {\n"),
           "declaration order")
    last: str = listed.replace("c_(0)", "size2_(0)").replace("int c_;", "int size2_;").replace("int a_;", "int a_;\n  int b_;").replace("size_ = size;", "b_ = size * 2;")
    _check("member_initializer_list", last, 4, 5, last.replace("a_(a), size2_(0) {\n    b_ = size * 2;\n", "a_(a), b_(size * 2), size2_(0) {\n"),
           "between two")
    after_call: str = widget.replace("    size_ = size;\n", "    Init();\n    size_ = size;\n")
    _check("member_initializer_list", after_call, 5, 5, after_call, "after a call")
    this: str = widget.replace("    size_ = size;", "    this->size_ = size;")
    _check("member_initializer_list", this, 4, 5, this, "this->")
    call: str = widget.replace("size_ = size;", "size_ = Twice(size);")
    _check("member_initializer_list", call, 4, 5, call, "call on the right side")
    other: str = widget.replace("size_ = size;", "size_ = other_;").replace("int size_;", "int size_;\n  int other_;")
    _check("member_initializer_list", other, 4, 5, other, "member on the right side")
    hidden: str = widget.replace("int size)", "int size_)").replace("size_ = size;", "size_ = size_;")
    _check("member_initializer_list", hidden, 4, 5, hidden, "parameter hides the member")
    twice: str = widget.replace("explicit W(int size) {", "explicit W(int size) : size_(0) {")
    _check("member_initializer_list", twice, 4, 5, twice, "already in the list")


def JT_default_member_initializers() -> None:
    """
        C-28: the constants of a default constructor move to the member declarations (`= value`, braces kept, `()`
        becomes `{}`), the constructor becomes `= default`; an `explicit` or out-of-class constructor, a member with a
        default member initialiser and a non-empty body are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    counter: str = 'class C {\n public:\n  C() : count_(0), name_{"none"}, flag_() {}\n\n private:\n  int count_;\n  const char* name_;\n  bool flag_;\n};\n'
    _check("default_member_initializers", counter, 3, 3, 'class C {\n public:\n  C() = default;\n\n private:\n  int count_ = 0;\n  const char* name_{"none"};\n'
           "  bool flag_{};\n};\n", "constants")
    explicit: str = counter.replace("  C()", "  explicit C()")
    _check("default_member_initializers", explicit, 3, 3, explicit, "explicit")
    initialised: str = counter.replace("int count_;", "int count_ = 1;")
    _check("default_member_initializers", initialised, 3, 3, initialised, "member already initialised")
    body: str = counter.replace("flag_() {}", "flag_() { Log(); }")
    _check("default_member_initializers", body, 3, 3, body, "non-empty body")
    outside: str = "class C {\n public:\n  C();\n\n private:\n  int count_;\n};\n\nC::C() : count_(0) {}\n"
    _check("default_member_initializers", outside, 9, 1, outside, "out of class")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the class, enumeration and declaration fixers of plan 28 M4 (jccs_cpp.fixers.classes, jccs_cpp.fixers.definitions).
JTT_CPP_UNITS_ClassFixers: JarTest = JarTest()
JTT_CPP_UNITS_ClassFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_ClassFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_ClassFixers))
