import gc

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit, UnitMemo, project_memo, unit_memo

from ..helpers import analyse, corpus, suite_exit_code


def JT_unit_memo_shared() -> None:
    """
        `unit_memo` builds a model once per unit and key and returns the same object afterwards; `unit.nodes` and
        `unit.significant` go through it; an object without memo gets a fresh model each time.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse(corpus()["classes.ts"], "classes.ts")
    Assertion(isinstance(unit.memo, UnitMemo), "the memo is a UnitMemo")
    calls: list[int] = []

    def build() -> list[int]:
        """
            A model that counts its builds.

            Returns
            ----------
            list[int]
                The model.
        """
        calls.append(1)
        return [len(calls)]

    first: list[int] = unit_memo(unit, "test:model", build)
    Assertion(unit_memo(unit, "test:model", build) is first and len(calls) == 1, "built once, shared")
    Assertion(unit.nodes("identifier") is unit.nodes("identifier"), "nodes by kind are memoised")
    Assertion(unit.nodes() is unit.memo["nodes:"], "the walk of the tree is memoised")
    Assertion(unit.significant is unit.significant, "significant tokens are memoised")
    Assertion(unit_memo(object(), "test:model", build) is not unit_memo(object(), "test:model", build), "no memo, no sharing")


def JT_project_memo() -> None:
    """
        `project_memo` keeps the models of one project at a time: shared within a project, rebuilt for another.

        Returns
        ----------
        None
            Nothing.
    """
    class View:
        """
            A stand-in for a project view.
        """

    first: View = View()
    second: View = View()
    model: dict[str, int] = project_memo(first, "test:project", lambda: {"a": 1})
    Assertion(project_memo(first, "test:project", lambda: {"a": 2}) is model, "shared within a project")
    Assertion.eq(project_memo(second, "test:project", lambda: {"a": 3}), {"a": 3}, "rebuilt for another project")


def _live_nodes() -> int:
    """
        Number of `TsNode` objects alive, as the cyclic collector tracks them.

        Returns
        ----------
        int
            The count.
    """
    return sum(1 for item in gc.get_objects() if type(item) is TsNode)


def JT_clear_cuts_cycles() -> None:
    """
        `UnitMemo.clear` (called by JCCS when it releases the unit) drops the models and cuts every parent link:
        the released unit and its tree are freed by reference counting alone, with the cyclic collector off.

        Returns
        ----------
        None
            Nothing.
    """
    enabled: bool = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        baseline: int = _live_nodes()
        unit: TypeScriptUnit = analyse(corpus()["components.tsx"], "components.tsx")
        unit.token_contexts(unit.tokens[-1])
        Assertion(_live_nodes() > baseline and list(unit.tree.walk())[-1].parent is not None, "a tree with parent links")
        unit.memo.clear()
        Assertion.eq((len(unit.memo), unit.memo.tree), (0, None), "models dropped")
        del unit
        Assertion.eq(_live_nodes(), baseline, "the tree is freed without the cyclic collector")
    finally:
        if enabled:
            gc.enable()


def JT_contexts() -> None:
    """
        Code contexts of tokens and nodes, from the memoised spans: file scope, function header and body, arrow body,
        class and interface bodies, namespace and module bodies, control header, condition, initializer, type
        annotation, decorator, JSX, template, comment and string.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("@dec class A { x: number = 1; m(a: string) { if (a) {} } }\ninterface I { y: T }\nnamespace N { const z = () => `t${1}`; }\n"
                 "declare module 'm' { }\n// note\nconst s = 'q';\nfor (const k of ks) {}\n")
    unit: TypeScriptUnit = analyse(text)

    def contexts(wanted: str) -> frozenset[str]:
        """
            Contexts of the first token of a text.

            Parameters
            ----------
            wanted : str
                The token text.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        token = next(token for token in unit.tokens if token.text == wanted)
        return unit.token_contexts(token)

    checks: dict[str, set[str]] = {
        "dec": {"decorator", "file_scope"}, "number": {"class_body", "type_annotation"}, "1": {"class_body", "initializer"},
        "string": {"class_body", "function_header", "type_annotation"}, "if": {"class_body", "function_body"},
        "T": {"interface_body", "type_annotation"}, "z": {"namespace_body"}, "`t${": {"namespace_body", "arrow_body", "template", "string", "initializer"},
        "// note": {"comment", "file_scope"}, "'q'": {"string", "file_scope", "initializer"}, "ks": {"control_header", "for_header", "file_scope"},
    }
    for wanted, expected in checks.items():
        Assertion(expected <= contexts(wanted), f"{wanted!r}: {sorted(expected)} in {sorted(contexts(wanted))}")
    Assertion("file_scope" not in contexts("z"), "no file scope inside a namespace")
    condition: TsNode = next(node for node in unit.tree.walk() if node.kind == "if").fields["condition"]
    Assertion({"condition", "control_header", "function_body"} <= unit.node_contexts(condition), "node contexts")
    module: TsNode = next(node for node in unit.tree.walk() if node.kind == "namespace_declaration" and node.fields["string_name"])
    Assertion("module_body" in unit.offset_contexts(module.fields["body"].start_offset), "module body")


def JT_comment_nodes() -> None:
    """
        Comment, JSDoc and directive nodes are placed in the deepest statement container that holds them, in source
        order.

        Returns
        ----------
        None
            Nothing.
    """
    unit: TypeScriptUnit = analyse("/// <reference path='x' />\n// @ts-nocheck\n/** doc */\nfunction f() {\n  // inner\n  return 1;\n}\nclass A {\n  /* member */\n  x = 1;\n}\n")
    Assertion.eq([node.kind for node in unit.tree.children], ["triple_slash_directive", "directive", "jsdoc", "function_declaration", "class_declaration"],
                 "top-level comments")
    inner: TsNode = next(node for node in unit.tree.walk() if node.kind == "comment" and node.first.text == "// inner")
    Assertion.eq((inner.parent.kind, inner.parent.fields.get("role")), ("block", "function_body"), "comment in a function body")
    member: TsNode = next(node for node in unit.tree.walk() if node.kind == "comment" and node.first.text == "/* member */")
    Assertion.eq(member.parent.kind, "class_declaration", "comment in a class body")
    Assertion.eq([node.fields["directive"] for node in unit.tree.children[:2]], ["reference", "ts-nocheck"], "directive field")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.unit: the memo of plan 27 section 5.10 (shared, released without cycles), contexts and
# comment nodes of section 5.5.
JTT_TYPESCRIPT_UNITS_Memo: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Memo.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Memo.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Memo))
