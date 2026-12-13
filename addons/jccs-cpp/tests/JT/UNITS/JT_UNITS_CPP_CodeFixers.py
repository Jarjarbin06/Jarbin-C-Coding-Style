from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON

from ..helpers import suite_exit_code
from .JT_UNITS_CPP_Fixers import _fix


# A base class whose virtual functions the overrides of `virtual_specifiers` tests refer to.
BASE: str = "struct B {\n  virtual ~B();\n  virtual int f() const;\n  virtual void g();\n  virtual auto h() -> int;\n};\nstruct D : B {\n"


def _check(kind: str, text: str, line: int, column: int, expected: str, label: str) -> None:
    """
        Assert the text a fixer gives for a diagnostic, and that fixing the result at the same place changes nothing
        (idempotence; a refused case is its own fixed text).

        Parameters
        ----------
        kind : str
            Kind of the fixer.
        text : str
            The C++ text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        expected : str
            The fixed text (the text itself for a refused case).
        label : str
            Assertion label.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _fix(kind, text, line, column)
    Assertion.eq(fixed, expected, label)
    Assertion.eq(_fix(kind, fixed, line, column), fixed, f"{label} (idempotent)")


def JT_use_nullptr_zero() -> None:
    """
        C-02: the `0` `cpp:null_pointer` reports becomes `nullptr`; a `0` that is not a pointer, a `0L` and a `0` of a
        macro body are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("use_nullptr", "int* p = 0;\n", 1, 10, "int* p = nullptr;\n", "initialiser")
    _check("use_nullptr", "int* f() {\n  return 0;\n}\n", 2, 10, "int* f() {\n  return nullptr;\n}\n", "return")
    _check("use_nullptr", "void f(int* p) {\n  if (p != 0) {}\n}\n", 2, 12, "void f(int* p) {\n  if (p != nullptr) {}\n}\n", "comparison")
    _check("use_nullptr", "int p = 0;\n", 1, 9, "int p = 0;\n", "not a pointer")
    _check("use_nullptr", "int* p = 0L;\n", 1, 10, "int* p = 0L;\n", "not exactly 0")
    _check("use_nullptr", "#define Z(p) p = 0\n", 1, 18, "#define Z(p) p = 0\n", "macro body")


def JT_virtual_specifiers() -> None:
    """
        C-03 and C-04: exactly one of `virtual`, `override` and `final`; ` override` after the declarator of an
        override; `virtual ... final`, a macro after the declarator and a directive inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("virtual_specifiers", BASE + "  virtual int f() const override;\n};\n", 8, 15, BASE + "  int f() const override;\n};\n", "virtual override")
    _check("virtual_specifiers", BASE + "  int f() const override final;\n};\n", 8, 7, BASE + "  int f() const final;\n};\n", "override final")
    _check("virtual_specifiers", BASE + "  virtual int f() const override final;\n};\n", 8, 15, BASE + "  int f() const final;\n};\n", "all three")
    _check("virtual_specifiers", BASE + "  virtual int f() const final;\n};\n", 8, 15, BASE + "  virtual int f() const final;\n};\n", "virtual final")
    _check("virtual_specifiers", BASE + "  ~D();\n};\n", 8, 3, BASE + "  ~D() override;\n};\n", "destructor")
    _check("virtual_specifiers", BASE + "  int f() const noexcept;\n};\n", 8, 3, BASE + "  int f() const noexcept override;\n};\n", "noexcept")
    _check("virtual_specifiers", BASE + "  virtual int f() const = 0;\n};\n", 8, 3, BASE + "  int f() const override = 0;\n};\n", "pure, virtual dropped")
    _check("virtual_specifiers", BASE + "  auto h() -> int;\n};\n", 8, 3, BASE + "  auto h() -> int override;\n};\n", "trailing return type")
    _check("virtual_specifiers", BASE + "  void g() {}\n};\n", 8, 3, BASE + "  void g() override {}\n};\n", "body")
    _check("virtual_specifiers", BASE + "  void g() OVERRIDE;\n};\n", 8, 3, BASE + "  void g() OVERRIDE;\n};\n", "macro")
    split: str = BASE + "  int f()\n#ifdef X\n  const\n#endif\n  ;\n};\n"
    _check("virtual_specifiers", split, 8, 3, split, "directive")


def JT_add_explicit() -> None:
    """
        C-05: `explicit ` before an in-class converting constructor or conversion operator, after its attributes and
        template header; copy and `initializer_list` constructors and out-of-class definitions are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("add_explicit", "struct A {\n  A(int x);\n};\n", 2, 3, "struct A {\n  explicit A(int x);\n};\n", "constructor")
    _check("add_explicit", "struct A {\n  [[nodiscard]] constexpr A(int x) {}\n};\n", 2, 3,
           "struct A {\n  [[nodiscard]] explicit constexpr A(int x) {}\n};\n", "attribute")
    _check("add_explicit", "struct A {\n  template <typename T> A(T x);\n};\n", 2, 25, "struct A {\n  template <typename T> explicit A(T x);\n};\n", "template")
    _check("add_explicit", "struct A {\n  operator bool() const;\n};\n", 2, 3, "struct A {\n  explicit operator bool() const;\n};\n", "conversion")
    _check("add_explicit", "struct A {\n  A(const A& other);\n};\n", 2, 3, "struct A {\n  A(const A& other);\n};\n", "copy")
    _check("add_explicit", "struct A {\n  A(std::initializer_list<int> l);\n};\n", 2, 3, "struct A {\n  A(std::initializer_list<int> l);\n};\n", "initializer_list")
    _check("add_explicit", "A::A(int x) {}\n", 1, 1, "A::A(int x) {}\n", "out of class")


def JT_named_cast() -> None:
    """
        C-06: C-style and functional casts become `static_cast`, the operand in parentheses; a comment inside, a
        function type and a cast in a macro body are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("named_cast", "int g(double d) { return (int)-d; }\n", 1, 26, "int g(double d) { return static_cast<int>(-d); }\n", "unary operand")
    _check("named_cast", "int g(double* d) { return (int)d[1] * 2; }\n", 1, 27, "int g(double* d) { return static_cast<int>(d[1]) * 2; }\n", "postfix operand")
    _check("named_cast", "long g() { return (long long)(3); }\n", 1, 19, "long g() { return static_cast<long long>(3); }\n", "parenthesised operand")
    _check("named_cast", "int g(double d) { return int(d) + 1; }\n", 1, 26, "int g(double d) { return static_cast<int>(d) + 1; }\n", "functional")
    _check("named_cast", "int g(double d) { return (int)/*c*/d; }\n", 1, 26, "int g(double d) { return (int)/*c*/d; }\n", "comment")
    _check("named_cast", "int g(void* p) { return ((int(*)(int))p)(1); }\n", 1, 26, "int g(void* p) { return ((int(*)(int))p)(1); }\n", "function type")
    _check("named_cast", "#define C(x) (int)x\n", 1, 14, "#define C(x) (int)x\n", "macro body")


def JT_typedef_to_using() -> None:
    """
        C-07: `typedef A B;` becomes `using B = A;`, function pointers and arrays included; several names, a class
        definition, `extern "C"` and a comment inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("typedef_to_using", "typedef int Number;\n", 1, 1, "using Number = int;\n", "simple")
    _check("typedef_to_using", "typedef void (*Handler)(int);\n", 1, 1, "using Handler = void (*)(int);\n", "function pointer")
    _check("typedef_to_using", "typedef int Arr[3];\n", 1, 1, "using Arr = int[3];\n", "array")
    _check("typedef_to_using", "typedef int *IntPtr;\n", 1, 1, "using IntPtr = int*;\n", "pointer")
    _check("typedef_to_using", "typedef int A, *B;\n", 1, 1, "typedef int A, *B;\n", "several names")
    _check("typedef_to_using", "typedef struct { int x; } S;\n", 1, 1, "typedef struct { int x; } S;\n", "class definition")
    _check("typedef_to_using", "extern \"C\" {\ntypedef int T;\n}\n", 2, 1, "extern \"C\" {\ntypedef int T;\n}\n", "extern C")
    _check("typedef_to_using", "typedef int /* c */ T;\n", 1, 1, "typedef int /* c */ T;\n", "comment")


def JT_split_declaration() -> None:
    """
        C-08: one declaration per name, specifiers repeated, pointer operators attached to the type, initialisers in
        order; a `for` init-statement, a class definition, `auto` and a comment inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("split_declaration", "int f();\nvoid g() {\n    int a, *b = f();\n}\n", 3, 13, "int f();\nvoid g() {\n    int a;\n    int* b = f();\n}\n", "pointer")
    _check("split_declaration", "struct S {\n  int x, y;\n};\n", 2, 10, "struct S {\n  int x;\n  int y;\n};\n", "members")
    _check("split_declaration", "void g() {\n  int a = 1,\n      b = a;\n}\n", 2, 7, "void g() {\n  int a = 1;\n  int b = a;\n}\n", "two lines")
    _check("split_declaration", "void g() {\n  static const int* const a = nullptr, b = 2;\n}\n", 2, 39,
           "void g() {\n  static const int* const a = nullptr;\n  static const int b = 2;\n}\n", "specifiers and const pointer")
    for text, line, column, label in (("void g() {\n  for (int i = 0, j = 1; i < j; ++i) {}\n}\n", 2, 19, "for"),
                                      ("struct { int a; } x, y;\n", 1, 22, "class definition"), ("void g() {\n  auto a = 1, b = 2;\n}\n", 2, 15, "auto"),
                                      ("void g() {\n  int a, /* c */ b;\n}\n", 2, 18, "comment")):
        _check("split_declaration", text, line, column, text, label)


def JT_simplify_condition() -> None:
    """
        C-09: `x == true` becomes `x`, `x == false` and `p == nullptr` become `!x`, `!(expr)` for a non-primary
        operand; a comparison with a comment inside is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("simplify_condition", "void f(bool x) {\n  if (x == true) {}\n}\n", 2, 7, "void f(bool x) {\n  if (x) {}\n}\n", "== true")
    _check("simplify_condition", "void f(bool x) {\n  if (true == x && x) {}\n}\n", 2, 7, "void f(bool x) {\n  if (x && x) {}\n}\n", "literal first")
    _check("simplify_condition", "void f(bool x) {\n  if (x == false) {}\n}\n", 2, 7, "void f(bool x) {\n  if (!x) {}\n}\n", "== false")
    _check("simplify_condition", "void f(int* p) {\n  if (p == nullptr) {}\n}\n", 2, 7, "void f(int* p) {\n  if (!p) {}\n}\n", "== nullptr")
    _check("simplify_condition", "void f(int* p) {\n  if (p != nullptr) {}\n}\n", 2, 7, "void f(int* p) {\n  if (p) {}\n}\n", "!= nullptr")
    _check("simplify_condition", "void f(int x) {\n  if (x + 1 == false) {}\n}\n", 2, 7, "void f(int x) {\n  if (!(x + 1)) {}\n}\n", "parenthesised operand")
    _check("simplify_condition", "void f(bool x) {\n  if (x /* c */ == true) {}\n}\n", 2, 7, "void f(bool x) {\n  if (x /* c */ == true) {}\n}\n", "comment")


def JT_punctuation_operator() -> None:
    """
        C-10: an alternative token becomes its punctuator, without the space after `not`; `#if`, a stringifying macro,
        a macro in capitals and an edit that would glue two punctuators are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "bool f(bool a, bool b) { return a and not b; }\n"
    _check("punctuation_operator", text, 1, 35, "bool f(bool a, bool b) { return a && not b; }\n", "and")
    _check("punctuation_operator", text, 1, 39, "bool f(bool a, bool b) { return a and !b; }\n", "not")
    _check("punctuation_operator", "bool f(bool a, bool b) { return g(a or b); }\n", 1, 37, "bool f(bool a, bool b) { return g(a || b); }\n", "function argument")
    for source, line, column, label in (("#if A and B\n#endif\n", 1, 7, "#if"), ("#define S(x) #x\nconst char* f() { return S(a and b); }\n", 2, 30, "stringified"),
                                        ("bool f(bool a, bool b) { return CHECK(a or b); }\n", 1, 41, "macro in capitals"),
                                        ("int f(int a, int b) { return a bitand&b; }\n", 1, 32, "glued punctuators")):
        _check("punctuation_operator", source, line, column, source, label)


def JT_return_parentheses() -> None:
    """
        C-11: the parentheses around a returned value go, one space kept after `return`; `decltype(auto)` and a
        comment inside are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("return_parentheses", "int Get(int value) { return (value); }\n", 1, 30, "int Get(int value) { return value; }\n", "spaced")
    _check("return_parentheses", "int Get(int value) { return(value); }\n", 1, 29, "int Get(int value) { return value; }\n", "glued")
    _check("return_parentheses", "int Get(int value) { return ((value)); }\n", 1, 31, "int Get(int value) { return (value); }\n", "one pair per fix")
    for text, column, label in (("decltype(auto) Get(int value) { return (value); }\n", 41, "decltype(auto)"),
                                ("int Get(int value) { return ( /* c */ value); }\n", 39, "comment")):
        _check("return_parentheses", text, 1, column, text, label)


def JT_float_literal() -> None:
    """
        C-12: digits on both sides of the radix point; a user-defined suffix and a pasted literal are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    _check("float_literal", "double d = 1.;\n", 1, 12, "double d = 1.0;\n", "1.")
    _check("float_literal", "float f = .5f;\n", 1, 11, "float f = 0.5f;\n", ".5f")
    _check("float_literal", "double e = 1.e3;\n", 1, 12, "double e = 1.0e3;\n", "1.e3")
    _check("float_literal", "long double e = 5.L;\n", 1, 17, "long double e = 5.0L;\n", "5.L")
    for text, column, label in (("double e = 1._km;\n", 12, "user-defined suffix"), ("#define F(x) x##1.\n", 17, "pasted")):
        _check("float_literal", text, 1, column, text, label)


def JT_unsafe_code_fix_run() -> None:
    """
        `jccs check --fix --unsafe-fixes` applies the code fixes of the core rules and reaches a file without their
        findings; the heuristic `zero` and `missing_override` review items are fixed too.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("class Shape {\npublic:\n    virtual ~Shape() = default;\n    virtual double area() const = 0;\n};\n\n"
                 "class Circle : public Shape {\npublic:\n    Circle(int r);\n    ~Circle();\n    virtual double area() const override;\n};\n\n"
                 "int* find(int* first, double d, bool b)\n{\n    int x = (int)d;\n    int a = 1, *q = first;\n    if (b == true) {\n        return 0;\n    }\n"
                 "    return x + a > 0 ? q : first;\n}\n")
    result = run_fix({"a.cpp": text}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-ES47", "CPPCORE-C128", "CPPCORE-C46", "CPPCORE-ES49",
                                                                                         "CPPCORE-NL21", "CPPCORE-ES87"), unsafe=True)
    Assertion.eq(result.files["a.cpp"], ("class Shape {\npublic:\n    virtual ~Shape() = default;\n    virtual double area() const = 0;\n};\n\n"
                                         "class Circle : public Shape {\npublic:\n    explicit Circle(int r);\n    ~Circle() override;\n"
                                         "    double area() const override;\n};\n\nint* find(int* first, double d, bool b)\n{\n    int x = static_cast<int>(d);\n"
                                         "    int a = 1;\n    int* q = first;\n    if (b) {\n        return nullptr;\n    }\n    return x + a > 0 ? q : first;\n}\n"), "fixed")
    Assertion(result.converged, "converged")


def JT_google_code_fix_run() -> None:
    """
        The Google code fixes: the safe `punctuation_operator` and `float_literal` with `--fix` alone, the unsafe ones
        (`typedef_to_using`, `return_parentheses`, `split_declaration`, `named_cast`) with `--unsafe-fixes`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("typedef int Number;\n\nNumber Get(Number value, bool a, bool b) {\n  int x = 1, *q = &x;\n  double d = 1.;\n"
                 "  if (a and not b) {\n    return (value);\n  }\n  return *q + int(d);\n}\n")
    codes: tuple[str, ...] = ("CPPGOOGLE-X16", "CPPGOOGLE-L7", "CPPGOOGLE-L8", "CPPGOOGLE-L9", "CPPGOOGLE-L15", "CPPGOOGLE-X3")
    safe = run_fix({"a.cc": text}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",), only=codes)
    Assertion.eq(safe.files["a.cc"], text.replace("1.;", "1.0;").replace("a and not b", "a && !b"), "safe fixes")
    unsafe = run_fix({"a.cc": text}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",), only=codes, unsafe=True)
    Assertion.eq(unsafe.files["a.cc"], ("using Number = int;\n\nNumber Get(Number value, bool a, bool b) {\n  int x = 1;\n  int* q = &x;\n"
                                        "  double d = 1.0;\n  if (a && !b) {\n    return value;\n  }\n  return *q + static_cast<int>(d);\n}\n"), "unsafe fixes")
    Assertion(safe.converged and unsafe.converged, "converged")



def JT_digit_separators() -> None:
    """
        C-13: digit separators every 3 decimal or 4 hexadecimal and binary digits; an octal literal, a user-defined
        suffix, a float whose fraction stays too long and a literal in a directive of a header are left alone; below
        C++14 nothing is reported nor fixed.

        Returns
        ----------
        None
            Nothing.
    """
    limit: dict[str, int] = {"max_digits_without_separator": 7}
    for text, column, expected, label in (
        ("long a = 100000000;\n", 10, "long a = 100'000'000;\n", "decimal"),
        ("long a = 0xFFFFFFFFul;\n", 10, "long a = 0xFFFF'FFFFul;\n", "hexadecimal and suffix"),
        ("long a = 0b1010101010;\n", 10, "long a = 0b10'1010'1010;\n", "binary"),
        ("double a = 1.123456789;\n", 12, "double a = 1.123'456'789;\n", "fraction"),
        ("double a = 12345678.5e3;\n", 12, "double a = 12'345'678.5e3;\n", "integer part of a float with an exponent"),
        ("long a = 1'0000000;\n", 10, "long a = 10'000'000;\n", "separators placed again"),
        ("long a = 012345671;\n", 10, "long a = 012345671;\n", "octal"),
        ("long a = 123456789_km;\n", 10, "long a = 123456789_km;\n", "user-defined suffix"),
        ("double a = 1.123456789e3;\n", 12, "double a = 1.123456789e3;\n", "long fraction with an exponent"),
    ):
        fixed: str = _fix("digit_separators", text, 1, column, limit)
        Assertion.eq(fixed, expected, label)
        Assertion.eq(_fix("digit_separators", fixed, 1, column, limit), fixed, f"{label} (idempotent)")
    header: str = "#if SIZE > 100000000\n#endif\n"
    Assertion.eq(_fix("digit_separators", header, 1, 12, limit, "a.h"), header, "directive of a header")
    result = run_fix({"a.cpp": "long a = 100000000;\n"}, "[rulesets]\ncpp = core\n[addon:cpp]\nstandard = 11\n", (ADDON,), ("cpp",), only=("CPPCORE-NL11",))
    Assertion.eq(result.files["a.cpp"], "long a = 100000000;\n", "C++11")
    safe = run_fix({"a.cpp": "long a = 100000000;\n"}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-NL11",))
    Assertion.eq(safe.files["a.cpp"], "long a = 100'000'000;\n", "safe with proof")
    Assertion.eq(tuple(fix.applicability.value for fix in safe.applied), ("safe",), "applicability")


def JT_token_fixer_gaps() -> None:
    """
        C-45 to C-47 and C-51: `volatile` moved with `const` in one fix, `void` removed across lines and beside a
        comment, both increments of a comma expression, and the namespace comment proven by `same_code`.

        Returns
        ----------
        None
            Nothing.
    """
    _check("move_const", "int volatile b = 1;\n", 1, 5, "volatile int b = 1;\n", "volatile")
    _check("move_const", "int const volatile c = 2;\n", 1, 5, "const volatile int c = 2;\n", "const and volatile in one fix")
    _check("move_const", "int volatile const d = 3;\n", 1, 5, "volatile const int d = 3;\n", "order kept")
    _check("move_const", "int* volatile p = nullptr;\n", 1, 6, "int* volatile p = nullptr;\n", "volatile pointer kept")
    _check("remove_void_parameter", "int G(\n    void);\n", 1, 5, "int G();\n", "newline")
    _check("remove_void_parameter", "int H(void /* nothing */);\n", 1, 5, "int H(/* nothing */);\n", "comment")
    _check("use_preincrement", "void F() {\n  for (;; i++, j++) {}\n}\n", 2, 11, "void F() {\n  for (;; ++i, j++) {}\n}\n", "left of a comma")
    _check("use_preincrement", "void F() {\n  for (;; i++, j++) {}\n}\n", 2, 16, "void F() {\n  for (;; i++, ++j) {}\n}\n", "right of a comma")
    _check("use_preincrement", "int F() {\n  return (i++, j++);\n}\n", 2, 15, "int F() {\n  return (i++, j++);\n}\n", "value of the comma used")
    _check("namespace_comment", "namespace a {\nint x;\n}  // namespace b\n", 3, 1, "namespace a {\nint x;\n}  // namespace a\n", "corrected comment")

def _parameter_at(text: str, line: int, name: str) -> int:
    """
        Column of a parameter name on a line (the position of a `CPPCORE-F16` diagnostic).

        Parameters
        ----------
        text : str
            The C++ text.
        line : int
            1-based line.
        name : str
            The parameter name, followed by `)`, `,` or ` =` on that line.

        Returns
        ----------
        int
            1-based column.
    """
    row: str = text.split("\n")[line - 1]
    for end in (")", ",", " ="):
        position: int = row.find(f" {name}{end}")
        if position >= 0:
            return position + 2
    raise ValueError(f"no parameter {name!r} on line {line}")


def JT_const_reference_parameter() -> None:
    """
        C-31: an expensive parameter passed by value becomes `const T&` in the definition and in the declarations of the
        file (`const` kept when present); refused when the body may write to it, the function may be virtual, is a
        template, is overloaded or used other than by a call, a member defined out of class without its declaration,
        and a parameter with a comment.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, name, expected, label in (
        ("int length(std::string name, int extra)\n{\n    return static_cast<int>(name.size()) + extra;\n}\n", 1, "name",
         "int length(const std::string& name, int extra)\n{\n    return static_cast<int>(name.size()) + extra;\n}\n", "definition"),
        ("int f(std::string s);\n\nint f(std::string s)\n{\n    return s.empty() ? 0 : 1;\n}\n", 3, "s",
         "int f(const std::string& s);\n\nint f(const std::string& s)\n{\n    return s.empty() ? 0 : 1;\n}\n", "declaration too"),
        ("int f(const std::vector<int> v)\n{\n    return v[0];\n}\n", 1, "v", "int f(const std::vector<int>& v)\n{\n    return v[0];\n}\n", "already const"),
        ("struct A {\n    int f(std::string s);\n};\n\nint A::f(std::string s)\n{\n    return s.empty();\n}\n", 5, "s",
         "struct A {\n    int f(const std::string& s);\n};\n\nint A::f(const std::string& s)\n{\n    return s.empty();\n}\n", "member"),
    ):
        _check("const_reference_parameter", text, line, _parameter_at(text, line, name), expected, label)
    for text, line, name, label in (
        ("void f(std::string s)\n{\n    s = \"x\";\n}\n", 1, "s", "assignment"),
        ("void f(std::string s)\n{\n    s += \"x\";\n}\n", 1, "s", "compound assignment"),
        ("void f(std::string s)\n{\n    s.push_back('x');\n}\n", 1, "s", "mutating member"),
        ("void f(std::vector<int> v)\n{\n    v[0] = 1;\n}\n", 1, "v", "write through a subscript"),
        ("void f(std::istream& in, std::string s)\n{\n    std::getline(in, s);\n}\n", 1, "s", "getline"),
        ("struct A {\n    virtual int f(std::string s) { return s.empty(); }\n};\n", 2, "s", "virtual"),
        ("template <typename T>\nint f(std::string s, T t)\n{\n    return s.empty();\n}\n", 2, "s", "template"),
        ("int f(int x);\n\nint f(std::string s)\n{\n    return s.empty();\n}\n", 3, "s", "overload"),
        ("int f(std::string s)\n{\n    return s.empty();\n}\n\nauto p = &f;\n", 1, "s", "address taken"),
        ("int A::f(std::string s)\n{\n    return s.empty();\n}\n", 1, "s", "member without its declaration"),
        ("int f(std::string /* copy */ s)\n{\n    return s.empty();\n}\n", 1, "s", "comment"),
    ):
        _check("const_reference_parameter", text, line, _parameter_at(text, line, name), text, label)


# A header, its source file and a user of it: two expensive parameters passed by value.
GREETER: dict[str, str] = {
    "include/greeter.h": ("#pragma once\n#include <string>\n\nnamespace text {\n\nclass Greeter {\npublic:\n    std::string greet(std::string name) const;\n};\n\n"
                          "int length(std::string word, int extra);\n\n}\n"),
    "src/greeter.cpp": ("#include \"greeter.h\"\n\nnamespace text {\n\nstd::string Greeter::greet(std::string name) const\n{\n    return \"hello \" + name;\n}\n\n"
                        "int length(std::string word, int extra)\n{\n    return static_cast<int>(word.size()) + extra;\n}\n\n}\n"),
    "src/main.cpp": "#include \"greeter.h\"\n\nint main()\n{\n    text::Greeter greeter;\n\n    return text::length(greeter.greet(\"you\"), 1);\n}\n",
}


def JT_const_reference_parameter_project() -> None:
    """
        C-31 with `jccs check --fix --unsafe-fixes`: the declarations of a header change with their definitions, as one
        multi-file fix; a second run changes nothing; a function whose address another file takes is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    result = run_fix(GREETER, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-F16",), unsafe=True)
    Assertion.eq(result.files["include/greeter.h"], GREETER["include/greeter.h"].replace("std::string name", "const std::string& name")
                 .replace("std::string word", "const std::string& word"), "header")
    Assertion.eq(result.files["src/greeter.cpp"], GREETER["src/greeter.cpp"].replace("std::string name", "const std::string& name")
                 .replace("std::string word", "const std::string& word"), "source")
    Assertion.eq(result.files["src/main.cpp"], GREETER["src/main.cpp"], "user unchanged")
    again = run_fix(dict(result.files), "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-F16",), unsafe=True)
    Assertion.eq(len(again.applied), 0, "idempotent")
    pointer: dict[str, str] = dict(GREETER, **{"src/main.cpp": "#include \"greeter.h\"\n\nint main()\n{\n    auto f = &text::length;\n\n    return f(\"you\", 1);\n}\n"})
    refused = run_fix(pointer, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-F16",), unsafe=True)
    Assertion("int length(std::string word, int extra);" in refused.files["include/greeter.h"], "address taken in another file")
    Assertion("const std::string& name" in refused.files["include/greeter.h"], "the other function is fixed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the code fixers of plan 28 (jccs_cpp.fixers.declarations, jccs_cpp.fixers.expressions, use_nullptr), with the
# multi-file `const_reference_parameter` (C-31).
JTT_CPP_UNITS_CodeFixers: JarTest = JarTest()
JTT_CPP_UNITS_CodeFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_CodeFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_CodeFixers))
