from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.primitives import Finding, Layer
from jccs_typescript.primitives.expressions import COERCION_CHECKS, ERROR_CHECKS, Builtins, Coercion, Equality, ErrorsThrown

from ..helpers import suite_exit_code
from .JT_UNITS_TYPESCRIPT_Primitives_Functions import details, places, run_primitive


# Calls and constructions of built-ins, one family per line.
BUILTINS: str = (
    "const a = new Array(3); const b = Array(2); const o = new Object(); Object();\n"
    "function f(Array: any) { return new Array(1); }\n"
    "eval('x'); new Function('a'); Function('b'); window.eval('y');\n"
    "parseFloat(s); Number.parseFloat(s); parseInt(s); parseInt(s, 10); parseInt(s, 16); Number.parseInt(s);\n"
    "const e = Error('x'); class MyErr extends Error {} const m = MyErr('y'); const n = new Error('z');\n"
    "new String('x'); String(1); new Boolean(true); Boolean(0);\n"
    "Array.prototype.foo = 1; String.prototype.bar = 2; delete Math.PI; Object.defineProperty(Array.prototype, 'x', {}); window.foo = 1;\n"
    "obj.__proto__ = p; escape('x'); arguments.callee; s.substr(1);\n"
)


def JT_builtins_declaration() -> None:
    """
        typescript:builtins declares a PROJECT layer (project error subclasses) and every part off by default.

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Builtins = Builtins()
    defaults: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    Assertion.eq(primitive.layer, Layer.PROJECT, "layer")
    Assertion.eq(defaults, {"forbid_calls": (), "forbid_new": (), "parse_int_radix": "ignore", "error_new": False, "modify": "ignore",
                            "non_standard": ()}, "defaults: nothing reported")
    Assertion.eq(run_primitive(primitive, BUILTINS), [], "no finding with the defaults")


def JT_builtins_calls_and_new() -> None:
    """
        `forbid_calls` and `forbid_new` report unshadowed globals only, dotted names and globals read through
        `window`; the coercing calls `String()` and `Boolean()` stay allowed.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Builtins(), BUILTINS, forbid_calls=("Array", "Object"), forbid_new=("Array", "Object"))),
                 [(1, 11), (1, 35), (1, 55), (1, 69)], "Array and Object, the shadowed Array of line 2 left alone")
    Assertion.eq(details(run_primitive(Builtins(), BUILTINS, forbid_calls=("eval", "Function"), forbid_new=("Function",))),
                 ["call to eval()", "new Function()", "call to Function()", "call to eval()"], "eval and Function, window.eval included")
    Assertion.eq(places(run_primitive(Builtins(), BUILTINS, forbid_calls=("parseFloat", "Number.parseFloat"))), [(4, 1), (4, 16)], "parseFloat")
    Assertion.eq(places(run_primitive(Builtins(), BUILTINS, forbid_new=("String", "Boolean", "Number"))), [(6, 1), (6, 29)],
                 "wrapper objects; String() and Boolean() are allowed")
    shadowed: str = "function g(Function: any) { return new Function(); }\n"
    Assertion.eq(run_primitive(Builtins(), shadowed, forbid_new=("Function",)), [], "a parameter named Function is not the built-in")


def JT_builtins_parse_int_and_errors() -> None:
    """
        `parse_int_radix = required` reports parseInt without a radix or with the radix 10, not other radixes;
        `error_new` reports built-in error classes and project subclasses called without new, through imports too,
        and never a shadowed Error.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(details(run_primitive(Builtins(), BUILTINS, parse_int_radix="required")),
                 ["parseInt() without a radix", "parseInt() with the radix 10", "Number.parseInt() without a radix"], "parseInt")
    Assertion.eq(places(run_primitive(Builtins(), BUILTINS, error_new=True)), [(5, 11), (5, 62)], "Error and a local subclass")
    files: dict[str, str] = {"err.ts": "export class AppError extends Error {}\n",
                             "b.ts": "import {AppError} from './err';\nAppError('x');\nfunction g(Error: any) { Error('x'); }\n"}
    found: list[Finding] = run_primitive(Builtins(), files, error_new=True)
    Assertion.eq([(item.path, item.line) for item in found], [("b.ts", 2)], "an imported subclass, a shadowed Error left alone")


def JT_builtins_modify_and_non_standard() -> None:
    """
        `modify = forbid` reports changes to built-in objects and prototypes, not to `window` (a global symbol, another
        rule); `non_standard` reports member names, global functions and dotted globals.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Builtins(), BUILTINS, modify="forbid")), [(7, 1), (7, 26), (7, 52), (7, 68)],
                 "prototype, constructor property, delete, defineProperty")
    local: str = "const Math = {PI: 3};\nMath.PI = 4;\nexport {};\n"
    Assertion.eq(run_primitive(Builtins(), local, modify="forbid"), [], "a local Math is not the built-in")
    features: tuple[str, ...] = ("__proto__", "arguments.callee", "escape", "unescape", "substr")
    Assertion.eq(details(run_primitive(Builtins(), BUILTINS, non_standard=features)),
                 ["non-standard __proto__", "non-standard escape", "non-standard arguments.callee", "non-standard substr"], "features")


# Coercions, one family per line.
COERCIONS: str = (
    "const s = '' + x; const t = x + \"\"; y += '';\n"
    "const n = +s;\n"
    "if (!!a) {} while (!!b && c) {} const ok = !!z; const also = Boolean(z);\n"
    "enum Color { RED, BLUE }\n"
    "if (Color.RED) {} const k: Color = Color.BLUE; if (!k) {} const bb = Boolean(Color.RED);\n"
    "const msg = 'a' + b + 'c'; const lit = 'a' + 'b'; const one = 'a' + b;\n"
)


def JT_coercion_checks() -> None:
    """
        typescript:coercion: each check alone, the default (`concatenation_cast`), and the permissions of the guide
        (`!!` outside conditions, `Boolean()`).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(places(run_primitive(Coercion(), COERCIONS)), [(1, 11), (1, 29), (1, 37)], "default: concatenation casts")
    Assertion.eq(places(run_primitive(Coercion(), COERCIONS, check=("unary_plus",))), [(2, 11)], "unary plus")
    Assertion.eq(places(run_primitive(Coercion(), COERCIONS, check=("condition_double_negation",))), [(3, 5), (3, 20)],
                 "!! in conditions only")
    Assertion.eq(places(run_primitive(Coercion(), COERCIONS, check=("enum_to_boolean",))), [(5, 5), (5, 53), (5, 78)],
                 "enum member, enum-typed variable, Boolean() of an enum")
    Assertion.eq(places(run_primitive(Coercion(), COERCIONS, check=("template_preference",))), [(6, 13)], "two literals and a value")
    Assertion.eq(len(COERCION_CHECKS), 5, "every check of the plan")


def JT_coercion_project_enums() -> None:
    """
        `enum_to_boolean` knows the enums of other project files through the module index, and an object named like an
        enum is not reported.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"color.ts": "export enum Color { RED, BLUE }\n",
                             "use.ts": "import {Color} from './color';\nif (Color.RED) {}\nconst Other = {A: 0};\nif (Other.A) {}\n"}
    found: list[Finding] = run_primitive(Coercion(), files, check=("enum_to_boolean",))
    Assertion.eq([(item.path, item.line, item.column) for item in found], [("use.ts", 2, 5)], "imported enum")


def JT_errors_thrown_checks() -> None:
    """
        typescript:errors_thrown: thrown literals (never an identifier), rejections through Promise.reject and the
        executor's reject, non-Error causes, and values given as options (not to DOMException).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "throw 'x'; throw new Error('a'); throw err; throw {a: 1}; throw undefined; throw `t`;\n"
        "Promise.reject('no'); Promise.reject(new Error('ok'));\n"
        "new Promise((resolve, reject) => { reject('bad'); reject(new Error('fine')); });\n"
        "new Error('a', {cause: 'b'}); new Error('a', {cause: e}); new Error('a', e); new AggregateError([], 'm', e); "
        "new DOMException('m', 'AbortError');\n"
        "function f(undefined: any) { throw undefined; }\n"
    )
    Assertion.eq(places(run_primitive(ErrorsThrown(), text)), [(1, 7), (1, 51), (1, 65), (1, 82)], "default: thrown values")
    Assertion.eq(places(run_primitive(ErrorsThrown(), text, check=("reject_non_error",))), [(2, 16), (3, 43)], "rejections")
    Assertion.eq(places(run_primitive(ErrorsThrown(), text, check=("cause_non_error",))), [(4, 24)], "literal cause")
    Assertion.eq(places(run_primitive(ErrorsThrown(), text, check=("error_as_options",))), [(4, 74), (4, 106)], "options values")
    Assertion.eq(len(ERROR_CHECKS), 4, "every check of the plan")


def JT_equality() -> None:
    """
        typescript:equality reports `==` and `!=` at the operator, accepts `== null` unless `allow_null_loose` is off,
        and reports nothing with `strict` off.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if (a == b) {} if (a != null) {} if (null == a) {} if (a === b) {} x = a != 'b';\n"
    Assertion.eq(places(run_primitive(Equality(), text)), [(1, 7), (1, 74)], "loose comparisons, null exempt")
    Assertion.eq(len(run_primitive(Equality(), text, allow_null_loose=False)), 4, "null comparisons too")
    Assertion.eq(run_primitive(Equality(), text, strict=False), [], "strict off")


def JT_expressions_errors_tolerated() -> None:
    """
        Every expression primitive runs on broken code without raising.

        Returns
        ----------
        None
            Nothing.
    """
    broken: str = "throw ;\nnew Array(\nif (!!) {}\nparseInt(,\nx == \n"
    Assertion(isinstance(run_primitive(Builtins(), broken, forbid_new=("Array",), parse_int_radix="required", error_new=True, modify="forbid"), list),
              "builtins")
    Assertion(isinstance(run_primitive(Coercion(), broken, check=COERCION_CHECKS), list), "coercion")
    Assertion(isinstance(run_primitive(ErrorsThrown(), broken, check=ERROR_CHECKS), list), "errors thrown")
    Assertion(isinstance(run_primitive(Equality(), broken), list), "equality")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.primitives.expressions: built-ins, coercion, thrown errors and equality (plan 27, section 7.5).
JTT_TYPESCRIPT_UNITS_Primitives_Expressions: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Primitives_Expressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Primitives_Expressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Primitives_Expressions))
