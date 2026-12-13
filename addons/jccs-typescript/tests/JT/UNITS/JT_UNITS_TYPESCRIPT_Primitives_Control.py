from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.primitives import Layer
from jccs_typescript.primitives.control import ControlFlow, redundant_parentheses
from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, kinds, suite_exit_code
from .JT_UNITS_TYPESCRIPT_Primitives_Functions import details, places, run_primitive


# Every control-flow form, one or two per line.
SAMPLE: str = (
    "if (a) b();\n"
    "if (a) b(); else c();\n"
    "if (a)\n"
    "  b();\n"
    "else if (c) { d(); } else\n"
    "  e();\n"
    "for (;;) x();\n"
    "while (x)\n"
    "  y();\n"
    "do z(); while (q);\n"
    "if (a) { b(); }\n"
    "if (a) {\n"
    "  b();\n"
    "}\n"
    "for (const k in o) { if (!o.hasOwnProperty(k)) continue; use(k); }\n"
    "for (const k in o) { use(k); }\n"
    "for (const k in [1, 2]) {}\n"
    "const arr: number[] = []; for (const i in arr) {}\n"
    "switch (a) { case 1: f(); case 2: break; default: }\n"
    "switch (a) { default: break; case 1: f(); }\n"
    "switch (a) { case 1: if (x) { break; } else { throw e; } case 2: g(); }\n"
    "try { f(); } catch (e) {}\n"
    "try { f(); } catch (e) { /* ignored on purpose */ }\n"
    "if (x = f()) {} while ((y = g())) {}\n"
    "function p() { return (a + b); }\n"
    "function q() { return (\n"
    "  a); }\n"
    "delete (o.p); typeof (x); void (0); typeof (a + b);\n"
    "switch (v) { case (1): break; default: break; }\n"
    "for (const z of (list)) {}\n"
)

# Every check off but the one a test turns on.
OFF: dict[str, Any] = {"require_braces": False}


def JT_control_flow_declaration() -> None:
    """
        typescript:control_flow declares its layer and defaults: braces required, a one-line if allowed, every other
        check off.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: ControlFlow = ControlFlow()
    defaults: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    Assertion.eq(primitive.layer, Layer.SYNTAX, "layer")
    Assertion.eq(defaults, {"require_braces": True, "allow_single_line_if": "if", "block_statement_own_line": False, "for_in": "ignore",
                            "switch_default": "ignore", "fallthrough": "ignore", "empty_catch": "ignore", "assignment_in_condition": "ignore",
                            "unnecessary_parens": "ignore"}, "defaults")


def JT_control_flow_braces() -> None:
    """
        `require_braces` with the Google exemption (a one-line if, `else if`), the core exemption (a body on the header
        line), and none.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE)), [(4, 3), (6, 3), (7, 10), (9, 3), (10, 4)], "google: one-line if only")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, allow_single_line_if="header_line")), [(4, 3), (6, 3), (9, 3)],
                 "core: bodies on the header line")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, allow_single_line_if="none")),
                 [(1, 8), (2, 8), (2, 18), (4, 3), (6, 3), (7, 10), (9, 3), (10, 4), (15, 48)], "no exemption; else if never reported")
    Assertion.eq(details(run_primitive(ControlFlow(), "while (x)\n  y();\n")), ["the body of this while statement is not in braces"], "detail")


def JT_control_flow_blocks_and_loops() -> None:
    """
        `block_statement_own_line` (control blocks only, not function bodies) and the three `for_in` modes (a
        `hasOwnProperty` filter is recognised; arrays are literals or array-typed variables).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, block_statement_own_line=True, **OFF)),
                 [(5, 15), (11, 10), (15, 22), (16, 22), (21, 31), (21, 47), (22, 7), (23, 7)], "control blocks")
    Assertion.eq(run_primitive(ControlFlow(), "function f() { return 1; }\nconst g = () => { return 2; };\n", block_statement_own_line=True, **OFF), [],
                 "function bodies are not control blocks")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, for_in="forbid", **OFF)), [(15, 1), (16, 1), (17, 1), (18, 27)], "forbid")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, for_in="filtered", **OFF)), [(16, 1), (17, 1), (18, 27)], "filtered")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, for_in="not_arrays", **OFF)), [(17, 1), (18, 27)], "arrays")


def JT_control_flow_switch_and_catch() -> None:
    """
        `switch_default` (presence, position, both), `fallthrough` (terminating if/else not reported) and
        `empty_catch` (a comment is enough).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, switch_default="required", **OFF)), [(21, 1)], "missing default")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, switch_default="last", **OFF)), [(20, 14)], "default not last")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, switch_default="required_last", **OFF)), [(20, 14), (21, 1)], "both")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, fallthrough="forbid_non_empty", **OFF)), [(19, 14)], "fallthrough")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, empty_catch="comment", **OFF)), [(22, 14)], "empty catch without a comment")


def JT_control_flow_parentheses() -> None:
    """
        `assignment_in_condition` (double parentheses accepted) and `unnecessary_parens` (the operand positions of the
        guide; a return value on the next line and a lower-precedence operand of typeof keep their parentheses).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, assignment_in_condition="double_parens", **OFF)), [(24, 5)], "assignment")
    Assertion.eq(places(run_primitive(ControlFlow(), SAMPLE, unnecessary_parens="forbid", **OFF)), [(25, 23), (28, 8), (28, 22), (28, 32), (29, 19), (30, 17)],
                 "parentheses")
    unit: TypeScriptUnit = analyse("typeof (a + b);\nfor (const x of (a, b)) {}\nfunction* g() { yield (a, b); }\n")
    Assertion.eq([redundant_parentheses(node) for node in kinds(unit, "parenthesized")], [False, False, False], "needed parentheses")


def JT_control_flow_errors_tolerated() -> None:
    """
        Every check runs on broken code without raising.

        Returns
        ----------
        None
            Nothing.
    """
    broken: str = "if (a\nfor (const k in ) {\nswitch (x) { case : \ntry { } catch (\nwhile (x = ) return (\n"
    found: Any = run_primitive(ControlFlow(), broken, block_statement_own_line=True, for_in="not_arrays", switch_default="required_last",
                               fallthrough="forbid_non_empty", empty_catch="comment", assignment_in_condition="double_parens", unnecessary_parens="forbid")
    Assertion(isinstance(found, list), "no exception on broken code")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.control: typescript:control_flow (plan 27, section 7.5).
JTT_TYPESCRIPT_UNITS_Primitives_Control: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Control.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Control.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Control))
