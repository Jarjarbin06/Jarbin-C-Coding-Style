from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit

from ..helpers import analyse, corpus, kinds, suite_exit_code


def _one(unit: CppUnit, kind: str) -> CppNode:
    """
        The only node of a kind of a unit.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        kind : str
            The kind.

        Returns
        ----------
        CppNode
            The node.
    """
    found: list[CppNode] = kinds(unit, kind)
    Assertion.eq(len(found), 1, f"one {kind}")
    return found[0]


def _names(unit: CppUnit, kind: str) -> list[str]:
    """
        Names of the nodes of a kind.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        kind : str
            The kind.

        Returns
        ----------
        list[str]
            The names.
    """
    return [str(node.fields.get("name")) for node in kinds(unit, kind)]


def JT_corpus_without_errors() -> None:
    """
        Every file of the valid corpus (C++11 to C++23) parses without an error node and without the internal fallback.

        Returns
        ----------
        None
            Nothing.
    """
    for name, content in corpus().items():
        unit: CppUnit = analyse(content, name)
        Assertion.eq([(node.line, node.fields.get("reason")) for node in unit.errors], [], f"{name}: error nodes")
        Assertion.eq((unit.fallback, unit.confidence), ("", "full"), f"{name}: fallback")


def JT_namespaces_and_top_level() -> None:
    """
        Named, nested, inline and unnamed namespaces, namespace aliases, `extern "C"`, using-directives and
        declarations, alias declarations, typedefs, `static_assert` and module declarations.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "namespace a::b { inline namespace v1 { int x; } }\nnamespace { int y; }\nnamespace fs = std::filesystem;\n"
        "extern \"C\" { void c(void); }\nextern \"C\" int d();\nusing namespace std;\nusing std::string;\nusing enum Color;\n"
        "using Map = std::map<int, int>;\ntypedef unsigned long ulong, *pulong;\nstatic_assert(sizeof(int) == 4, \"int\");\n"
    )
    namespaces: list[CppNode] = kinds(unit, "namespace_definition")
    Assertion.eq([(node.fields["name"], node.fields["inline"], node.fields["unnamed"]) for node in namespaces],
                 [("a::b", False, False), ("v1", True, False), ("", False, True)], "namespaces")
    Assertion.eq(_names(unit, "alias_declaration"), ["fs", "Map"], "aliases")
    Assertion.eq([node.fields["language"] for node in kinds(unit, "linkage_specification")], ["C", "C"], "linkage")
    Assertion.eq(_names(unit, "using_directive"), ["std"], "using-directive")
    Assertion.eq([(node.fields["name"], node.fields["enum"]) for node in kinds(unit, "using_declaration")], [("std::string", False), ("Color", True)], "using")
    Assertion.eq(_one(unit, "typedef").fields["names"], ("ulong", "pulong"), "typedef names")
    Assertion.eq(len(kinds(unit, "static_assert")), 1, "static_assert")
    modules: CppUnit = analyse("export module shapes.core;\nimport std;\nimport <vector>;\nexport int f();\n")
    Assertion.eq([(node.kind, node.fields["name"], node.fields["exported"]) for node in kinds(modules, "module_declaration", "import_declaration")],
                 [("module_declaration", "shapes.core", True), ("import_declaration", "std", False), ("import_declaration", "<vector>", False)], "modules")
    Assertion.eq(modules.errors, (), "modules parse")


def JT_classes() -> None:
    """
        Classes, structs and unions: bases with access and `virtual`, access specifiers, members with in-class
        initialisers and bit-fields, nested types, friends, `final`, forward declarations.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "class Fwd;\nclass Derived final : public Base, virtual protected Other<int> {\n  int a_ = 1;\n  unsigned b_ : 3;\n"
        "public:\n  struct Nested { int z; };\n  friend class Fwd;\n  friend void swap(Derived&, Derived&);\n  static constexpr int kMax = 3;\n"
        "  int& ref_;\n};\nunion U { int i; float f; };\nstruct { int q; } anonymous;\n"
    )
    derived: CppNode = next(node for node in kinds(unit, "class_definition") if node.fields["name"] == "Derived")
    Assertion.eq((derived.fields["key"], derived.fields["final"], derived.fields["bases"]), ("class", True, ("Base", "Other<int>")), "head")
    Assertion.eq([(node.fields["access"], node.fields["virtual"]) for node in kinds(unit, "base_specifier")], [("public", False), ("protected", True)], "bases")
    fields: list[CppNode] = [node for node in derived.children if node.kind == "field_declaration"]
    Assertion.eq([(node.fields["name"], node.fields["access"]) for node in fields], [("a_", "private"), ("b_", "private"), ("kMax", "public"), ("ref_", "public")],
                 "fields and access")
    Assertion.eq([declarator.fields["bitfield"] for node in fields for declarator in node.children if declarator.kind == "declarator"],
                 [False, True, False, False], "bit-field")
    Assertion.eq([node.fields["name"] for node in kinds(unit, "friend_declaration")], ["Fwd", "swap"], "friends")
    Assertion.eq(_names(unit, "class_declaration"), ["Fwd"], "forward declaration")
    Assertion.eq([node.fields["key"] for node in kinds(unit, "class_definition")], ["class", "struct", "union", "struct"], "keys")
    Assertion.eq(_one(unit, "variable_declaration").fields["name"], "anonymous", "declarator after a class body")


def JT_functions() -> None:
    """
        Function roles and specifiers: constructors with initialiser lists, destructors, conversion functions,
        operators, literal operators, `= default`, `= delete`, `= 0`, `override`, `final`, cv and ref qualifiers,
        `noexcept`, trailing return types, out-of-class definitions, function-try-blocks.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "class W : public B {\npublic:\n  explicit W(int x) : B(x), x_{x} {}\n  ~W() override = default;\n  W(const W&) = delete;\n"
        "  operator bool() const noexcept;\n  W& operator=(W&&) & noexcept;\n  virtual void f() = 0;\n  void g() final;\n"
        "  auto h() const -> int;\n  int x_;\n};\nW::W(int, int) try : x_(0) {} catch (...) {}\nint W::*p = nullptr;\n"
        "long double operator\"\"_km(long double v) { return v; }\nvoid W::g() {}\n"
    )
    roles: list[tuple[str, str]] = [(str(node.fields["name"]), str(node.fields["role"])) for node in kinds(unit, "function_definition", "function_declaration")]
    Assertion.eq(roles, [("W", "constructor"), ("~W", "destructor"), ("W", "constructor"), ("operator bool", "conversion"), ("operator=", "operator"),
                         ("f", "method"), ("g", "method"), ("h", "method"), ("W", "constructor"), ("operator\"\"_km", "literal_operator"), ("g", "method")],
                 "roles")
    functions: dict[str, CppNode] = {f"{node.fields['name']}/{index}": node for index, node in enumerate(kinds(unit, "function_definition", "function_declaration"))}
    Assertion(functions["~W/1"].fields["override"] and functions["~W/1"].fields["default"], "override = default")
    Assertion(functions["W/2"].fields["delete"] and functions["f/5"].fields["pure"] and functions["f/5"].fields["virtual"], "delete, pure, virtual")
    Assertion(functions["operator bool/3"].fields["const"] and functions["operator bool/3"].fields["noexcept"], "const noexcept")
    Assertion.eq(functions["operator=/4"].fields["ref_qualifier"], "&", "ref-qualifier")
    Assertion(functions["g/6"].fields["final"] and functions["h/7"].fields["trailing_return"] == "int", "final, trailing return")
    Assertion.eq([node.fields["name"] for node in kinds(unit, "member_initializer")], ["B", "x_", "x_"], "member initializers")
    Assertion.eq(len(functions["W/8"].fields["catches"]), 1, "function-try-block")
    Assertion.eq((functions["g/10"].fields["member_of"], functions["g/10"].fields["qualified_name"]), ("W", "W::g"), "out-of-class")
    Assertion.eq(unit.errors, (), "no error")


def JT_templates() -> None:
    """
        Template parameters (type, non-type, template, constrained, packs, defaults), requires-clauses, concepts,
        explicit specialisations and instantiations, `>>` closing two lists.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "template <typename T, int N = 3, template <class> class C, std::integral I, typename... Ts>\n  requires (N > 0)\n"
        "struct S {};\ntemplate <> struct S<int, 1, Box, long> {};\ntemplate class std::vector<int>;\nextern template class std::vector<long>;\n"
        "template <class T> concept Small = sizeof(T) <= 4;\nstd::map<int, std::vector<std::pair<int, int>>> m;\n"
    )
    parameters: list[CppNode] = kinds(unit, "template_parameter")
    Assertion.eq([(node.fields["name"], node.fields["parameter_kind"], node.fields["pack"], node.fields["default"]) for node in parameters[:5]],
                 [("T", "type", False, False), ("N", "non_type", False, True), ("C", "template", False, False), ("I", "constrained", False, False),
                  ("Ts", "type", True, False)], "parameters")
    Assertion.eq(len(kinds(unit, "requires_clause")), 1, "requires-clause")
    declarations: list[CppNode] = kinds(unit, "template_declaration")
    Assertion.eq([node.fields["specialisation"] for node in declarations], [False, True, False], "specialisation")
    Assertion.eq([node.fields["extern"] for node in kinds(unit, "explicit_instantiation")], [False, True], "instantiations")
    Assertion.eq(_names(unit, "concept_definition"), ["Small"], "concept")
    Assertion.eq([node.fields["template"] for node in kinds(unit, "template_id")][-3:], ["map", "vector", "pair"], "template ids")
    variable: CppNode = kinds(unit, "variable_declaration")[-1]
    Assertion.eq(variable.fields["type"], "std::map<int, std::vector<std::pair<int, int>>>", ">> closes two lists")
    Assertion.eq([node for node in kinds(unit, "binary") if node.fields["operator"] == ">>"], [], "no shift")
    Assertion.eq(unit.errors, (), "no error")


def JT_enumerations() -> None:
    """
        Scoped and unscoped enumerations, underlying types, opaque declarations, enumerators with values.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse("enum class E : unsigned char { kA, kB = 3, };\nenum Plain { A, B };\nenum class Opaque : int;\nenum Plain p = A;\n")
    enums: list[CppNode] = kinds(unit, "enum_definition")
    Assertion.eq([(node.fields["name"], node.fields["scoped"], node.fields["underlying"], node.fields["opaque"]) for node in enums],
                 [("E", True, "unsigned char", False), ("Plain", False, "", False), ("Opaque", True, "int", True)], "enumerations")
    Assertion.eq([(node.fields["name"], node.fields["value"] is not None) for node in kinds(unit, "enumerator")],
                 [("kA", False), ("kB", True), ("A", False), ("B", False)], "enumerators")
    Assertion.eq(unit.errors, (), "no error")


def JT_variables() -> None:
    """
        Several declarators, initialisers `=`, `()` and `{}`, structured bindings, pointers and references, arrays,
        function pointers, `constexpr`, `constinit`, `thread_local`, `inline`, `static`, and `T x();` as a function.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "static constexpr int a = 1, *b = nullptr, c[3] = {1, 2, 3};\nthread_local std::string s(\"x\");\nconstinit inline int d{4};\n"
        "int (*fp)(int) = nullptr;\nWidget w();\nvoid f() { auto [x, y] = pair; const auto& [k, v] = map; Foo f(a, b); Foo g(int); }\n"
    )
    declarators: list[CppNode] = kinds(unit, "declarator")
    Assertion.eq([(node.fields["name"], node.fields["pointer"], node.fields["array"]) for node in declarators[:3]], [("a", "", False), ("b", "*", False),
                                                                                                                    ("c", "", True)], "declarators")
    Assertion.eq([node.fields["initializer"].fields["style"] for node in declarators[:6]], ["=", "=", "=", "()", "{}", "="], "initializer styles")
    Assertion.eq(kinds(unit, "variable_declaration")[0].fields["specifiers"], frozenset({"static", "constexpr"}), "specifiers")
    Assertion(declarators[5].fields["function_pointer"], "function pointer")
    Assertion.eq(_names(unit, "function_declaration"), ["w", "g"], "T x(); and T g(int); are functions")
    Assertion.eq([node.fields["bindings"] for node in declarators if node.fields["bindings"]], [("x", "y"), ("k", "v")], "structured bindings")
    Assertion.eq([node.fields["name"] for node in declarators if node.fields["name"] == "f"], ["f"], "Foo f(a, b) is a variable")
    Assertion.eq(unit.errors, (), "no error")


def JT_statements() -> None:
    """
        Every statement: if with init and `constexpr`, `if consteval`, else-if chains, range-for with init, for,
        while, do, switch with case, default and labels, goto, try/catch, return, `co_return`, break, continue.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "int f(int n) {\n  if (auto x = g(); x > 0) return x;\n  if constexpr (N > 1) {} else {}\n  if consteval { return 1; }\n"
        "  if (a) b(); else if (c) d(); else e();\n  for (int i = 0; i < n; ++i) continue;\n  for (std::vector v{1}; auto& x : v) break;\n"
        "  for (;;) {}\n  while (n--) {}\n  do { n++; } while (n < 3);\n  switch (n) { case 1: case 2: break; default: [[fallthrough]]; }\n"
        "again:\n  goto again;\n  try { throw 1; } catch (const std::exception& e) {} catch (...) {}\n  return n;\n}\n"
        "Task t() { co_return; }\n"
    )
    ifs: list[CppNode] = kinds(unit, "if")
    Assertion.eq([(node.fields["constexpr"], node.fields["consteval"], node.fields["init"] is not None) for node in ifs],
                 [(False, False, True), (True, False, False), (False, True, False), (False, False, False), (False, False, False)], "if")
    Assertion.eq(len(kinds(unit, "else")), 3, "else branches")
    Assertion.eq([node.kind for node in kinds(unit, "for_statement", "range_for_statement", "while_statement", "do_statement")],
                 ["for_statement", "range_for_statement", "for_statement", "while_statement", "do_statement"], "loops")
    Assertion(kinds(unit, "range_for_statement")[0].fields["init"] is not None, "range-for init")
    Assertion.eq([len(kinds(unit, kind)) for kind in ("switch", "case", "default", "label", "goto", "try", "catch", "co_return")],
                 [1, 2, 1, 1, 1, 1, 2, 1], "other statements")
    Assertion.eq([node.fields["names"] for node in kinds(unit, "attribute")], [("fallthrough",)], "attribute on an empty statement")
    Assertion.eq(unit.errors, (), "no error")


def JT_expressions() -> None:
    """
        Lambdas, `new` and `delete`, named, C-style and functional casts, fold expressions, requires-expressions,
        braced and designated initialisers, calls, member access, the conditional operator, alternative operators.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "void f() {\n  auto l = [=, &r, this, x = 1]<typename T>(T a) mutable noexcept -> int { return a; };\n"
        "  int* p = new int[n]{};\n  delete[] p;\n  auto q = ::new (buffer) Foo(1);\n  double d = (double)i + static_cast<double>(j) + int(k) + unsigned{m};\n"
        "  auto s = (args + ...);\n  bool ok = requires { x.y(); };\n  Point pt{.x = 1, .y = 2};\n  obj->call(a).member[3]++;\n"
        "  r = c ? a : b;\n  ok = not a and b or c;\n  std::string{\"x\"};\n}\n"
    )
    lam: CppNode = _one(unit, "lambda")
    Assertion.eq((lam.fields["default_capture"], lam.fields["captures"], lam.fields["mutable"], lam.fields["template"], lam.fields["trailing_return"]),
                 ("=", ("&r", "this", "x=1"), True, True, "int"), "lambda")
    Assertion.eq([(node.fields["type"], node.fields["array"], node.fields["placement"]) for node in kinds(unit, "new_expression")],
                 [("int", True, False), ("Foo", False, True)], "new")
    Assertion.eq([node.fields["array"] for node in kinds(unit, "delete_expression")], [True], "delete")
    Assertion.eq([(node.fields["style"], node.fields["operator"], node.fields["type"]) for node in kinds(unit, "cast")],
                 [("c_style", "", "double"), ("named", "static_cast", "double"), ("functional", "", "int"), ("functional", "", "unsigned")], "casts")
    Assertion.eq([node.fields.get("fold") for node in kinds(unit, "binary") if node.fields.get("fold")], [True], "fold")
    Assertion.eq([node.fields["expression"] for node in kinds(unit, "requires_clause")], [True], "requires-expression")
    Assertion.eq(len(kinds(unit, "conditional")), 1, "conditional")
    Assertion.eq([node.fields["operator"] for node in kinds(unit, "binary") if node.fields["operator"] in ("&&", "||")], ["||", "&&"], "alternative operators")
    Assertion.eq([node.fields["name"] for node in kinds(unit, "call")], ["call"], "member call")
    Assertion.eq([node.fields["type"] for node in kinds(unit, "braced_init") if node.fields["type"]], ["std::string"], "typed braced init")
    Assertion.eq(unit.errors, (), "no error")


def JT_ambiguities() -> None:
    """
        Declaration or expression ([stmt.ambig]: `x * y;` can be a declaration, so it is one), `<` as template list or
        less-than, casts or parenthesised expressions, as plan 24 section 5.4 decides them.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "struct Known {};\nvoid f() {\n  Known * a;\n  x * y;\n  Unknown* p = get();\n  a < b;\n  if (a < b && c > d) {}\n"
        "  foo<int>(1);\n  (Known)x;\n  (x) * y;\n  Known(z);\n  std::cout << \"x\";\n}\n"
    )
    statements: list[CppNode] = [node for node in kinds(unit, "block")[0].children]
    Assertion.eq([node.kind for node in statements], ["variable_declaration", "variable_declaration", "variable_declaration", "expression_statement",
                                                      "if", "expression_statement", "expression_statement", "expression_statement",
                                                      "expression_statement", "expression_statement"], "statement kinds")
    Assertion.eq([node.fields["template"] for node in kinds(unit, "template_id")], ["foo"], "template list only after foo")
    Assertion.eq([node.fields["style"] for node in kinds(unit, "cast")], ["c_style"], "(Known)x is a cast, (x) * y is not")
    Assertion.eq(unit.errors, (), "no error")


def JT_alternative_tokens_and_conditions() -> None:
    """
        An alternative token (`and`, `bitand`, `or`, `not_eq`, `xor`) after a name is an operator, never a pointer
        operator, and a condition declaration that starts with a name needs one `=` or `{}` initialiser: `a and b`,
        `a & b` and `a * b` in a condition are expressions. `int and_x`, `T&& m = make()`, `T* p = nullptr` in a
        condition and an init-statement without initialiser stay declarations.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "struct T {};\nT make();\nvoid f(int a, int b) {\n  int and_x = 1;\n  T&& m = make();\n  a and b;\n  a bitand b;\n"
        "  if (a and b) b = 2;\n  if (a bitand b) {}\n  if (a & b) {}\n  if (a * b) {}\n  while (a not_eq b) {}\n  switch (a xor b) {}\n"
        "  if (a or b) {}\n  for (; a and b;) {}\n  for (; a * b;) {}\n  if (a and b; a) {}\n"
        "  if (T* p = nullptr) {}\n  if (T* p; p) {}\n  if (auto v{a}; v) {}\n  for (; T* p = nullptr;) {}\n}\n"
    )
    Assertion.eq([(node.line, node.fields["names"], bool(node.fields.get("condition"))) for node in kinds(unit, "variable_declaration")],
                 [(4, ("and_x",), False), (5, ("m",), False), (18, ("p",), True), (19, ("p",), True), (20, ("v",), True), (21, ("p",), True)],
                 "declarations")
    Assertion.eq([(node.line, node.fields["operator"]) for node in kinds(unit, "binary") if node.fields["operator"] != "="],
                 [(6, "&&"), (7, "&"), (8, "&&"), (9, "&"), (10, "&"), (11, "*"), (12, "!="), (13, "^"), (14, "||"), (15, "&&"), (16, "*"),
                  (17, "&&")], "expressions")
    Assertion.eq(unit.errors, (), "no error")


def JT_macros_and_attributes() -> None:
    """
        Unknown all-caps macros: invocations at namespace and class scope (with a body for test macros), macro
        specifiers before a class name or a declaration; standard, `alignas`, GNU and `__declspec` attributes.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "Q_DECLARE_METATYPE(Foo)\nTEST(Suite, Name) { EXPECT_EQ(1, 1); }\nclass EXPORT_API Widget { Q_OBJECT\npublic:\n  DISALLOW_COPY(Widget);\n};\n"
        "API void f();\n[[nodiscard, gnu::pure]] int g();\nalignas(16) char buffer[16];\n__attribute__((noreturn)) void die();\n"
        "__declspec(dllexport) int h();\n"
    )
    Assertion.eq([(node.fields["name"], node.fields["body"] is not None) for node in kinds(unit, "macro_invocation")],
                 [("Q_DECLARE_METATYPE", False), ("TEST", True), ("Q_OBJECT", False), ("DISALLOW_COPY", False)], "invocations")
    Assertion.eq(_names(unit, "macro_specifier"), ["EXPORT_API", "API"], "specifiers")
    Assertion.eq([(node.fields["style"], node.fields["names"]) for node in kinds(unit, "attribute")],
                 [("standard", ("nodiscard", "gnu::pure")), ("alignas", ()), ("gnu", ("noreturn",)), ("declspec", ("dllexport",))], "attributes")
    Assertion.eq(unit.errors, (), "no error")


def JT_export_macros() -> None:
    """
        Declarations prefixed by export macros parse (plan 37, HARDEN-26, the fmt field case): a macro before
        `template`, `namespace`, `using`, `static_assert` and `extern template` becomes a `macro_invocation` followed by
        the declaration; a run of macros before a function (`FMT_NORETURN FMT_API void f();`) are macro specifiers; a
        macro before a block-scope declaration with `auto` or a type keyword makes it a declaration.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "FMT_EXPORT template <typename Context> class dynamic_format_arg_store {\n public:\n  int size() const;\n};\n"
        "FMT_EXPORT struct format_context;\nFMT_API void vprint(int fd);\nFMT_NORETURN FMT_API void assert_fail(const char* file, int line);\n"
        "FMT_EXPORT namespace literals {\nint answer();\n}\nFMT_EXPORT using string_view = const char*;\n"
        "FMT_EXPORT extern template int parse<int>(int);\nFMT_EXPORT static_assert(sizeof(int) == 4, \"int\");\n"
        "int f()\n{\n  FMT_INDETERMINATE auto buf = 1;\n  FMT_CONSTEXPR int size = 2;\n  return buf + size;\n}\n"
    )
    Assertion.eq(unit.errors, (), "no error")
    Assertion.eq(_names(unit, "macro_invocation"), ["FMT_EXPORT"] * 5, "macros before a declaration keyword")
    Assertion.eq(_names(unit, "macro_specifier"), ["FMT_EXPORT", "FMT_API", "FMT_NORETURN", "FMT_API", "FMT_INDETERMINATE", "FMT_CONSTEXPR"],
                 "macro specifiers")
    Assertion("dynamic_format_arg_store" in _names(unit, "class_definition"), "exported class template")
    Assertion.eq([name for name in _names(unit, "variable_declaration") if name in ("buf", "size")], ["buf", "size"], "block declarations")
    statement: CppUnit = analyse("int f(int x)\n{\n  LOG(x);\n  return x;\n}\n")
    Assertion.eq(statement.errors, (), "a macro call statement is still an expression")


def JT_recovery() -> None:
    """
        A region the grammar cannot parse becomes one error node that ends at its `;`, after its balanced block, or
        before the `}` of the enclosing scope; the next declaration is still parsed; a truncated file keeps what it
        holds; deep nesting becomes one error node.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse("int a = ;\nint b;\nvoid f( { x; }\nint c;\nnamespace n { int = 3; int d; }\nint e;\n")
    Assertion.eq([node.fields["name"] for node in kinds(unit, "variable_declaration")], ["b", "c", "d", "e"], "declarations after errors")
    Assertion.eq(len(unit.errors), 3, "three error nodes")
    Assertion.eq(unit.confidence, "partial", "confidence")
    statements: CppUnit = analyse("void g() {\n  x = = 1;\n  y = 2;\n  if (z) { w = ; }\n  return;\n}\n")
    Assertion.eq([node.kind for node in kinds(statements, "block")[0].children], ["error", "expression_statement", "if", "return"], "statement recovery")
    truncated: CppUnit = analyse("namespace n {\nclass C {\n  void f() {\n    int x = 1;\n")
    Assertion.eq(([node.kind for node in kinds(truncated, "namespace_definition", "class_definition", "function_definition", "variable_declaration")]),
                 ["namespace_definition", "class_definition", "function_definition", "variable_declaration"], "truncated file")
    deep: CppUnit = analyse("void h() { x = " + "(" * 200 + "1" + ")" * 200 + "; y = 2; }\n")
    Assertion.eq((len(deep.errors), deep.fallback), (1, ""), "deep nesting is one error")
    Assertion.eq([node.kind for node in kinds(deep, "block")[0].children], ["error", "expression_statement"], "statement after deep nesting")
    stray: CppUnit = analyse("}\nint ok;\n")
    Assertion.eq((len(stray.errors), _names(stray, "variable_declaration")), (1, ["ok"]), "stray }")


def JT_comments_directives_and_contexts() -> None:
    """
        Comments and directives are nodes of the deepest statement or scope that holds them; tokens and nodes have the
        contexts of plan 24 section 5.5.

        Returns
        ----------
        None
            Nothing.
    """
    unit: CppUnit = analyse(
        "#include \"a.h\"\n// top\nnamespace n {\nclass C {\n  // member\n  int x = 1;\n};\ntemplate <class T> void f(T t) {\n"
        "#ifdef X\n  if (t) { /* inner */ }\n#endif\n  auto l = [] { return 1; };\n}\n}\n"
    )
    Assertion.eq([(node.kind, node.parent.kind) for node in kinds(unit, "comment", "include", "directive")],
                 [("include", "file"), ("comment", "file"), ("comment", "class_definition"), ("directive", "block"), ("comment", "block"),
                  ("directive", "block")], "placement")
    contexts: dict[str, frozenset[str]] = {}
    for token in unit.tokens:
        contexts.setdefault(token.text, unit.token_contexts(token))
    Assertion(contexts["\"a.h\""] >= {"preprocessor", "string", "file_scope"}, "include contexts")
    Assertion(contexts["x"] >= {"class_body", "namespace_scope"} and "file_scope" not in contexts["x"], "member contexts")
    Assertion(contexts["1"] >= {"initializer", "class_body"}, "initializer")
    Assertion(contexts["T"] >= {"template_header"}, "template header")
    Assertion(contexts["t"] >= {"function_header"}, "function header")
    condition_token = next(token for token in unit.tokens if token.text == "t" and token.line == 10)
    Assertion(unit.token_contexts(condition_token) >= {"function_body", "control_header", "condition"}, "condition")
    Assertion(contexts["return"] >= {"lambda_body", "function_body"}, "lambda body")
    Assertion(contexts["// top"] >= {"comment", "file_scope"}, "comment")
    function: CppNode = kinds(unit, "function_definition")[0]
    Assertion(unit.node_contexts(function) >= {"namespace_scope"} and "function_header" not in unit.node_contexts(function), "node contexts")


def JT_standards() -> None:
    """
        `[addon:cpp] standard` drives the analysis: `<=>` and C++20 keywords from C++20, digit separators from C++14.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([node.fields["operator"] for node in kinds(analyse("bool b = x <=> y;"), "binary")], ["<=>"], "C++20")
    Assertion.eq(analyse("int concept = 1;", standard=17).errors, (), "concept is a name in C++17")
    Assertion.eq(analyse("int x = 1'000;", standard=14).errors, (), "separators in C++14")
    Assertion.eq(analyse("int x = 1;", standard=11).standard, 11, "standard recorded")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.parser and jccs_cpp.unit: every area of plan 24 section 5.4, the ambiguities, recovery, contexts.
JTT_CPP_UNITS_Parser: JarTest = JarTest()
JTT_CPP_UNITS_Parser.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Parser.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Parser))
