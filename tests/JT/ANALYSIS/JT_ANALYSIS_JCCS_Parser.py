from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.lexer import tokenize
from sources.analysis.parser import collect_typedef_names, parse_tokens
from sources.analysis.syntax import Node
from sources.enums import NodeKind
from tests.JT.helpers import suite_exit_code


def _parse(source: str, types: tuple[str, ...] = ()) -> tuple[Node, tuple[Node, ...]]:
    """
        Parse a source text.

        Parameters
        ----------
        source : str
            C code.
        types : tuple[str, ...]
            Extra typedef names known before parsing.

        Returns
        ----------
        tuple[Node, tuple[Node, ...]]
            The tree and its error nodes.
    """
    return parse_tokens(tokenize(source), types)


def _kinds(node: Node, kind: NodeKind) -> list[Node]:
    """
        Descendants of a kind.

        Parameters
        ----------
        node : Node
            Root.
        kind : NodeKind
            Wanted kind.

        Returns
        ----------
        list[Node]
            The nodes.
    """
    return list(node.descendants(kind))


# ---------------------------------------------------------------------------
# Top level
# ---------------------------------------------------------------------------

def JT_parser_function_definition() -> None:
    """
        A function definition exposes its name, storage, declarator, parameters and body.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("static int add(int a, char const *b)\n{\n    return a;\n}\n")
    Assertion.eq(len(errors), 0, "valid code produced errors")
    function = tree.children[0]
    Assertion(function.kind is NodeKind.FUNCTION_DEFINITION, "no function definition")
    Assertion.eq(function.name, "add", "invalid function name")
    Assertion.eq(function.fields["storage"], frozenset({"static"}), "invalid storage")
    Assertion.eq(function.fields["return_type"], "int", "invalid return type")
    parameters = function.fields["declarator"].fields["parameters"].fields["parameters"]
    Assertion.eq([parameter.name for parameter in parameters], ["a", "b"], "invalid parameter names")
    Assertion.eq(parameters[1].fields["pointer_depth"], 1, "invalid pointer depth")
    Assertion.eq((function.fields["body"].line, function.fields["body"].end_line), (2, 4), "invalid body span")


def JT_parser_parameter_lists() -> None:
    """
        `()` is empty, `(void)` is void, `...` is variadic.

        Returns
        ----------
        None
            Nothing.
    """
    tree, _ = _parse("int a();\nint b(void);\nint c(int x, ...);\n")
    lists = _kinds(tree, NodeKind.PARAMETER_LIST)
    Assertion.eq([(item.fields["empty"], item.fields["void"], item.fields["variadic"]) for item in lists], [
        (True, False, False), (False, True, False), (False, False, True),
    ], "invalid parameter list flags")


def JT_parser_declarators() -> None:
    """
        Function pointers are not function declarations; prototypes are.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("int (*callback)(int);\nint proto(int);\nint (*get(void))(int);\nchar *const names[3];\n")
    Assertion.eq(len(errors), 0, "valid declarators produced errors")
    declarators = [declaration.fields["declarators"][0] for declaration in tree.children]
    Assertion.eq([(item.name, item.fields["declares_function"]) for item in declarators], [
        ("callback", False), ("proto", True), ("get", True), ("names", False),
    ], "invalid function detection")
    Assertion.eq(declarators[3].fields["suffixes"], ("array",), "invalid array suffix")


def JT_parser_records_and_typedefs() -> None:
    """
        struct/union/enum bodies, bit-fields and typedefs are parsed; typedef names become types.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "typedef struct node_s {\n    int v : 3;\n    struct node_s *next;\n} node_t;\nenum color { RED, GREEN = 2 };\nnode_t *head;\n"
    tree, errors = _parse(source)
    Assertion.eq(len(errors), 0, "valid records produced errors")
    Assertion(tree.children[0].kind is NodeKind.TYPE_DEFINITION, "typedef not recognised")
    record = tree.children[0].fields["type_node"]
    Assertion.eq((record.name, record.fields["has_body"], len(record.fields["fields"])), ("node_s", True, 2), "invalid struct")
    enumerators = _kinds(tree, NodeKind.ENUMERATOR)
    Assertion.eq([item.name for item in enumerators], ["RED", "GREEN"], "invalid enumerators")
    Assertion.eq(tree.children[2].fields["declarators"][0].name, "head", "a typedef name was not usable as type")


def JT_collect_typedef_names() -> None:
    """
        The token-level pre-pass finds typedef names, function pointer typedefs included.

        Returns
        ----------
        None
            Nothing.
    """
    names = collect_typedef_names(tokenize("typedef struct s { int a; } t_s, *t_sp;\ntypedef int (*cmp_fn)(int a, int b);\ntypedef unsigned long ulong;\n"))
    Assertion.eq(names, {"t_s", "t_sp", "cmp_fn", "ulong"}, "invalid typedef names")


def JT_parser_unknown_type_from_project() -> None:
    """
        A type declared in another file is known through the type names given to the parser.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("void f(void)\n{\n    list *it = 0;\n\n    it = it;\n}\n", ("list",))
    Assertion.eq(len(errors), 0, "known type not parsed")
    body = tree.children[0].fields["body"]
    Assertion(body.children[0].kind is NodeKind.DECLARATION, "pointer declaration read as expression")


# ---------------------------------------------------------------------------
# Statements and expressions
# ---------------------------------------------------------------------------

def JT_parser_control_statements() -> None:
    """
        Control statements get CONDITION / FOR_INIT / FOR_UPDATE wrappers; `else if` nests an if in the else.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "void f(int a)\n{\n    for (int i = 0; i < a; i++)\n        a--;\n    if (a)\n        a = 1;\n    else if (a > 2)\n        a = 2;\n    while (a) a--;\n    do { a++; } while (a < 3);\n    switch (a) {\n    case 1:\n        break;\n    default:\n        break;\n    }\n}\n"
    tree, errors = _parse(source)
    Assertion.eq(len(errors), 0, "valid statements produced errors")
    loop = _kinds(tree, NodeKind.FOR_STATEMENT)[0]
    Assertion(loop.fields["init"].kind is NodeKind.FOR_INIT and loop.fields["update"].kind is NodeKind.FOR_UPDATE, "invalid for header")
    Assertion(loop.fields["init"].children[0].kind is NodeKind.DECLARATION, "for init declaration not recognised")
    outer = _kinds(tree, NodeKind.IF_STATEMENT)[0]
    Assertion(outer.fields["alternative"].kind is NodeKind.IF_STATEMENT, "else if not nested in the else")
    Assertion.eq(len(_kinds(tree, NodeKind.CONDITION)), 6, "invalid condition count")
    Assertion.eq(len(_kinds(tree, NodeKind.CASE_STATEMENT)), 2, "invalid case count")


def JT_parser_expression_precedence() -> None:
    """
        Binary operators follow C precedence; assignment and ternary are right-associative.

        Returns
        ----------
        None
            Nothing.
    """
    tree, _ = _parse("void f(void)\n{\n    a = b = c ? d : e ? f : g;\n    x = 1 + 2 * 3 || y && z;\n}\n")
    statements = tree.children[0].fields["body"].children
    first = statements[0].fields["expression"]
    Assertion(first.fields["right"].kind is NodeKind.ASSIGNMENT_EXPRESSION, "assignment not right-associative")
    ternary = first.fields["right"].fields["right"]
    Assertion(ternary.fields["alternative"].kind is NodeKind.CONDITIONAL_EXPRESSION, "ternary not right-associative")
    second = statements[1].fields["expression"].fields["right"]
    Assertion.eq((second.kind, second.fields["operator"]), (NodeKind.LOGICAL_EXPRESSION, "||"), "invalid top operator")
    Assertion.eq(second.fields["left"].fields["right"].fields["operator"], "*", "multiplication does not bind tighter")


def JT_parser_casts_calls_members() -> None:
    """
        Casts, sizeof forms, compound literals, calls, subscripts and member accesses are recognised.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "void f(void)\n{\n    p = (char *)malloc(sizeof(int) * n);\n    q = sizeof *p;\n    r = (struct s){0}.a[1]->b++;\n}\n"
    tree, errors = _parse(source)
    Assertion.eq(len(errors), 0, "valid expressions produced errors")
    Assertion.eq(len(_kinds(tree, NodeKind.CAST_EXPRESSION)), 1, "cast not recognised")
    sizes = _kinds(tree, NodeKind.SIZEOF_EXPRESSION)
    Assertion.eq([item.fields["type"] is not None for item in sizes], [True, False], "invalid sizeof forms")
    Assertion.eq([call.name for call in _kinds(tree, NodeKind.CALL_EXPRESSION)], ["malloc"], "invalid calls")
    Assertion.eq(len(_kinds(tree, NodeKind.COMPOUND_LITERAL)), 1, "compound literal not recognised")
    Assertion.eq([item.fields["operator"] for item in _kinds(tree, NodeKind.MEMBER_EXPRESSION)], ["->", "."], "invalid member accesses")


def JT_parser_type_arguments() -> None:
    """
        A call argument that is only a type is a TYPE_NAME (`offsetof(struct s, f)`, `va_arg(ap, int)`, a known
        typedef; plan 36, POLISH-08); an identifier with the `_t` suffix that is no known typedef, a typedef name that
        starts an expression and a cast stay expressions.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = (
        "void f(int n)\n{\n    a = offsetof(struct s, f);\n    b = va_arg(ap, unsigned long *);\n    c = objs(point_t, n);\n"
        "    d = g(count_t, (int)n, point_t * 2);\n}\n"
    )
    tree, errors = _parse(source, ("point_t",))
    Assertion.eq(len(errors), 0, "type arguments produced errors")
    calls: dict[str, list[NodeKind]] = {call.name: [item.kind for item in call.fields["arguments"]] for call in _kinds(tree, NodeKind.CALL_EXPRESSION)}
    Assertion.eq(calls["offsetof"], [NodeKind.TYPE_NAME, NodeKind.IDENTIFIER], "offsetof arguments")
    Assertion.eq(calls["va_arg"], [NodeKind.IDENTIFIER, NodeKind.TYPE_NAME], "va_arg arguments")
    Assertion.eq(calls["objs"], [NodeKind.TYPE_NAME, NodeKind.IDENTIFIER], "typedef argument")
    Assertion.eq(calls["g"], [NodeKind.IDENTIFIER, NodeKind.CAST_EXPRESSION, NodeKind.BINARY_EXPRESSION], "expressions read as types")
    pointer: Node = _kinds(tree, NodeKind.CALL_EXPRESSION)[1].fields["arguments"][1]
    Assertion.eq(pointer.fields["pointer_depth"], 1, "pointer of a type argument")


def JT_parser_positions() -> None:
    """
        Node positions come from their first and last tokens.

        Returns
        ----------
        None
            Nothing.
    """
    tree, _ = _parse("int x;\n\nint main(void)\n{\n    return x;\n}\n")
    function = tree.children[1]
    Assertion.eq((function.line, function.column, function.end_line, function.end_column), (3, 1, 6, 2), "invalid node span")


# ---------------------------------------------------------------------------
# Error recovery
# ---------------------------------------------------------------------------

def JT_parser_error_recovery_statement() -> None:
    """
        A broken statement becomes an ERROR node and the rest of the function is still parsed.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("int f(void)\n{\n    x = ;\n    MACRO(x) y;\n    return 1;\n}\nint g(void)\n{\n    return 2;\n}\n")
    Assertion.eq(len(errors), 2, "invalid error count")
    Assertion.eq([item.kind for item in tree.children], [NodeKind.FUNCTION_DEFINITION, NodeKind.FUNCTION_DEFINITION], "functions lost")
    body = tree.children[0].fields["body"]
    Assertion.eq([item.kind for item in body.children], [NodeKind.ERROR, NodeKind.ERROR, NodeKind.RETURN_STATEMENT], "invalid recovery")


def JT_parser_error_recovery_top_level() -> None:
    """
        A broken top-level item does not swallow the following functions; failed attempts leave no stale errors.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("int broken(int a\n{\n    return a;\n}\n\nint ok(void)\n{\n    return 0;\n}\n}\n")
    Assertion.eq([item.kind for item in tree.children], [NodeKind.ERROR, NodeKind.FUNCTION_DEFINITION, NodeKind.ERROR], "invalid top-level recovery")
    Assertion.eq(len(errors), 2, "stale error nodes were kept")
    Assertion.eq(tree.children[1].name, "ok", "the valid function was lost")


def JT_parser_project_macros() -> None:
    """
        Macros common in real projects parse without error regions (plan 37, HARDEN-25): a macro giving the return
        type, `extern "C"` blocks, export and calling-convention macros, casts to unknown type names, pointer type
        arguments, macros between strings and statement macros with a body; an invalid item still gives an error.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = (
        'extern "C" {\n'
        "CJSON_PUBLIC(const char *) cJSON_Version(void);\n"
        "}\n"
        "typedef struct hooks { void *(CJSON_CDECL *allocate)(size_t size); } hooks;\n"
        "static void * CJSON_CDECL internal_malloc(size_t size) { return malloc(size); }\n"
        "LUA_API const char *lua_typename(lua_State *L, int t);\n"
        "LUAI_DDEF const lu_byte modes[2] = {0, 1};\n"
        "l_sinline OpCode binopr2op(BinOpr opr) { return (OpCode)opr; }\n"
        "int f(int k)\n"
        "{\n"
        "    double d = (lua_Number)k + ~(Instruction)0;\n"
        "    GCObject *o = cast(GCObject *, p);\n"
        '    printf("%" PRId64 "\\n", LUA_GNAME ".");\n'
        "    cJSON_ArrayForEach(item, array)\n"
        "    {\n"
        "        count++;\n"
        "    }\n"
        "    return 0;\n"
        "}\n"
    )
    tree, errors = _parse(source)
    Assertion.eq(len(errors), 0, "real-project macros gave error regions")
    names: list[str | None] = [node.name for node in _kinds(tree, NodeKind.FUNCTION_DEFINITION)]
    Assertion.eq(names, ["internal_malloc", "binopr2op", "f"], "invalid function names")
    loops: list[Node] = [node for node in _kinds(tree, NodeKind.EXPRESSION_STATEMENT) if node.fields.get("macro_loop")]
    Assertion.eq(len(loops), 1, "the statement macro lost its body")
    Assertion.eq(len(_kinds(tree, NodeKind.CAST_EXPRESSION)), 3, "casts to unknown type names were missed")
    _, refused = _parse("int g(void) { x = ; }\n")
    Assertion.eq(len(refused), 1, "an invalid item was accepted")


def JT_parser_empty_file() -> None:
    """
        An empty file (or one with only directives and comments) gives an empty translation unit.

        Returns
        ----------
        None
            Nothing.
    """
    tree, errors = _parse("#include <a.h>\n/* nothing */\n")
    Assertion.eq((len(tree.children), len(errors)), (0, 0), "invalid empty tree")
    Assertion.eq((tree.line, tree.column), (1, 1), "invalid empty tree position")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/parser.py.
JTT_JCCS_ANALYSIS_Parser: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Parser.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Parser.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Parser))
