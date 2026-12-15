from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from jccs_api import NativeScope
from jccs_api.testing import run_check
from jccs_typescript.addon import ADDON
from jccs_typescript.constants import ESLINT_TOOL, NATIVE_SUPPRESSIONS, TSLINT_TOOL

from ..helpers import preset_config, suite_exit_code


# Rule ID of a directive recognised but never honoured (plan 25, section 6.4).
IGNORED: str = "jccs/ignored-suppression"

# Rule ID of a JCCS directive that suppresses nothing.
UNUSED: str = "jccs/unused-suppression"

# Head of every sample file: a module with one exported function, so that the lines below are its body.
HEAD: str = "/**\n * @fileoverview Demo.\n */\n\nexport function f(a: number, b: unknown): unknown {\n"


def _run(body: str, preset: str = "google", native: str = "all") -> Any:
    """
        Check one file made of HEAD, a function body and its closing brace with a preset of the addon.

        Parameters
        ----------
        body : str
            Lines of the body (line 6 of the file onwards).
        preset : str
            `google` or `core`.
        native : str
            Value of `[suppressions] native` (the presets say `all`).

        Returns
        ----------
        CheckResult
            The run.
    """
    return run_check({"src/sample.ts": HEAD + body + "  return b;\n}\n"}, preset_config(preset).replace("native = all", f"native = {native}"), addons=(ADDON,))


def _suppressed(result: Any) -> list[str]:
    """
        `code@line:form` of every suppressed finding.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        list[str]
            The items, sorted.
    """
    return sorted(f"{item.code}@{item.location.line}:{item.suppressed.form}" for item in result.report.result.suppressed if item.suppressed is not None)


def _shown(result: Any, *codes: str) -> list[str]:
    """
        `code@line` of the shown findings with one of the given codes or rule IDs.

        Parameters
        ----------
        result : CheckResult
            The run.
        codes : str
            Codes (`TSGOOGLE-K20`) or rule IDs (`jccs/ignored-suppression`).

        Returns
        ----------
        list[str]
            The items, sorted.
    """
    return sorted(f"{item.code or item.rule_id}@{item.location.line}" for item in result.diagnostics if item.code in codes or item.rule_id in codes)


# ---------------------------------------------------------------------------
# Declaration
# ---------------------------------------------------------------------------

def JT_suppression_declaration() -> None:
    """
        The manifest needs jccs_api 1.2 and declares the ESLint and TSLint forms; the presets honour them.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ADDON.api_version, (1, 2), "manifest api")
    Assertion.eq(ADDON.languages[0].native_suppressions, NATIVE_SUPPRESSIONS, "forms not declared")
    Assertion.eq(sorted({form.tool for form in NATIVE_SUPPRESSIONS}), [ESLINT_TOOL, TSLINT_TOOL], "tools")
    Assertion.eq([form.scope for form in NATIVE_SUPPRESSIONS if form.tool == ESLINT_TOOL],
                 [NativeScope.NEXT_LINE, NativeScope.LINE, NativeScope.BEGIN, NativeScope.END], "eslint scopes")
    for preset in ("google", "core"):
        config: str = preset_config(preset)
        Assertion("[suppressions]\npolicy = allow\nnative = all\nunused = info\n" in config, f"{preset}: [suppressions] section")


# ---------------------------------------------------------------------------
# ESLint forms
# ---------------------------------------------------------------------------

def JT_eslint_line_forms() -> None:
    """
        `eslint-disable-next-line` covers the very next line and `eslint-disable-line` its own line, through the
        `names` table (`eqeqeq` -> TSGOOGLE-K20, `no-var` -> TSGOOGLE-V1); the description after ` -- ` is not a name;
        a block comment holds the line forms too.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = _run("  // eslint-disable-next-line eqeqeq -- legacy comparison\n  const c = a == 2;\n"
                       "  var d = a == 3; // eslint-disable-line eqeqeq, no-var\n"
                       "  const e = a == 4; /* eslint-disable-line eqeqeq */\n"
                       "  // eslint-disable-next-line eqeqeq\n\n  const g = a == 5;\n"
                       "  return c && d && e && g;\n")
    Assertion.eq(_suppressed(result), ["TSGOOGLE-K20@7:eslint", "TSGOOGLE-K20@8:eslint", "TSGOOGLE-K20@9:eslint", "TSGOOGLE-V1@8:eslint"],
                 "line forms")
    Assertion.eq(_shown(result, "TSGOOGLE-K20", "TSGOOGLE-V1", IGNORED, UNUSED), ["TSGOOGLE-K20@12"], "a physical next line is the blank line")


def JT_eslint_names_per_ruleset() -> None:
    """
        One ESLint name suppresses the rule of each ruleset that checks its statement (`one-var` -> TSGOOGLE-V4 and
        TSCORE-S7); the typescript-eslint names resolve too (`@typescript-eslint/array-type` -> TSGOOGLE-T11).

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "  let c = 1, d = 2; // eslint-disable-line one-var\n  const e: Array<number> = []; // eslint-disable-line @typescript-eslint/array-type\n" \
                "  return c + d + e.length;\n"
    Assertion("TSGOOGLE-V4@6:eslint" in _suppressed(_run(body)) and "TSGOOGLE-T11@7:eslint" in _suppressed(_run(body)), "google names")
    Assertion("TSCORE-S7@6:eslint" in _suppressed(_run(body, "core")), "core name")


def JT_eslint_block() -> None:
    """
        `/* eslint-disable <rules> */` ... `/* eslint-enable <rules> */` covers the lines between them when the lists
        are equal (in any order); an enable with another list closes nothing, and the open disable is reported never
        honoured; an open disable in the header covers the whole file; a rule list wrapped over several lines of the
        comment is read whole. The pragma itself is no TSGOOGLE-J3 finding.

        Returns
        ----------
        None
            Nothing.
    """
    paired: Any = _run("  /* eslint-disable eqeqeq, no-var */\n  var c = a == 1;\n  /* eslint-enable no-var, eqeqeq */\n  const d = a == 2;\n"
                       "  return c && d;\n")
    Assertion.eq(_suppressed(paired), ["TSGOOGLE-K20@7:eslint", "TSGOOGLE-V1@7:eslint"], "block")
    Assertion.eq(_shown(paired, "TSGOOGLE-K20", "TSGOOGLE-J3", IGNORED), ["TSGOOGLE-K20@9"], "after the block")
    wrapped: Any = _run("  /* eslint-disable\n     eqeqeq,\n     no-var\n  */\n  var c = a == 1;\n  /* eslint-enable eqeqeq, no-var */\n  return c;\n")
    Assertion.eq((_suppressed(wrapped), _shown(wrapped, IGNORED)), (["TSGOOGLE-K20@10:eslint", "TSGOOGLE-V1@10:eslint"], []), "wrapped rule list")
    unpaired: Any = _run("  /* eslint-disable eqeqeq */\n  const c = a == 1;\n  /* eslint-enable no-var */\n  return c;\n")
    Assertion.eq(_suppressed(unpaired), [], "an unpaired block suppressed something")
    Assertion.eq(_shown(unpaired, IGNORED), [f"{IGNORED}@6", f"{IGNORED}@8"], "unpaired begin and end")
    header: Any = run_check({"src/sample.ts": "/* eslint-disable eqeqeq */\n\n/** Compares. */\nexport const c = Number('1') == 1;\n"},
                            preset_config("google"), addons=(ADDON,))
    Assertion.eq((_suppressed(header), _shown(header, IGNORED)), (["TSGOOGLE-K20@4:eslint"], []), "an open header disable covers the file")


def JT_eslint_bare_glob_and_foreign() -> None:
    """
        A bare `eslint-disable-line`, one with a description only and one with a glob are recognised and reported
        never honoured; a rule the table does not map belongs to ESLint and is skipped silently; `eslint-disable` in
        a line comment is not an ESLint directive.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = _run("  const c = a == 1; // eslint-disable-line\n  const d = a == 2; // eslint-disable-line -- legacy\n"
                       "  const e = a == 3; // eslint-disable-line eq*\n  const g = a == 4; // eslint-disable-line no-console\n"
                       "  // eslint-disable eqeqeq\n  const h = a == 5;\n  return c && d && e && g && h;\n")
    Assertion.eq(_suppressed(result), [], "a bare, glob or foreign form suppressed something")
    Assertion.eq(_shown(result, IGNORED, UNUSED), [f"{IGNORED}@6", f"{IGNORED}@7", f"{IGNORED}@8"], "bare and glob forms")


# ---------------------------------------------------------------------------
# TSLint, compiler directives, JCCS form and configuration
# ---------------------------------------------------------------------------

def JT_tslint_next_line() -> None:
    """
        `// tslint:disable-next-line:<rules>` covers the next line through the TSLint names (`triple-equals` ->
        TSGOOGLE-K20); bare `tslint:disable` and `tslint:disable-next-line` are never honoured.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = _run("  // tslint:disable-next-line:triple-equals no-var-keyword\n  var c = a == 1;\n  // tslint:disable-next-line\n"
                       "  const d = a == 2;\n  // tslint:disable\n  return c && d;\n")
    Assertion.eq(_suppressed(result), ["TSGOOGLE-K20@7:tslint", "TSGOOGLE-V1@7:tslint"], "tslint next line")
    Assertion.eq(_shown(result, IGNORED), [f"{IGNORED}@10", f"{IGNORED}@8"], "bare tslint forms")


def JT_ts_directives_never_suppress() -> None:
    """
        `@ts-ignore`, `@ts-expect-error` and `@ts-nocheck` are compiler directives: they suppress nothing, even
        followed by a rule name, and stay TSGOOGLE-R1 findings.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = _run("  // @ts-ignore eqeqeq\n  const c = a == 1;\n  /* @ts-expect-error TSGOOGLE-K20 */\n  const d = a == 2;\n  return c && d;\n")
    Assertion.eq(_suppressed(result), [], "a compiler directive suppressed something")
    Assertion.eq(_shown(result, "TSGOOGLE-K20", "TSGOOGLE-R1", IGNORED), ["TSGOOGLE-K20@7", "TSGOOGLE-K20@9", "TSGOOGLE-R1@6", "TSGOOGLE-R1@8"],
                 "directive findings")


def JT_jccs_form() -> None:
    """
        The JCCS form works in TypeScript files; a JCCS directive for TSGOOGLE-T15 suppresses the `any` finding
        through JCCS (never reported unused), while `@typescript-eslint/no-explicit-any` keeps exempting it in the
        rule itself (`any_allow_with_suppression`); a JCCS directive for another code exempts no `any`.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = _run("  // jccs: ignore[TSGOOGLE-K20] -- matches undefined too\n  const c = a == undefined;\n"
                       "  const d = a == null || a == 1; // jccs: ignore[TSGOOGLE-K20] -- matches undefined too\n"
                       "  // jccs: ignore-next[TSGOOGLE-T15] -- legacy payload\n  const e: any = b;\n"
                       "  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- legacy payload\n  const g: any = b;\n"
                       "  // jccs: ignore-next[TSGOOGLE-K20] -- not about any\n  const h: any = a == 2;\n"
                       "  return c && d && e && g && h;\n")
    Assertion.eq(_suppressed(result), ["TSGOOGLE-K20@14:jccs", "TSGOOGLE-K20@8:jccs", "TSGOOGLE-T15@10:jccs"], "jccs form")
    Assertion.eq(_shown(result, "TSGOOGLE-K20", "TSGOOGLE-T15", "TSGOOGLE-T16", UNUSED, IGNORED), ["TSGOOGLE-K20@7", "TSGOOGLE-T15@14", f"{UNUSED}@6"],
                 "own-line ignore covers its line only; other findings")


def JT_native_none() -> None:
    """
        `[suppressions] native = none` makes the ESLint and TSLint comments plain comments (nothing honoured, nothing
        reported); the JCCS form still works; `native = tslint` keeps only TSLint.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "  const c = a == 1; // eslint-disable-line eqeqeq\n  // tslint:disable-next-line:triple-equals\n  const d = a == 2;\n" \
                "  const e = a == 3; // eslint-disable-line\n  const g = a == 4; // jccs: ignore[TSGOOGLE-K20]\n  return c && d && e && g;\n"
    none: Any = _run(body, native="none")
    Assertion.eq((_suppressed(none), _shown(none, IGNORED)), (["TSGOOGLE-K20@10:jccs"], []), "native = none")
    only: Any = _run(body, native="tslint")
    Assertion.eq(_suppressed(only), ["TSGOOGLE-K20@10:jccs", "TSGOOGLE-K20@8:tslint"], "native = tslint")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Inline suppression in TypeScript files: native ESLint and TSLint forms and the JCCS form (plan 27, section 11.3).
JTT_TYPESCRIPT_RUNS_Suppression: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Suppression.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Suppression.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Suppression))
