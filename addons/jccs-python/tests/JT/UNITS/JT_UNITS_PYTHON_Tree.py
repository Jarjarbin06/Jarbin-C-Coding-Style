from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_python.frontend import PythonFrontend
from jccs_python.tree import NODE_KINDS, PythonNode, node_kind_of_class

from ..helpers import analyse, corpus, suite_exit_code


def _kinds(unit: Any) -> list[str]:
    """
        Kinds of every node of a unit, depth first.

        Parameters
        ----------
        unit : Any
            The PythonUnit.

        Returns
        ----------
        list[str]
            The kinds.
    """
    return [node.kind for node in unit.tree.walk()]


def JT_tree_kind_mapping() -> None:
    """
        `ast` classes map to the node kinds of plan 23, section 4.4; the others take the snake_case of their name.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = _kinds(analyse("import os\nfrom a import b\n\nasync def f(x):\n    '''Doc.'''\n    async for i in x:\n        pass\n"
                                      "    while x:\n        return g(None, 1, 's')\n\nclass C:\n    y: int = 1\n\nh = lambda: 0\n"
                                      "try:\n    pass\nexcept E:\n    pass\nmatch h:\n    case 1:\n        pass\nif x:\n    pass\n"))
    for kind in ("file", "import", "import_from", "alias", "function_definition", "docstring", "parameter", "for", "while", "return", "call",
                 "identifier", "constant", "number", "string", "class_definition", "ann_assign", "lambda", "try", "except_handler", "match",
                 "match_case", "match_value", "if"):
        Assertion(kind in kinds, f"kind {kind} in the tree")
    Assertion.eq((node_kind_of_class("AsyncFor"), node_kind_of_class("JoinedStr"), node_kind_of_class("arguments")), ("for", "joined_str", "arguments"), "names")
    Assertion(set(kinds) <= NODE_KINDS, "every kind is in the vocabulary")


def JT_tree_utf8_columns() -> None:
    """
        `ast` columns are UTF-8 byte offsets: they are converted, so nodes start on the right tokens of non-ASCII lines.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("é = 1; x = 'ü'; naïve = é\n")
    assigns: list[PythonNode] = list(unit.tree.descendants("assign"))
    Assertion.eq([(node.first.text, node.column, node.last.text, node.end_column) for node in assigns],
                 [("é", 1, "1", 6), ("x", 8, "'ü'", 15), ("naïve", 17, "é", 26)], "assignments")


def JT_tree_fields() -> None:
    """
        Definitions carry `name`, `async`, `decorators`, `is_method`, `is_public`, `scope` (and `bases`); other nodes
        carry their scalar `ast` fields, operator and context names; no field holds an `ast` object.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("@dataclass(frozen=True)\nclass _Hidden(Base, metaclass=M):\n    def __init__(self):\n        def inner():\n            pass\n"
                        "    @staticmethod\n    async def _run():\n        x += 1\n\ndef public(a):\n    return a is not None\n")
    definitions: dict[str, dict[str, Any]] = {node.fields["name"]: node.fields for node in unit.tree.descendants("function_definition", "class_definition")}
    Assertion.eq(definitions["_Hidden"]["decorators"], ("dataclass(frozen=True)",), "class decorators")
    Assertion.eq(definitions["_Hidden"]["bases"], ("Base",), "bases")
    Assertion.eq((definitions["_Hidden"]["is_public"], definitions["_Hidden"]["scope"]), (False, "module"), "private class")
    Assertion.eq((definitions["__init__"]["is_method"], definitions["__init__"]["is_public"]), (True, False), "method of a private class")
    Assertion.eq((definitions["inner"]["scope"], definitions["inner"]["is_method"], definitions["inner"]["is_public"]), ("function", False, False), "nested")
    Assertion.eq((definitions["_run"]["async"], definitions["_run"]["decorators"]), (True, ("staticmethod",)), "async static method")
    Assertion.eq((definitions["public"]["is_public"], definitions["public"]["async"]), (True, False), "public function")
    Assertion.eq(next(unit.tree.descendants("aug_assign")).fields["op"], "Add", "operator name")
    Assertion.eq(next(unit.tree.descendants("compare")).fields["ops"], ("IsNot",), "comparison names")
    Assertion.eq([node.fields["ctx"] for node in unit.tree.descendants("identifier") if node.fields["name"] == "x"], ["Store"], "context")
    Assertion(all(not hasattr(value, "_fields") for node in unit.tree.walk() for value in node.fields.values()), "no ast object in fields")


def JT_tree_source_order_and_spans() -> None:
    """
        Children are in source order (decorators before the body), first and last tokens span the node, nodes without
        `ast` positions take the span of their children, and empty ones are dropped.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("@deco\ndef f(a, b=2) -> int:\n    with x as y, z:\n        return [i for i in a]\n\ndef g():\n    pass\n")
    function: PythonNode = unit.tree.children[0]
    Assertion.eq([child.kind for child in function.children], ["identifier", "arguments", "identifier", "with"], "children of f")
    Assertion.eq((function.first.text, function.line, function.last.text, function.end_line), ("def", 2, "]", 4), "span of f")
    arguments: PythonNode = function.children[1]
    Assertion.eq((arguments.first.text, arguments.last.text), ("a", "2"), "arguments span")
    Assertion.eq([(node.first.text, node.last.text) for node in function.descendants("withitem")], [("x", "y"), ("z", "z")], "with items")
    Assertion.eq([(node.first.text, node.last.text) for node in function.descendants("comprehension")], [("i", "a")], "comprehension")
    Assertion.eq([child.kind for child in unit.tree.children[1].children], ["pass"], "no empty arguments node")
    for node in unit.tree.walk():
        Assertion(all(left.first.index <= right.first.index for left, right in zip(node.children, node.children[1:])), f"order under {node.kind}")


def JT_tree_navigation() -> None:
    """
        `walk`, `descendants`, `ancestors` and `nearest` follow the tree; positions come from the tokens.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = analyse("class A:\n    def f(self):\n        for x in y:\n            return x\n")
    returned: PythonNode = next(unit.tree.descendants("return"))
    Assertion.eq(returned.nearest("function_definition").fields["name"], "f", "nearest function")
    Assertion.eq([node.kind for node in returned.ancestors()], ["for", "function_definition", "class_definition", "file"], "ancestors")
    Assertion.eq(returned.nearest("while"), None, "no enclosing while")
    Assertion.eq((returned.line, returned.column, returned.end_line, returned.end_column), (4, 13, 4, 21), "positions")
    Assertion.eq(len(list(unit.tree.descendants())), len(list(unit.tree.walk())) - 1, "descendants exclude the node")
    vocabulary: Any = PythonFrontend.vocabulary
    Assertion.eq(vocabulary.aliases["loop"], frozenset({"for", "while"}), "loop alias")
    Assertion.eq(vocabulary.aliases["import"], frozenset({"import", "import_from"}), "import alias")
    Assertion.eq(vocabulary.node_kinds_of("loop"), frozenset({"for", "while"}), "loop node kinds")
    Assertion.eq((vocabulary.node_kinds_of("switch"), vocabulary.node_kinds_of("case")), (frozenset({"match"}), frozenset({"match_case"})), "match")
    Assertion("fstring_middle" in vocabulary.token_kinds_of("string") and "string" in vocabulary.token_kinds_of("string"), "f-string parts are strings")
    Assertion.eq(vocabulary.token_kinds_of("newline"), frozenset({"newline", "nl"}), "line breaks")
    for name in ("function_definition", "class_definition", "parameter", "identifier", "call", "return", "if", "error", "file"):
        Assertion.eq(vocabulary.node_kinds_of(name), frozenset({name}), f"common node kind {name}")


def JT_tree_empty_and_comment_files() -> None:
    """
        An empty file has a `file` node without tokens; a file of comments has a `file` node over them, no child.

        Returns
        ----------
        None
            Nothing.
    """
    empty: Any = analyse("")
    Assertion.eq((empty.tree.kind, empty.tree.first, empty.tree.children, empty.tokens), ("file", None, [], ()), "empty")
    comments: Any = analyse("# a\n# b\n")
    Assertion.eq((comments.tree.first.text, comments.tree.last.text, comments.tree.children), ("# a", "\n", []), "comments")


def JT_tree_deep_nesting() -> None:
    """
        Deep trees do not exhaust the recursion limit of the builder; nesting the parser refuses is a syntax error.

        Returns
        ----------
        None
            Nothing.
    """
    long_sum: Any = analyse("x = " + " + ".join(["1"] * 5000) + "\n")
    Assertion.eq((long_sum.errors, sum(1 for node in long_sum.tree.walk() if node.kind == "bin_op")), ((), 4999), "5000 terms")
    nested: Any = analyse("x = " + "(" * 300 + "1" + ")" * 300 + "\ny = 2\n")
    Assertion(nested.errors and nested.tree.children[0].kind == "error", "too many parentheses: error node")
    Assertion.eq(nested.tree.children[-1].kind, "assign", "next statement parsed")


def JT_tree_corpus() -> None:
    """
        Every file of the corpus parses without error, every node has tokens and a kind of the vocabulary.

        Returns
        ----------
        None
            Nothing.
    """
    for name, raw in corpus().items():
        unit: Any = analyse(raw, name)
        Assertion.eq(unit.errors, (), f"{name}: errors")
        Assertion(all(node.first is not None and node.first.index <= node.last.index for node in unit.tree.walk()), f"{name}: spans")
        Assertion(set(_kinds(unit)) <= NODE_KINDS, f"{name}: kinds")
    stub: Any = analyse(corpus()["stub.pyi"], "stub.pyi")
    Assertion.eq((stub.source.kind, [node.kind for node in stub.tree.children]), ("python:stub", ["import_from", "class_definition", "function_definition"]), "stub")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.tree: node mapping, UTF-8 columns, fields, order and spans, navigation, deep trees, corpus.
JTT_PYTHON_UNITS_Tree: JarTest = JarTest()
JTT_PYTHON_UNITS_Tree.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Tree.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Tree))
