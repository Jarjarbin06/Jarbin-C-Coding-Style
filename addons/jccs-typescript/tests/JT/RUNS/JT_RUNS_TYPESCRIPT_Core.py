from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import assert_safe_fix_run, findings, internal_errors, preset_config, rule_findings, suite_exit_code


# A small compiler written in the style of the TypeScript team (4-space indentation, double quotes, `else` on its own
# line, types first, `undefined` rather than `null`, a path alias in the tsconfig, a `.tsx` view and a `.d.ts` file),
# with one legacy module that holds the usual slips: single quotes, an `I` prefix, a snake_case function, `null`, two
# declarations in one statement, `for...in`, a wrong indentation, `} else {` and spaces inside parentheses.
PROJECT: dict[str, str] = {
    "tsconfig.json": (
        "{\n"
        "    // Options of the demo compiler.\n"
        "    \"compilerOptions\": {\n"
        "        \"strict\": true,\n"
        "        \"jsx\": \"preserve\",\n"
        "        \"baseUrl\": \".\",\n"
        "        \"paths\": {\"@compiler/*\": [\"src/compiler/*\"]}\n"
        "    }\n"
        "}\n"
    ),
    "package.json": (
        "{\"name\": \"mini-compiler\", \"main\": \"./dist/index.js\", \"types\": \"./dist/index.d.ts\"}\n"
    ),
    "src/index.ts": (
        "export { createScanner } from \"./compiler/scanner\";\n"
        "export { checkProgram } from \"./services/checker\";\n"
        "export type { Token } from \"./compiler/types\";\n"
    ),
    "src/compiler/types.ts": (
        "/** Kinds of the tokens of the language. */\n"
        "export const enum SyntaxKind {\n"
        "    Identifier,\n"
        "    NumericLiteral,\n"
        "    EndOfFile,\n"
        "}\n"
        "\n"
        "/** A token read by the scanner. */\n"
        "export interface Token {\n"
        "    kind: SyntaxKind;\n"
        "    text: string;\n"
        "    pos: number;\n"
        "}\n"
        "\n"
        "/** A diagnostic reported on a range of the source. */\n"
        "export interface Diagnostic {\n"
        "    message: string;\n"
        "    start: number;\n"
        "    length: number;\n"
        "}\n"
    ),
    "src/compiler/scanner.ts": (
        "import { SyntaxKind, Token } from \"./types\";\n"
        "\n"
        "/** Reads the tokens of a source text, one at a time. */\n"
        "export interface Scanner {\n"
        "    scan(): Token;\n"
        "}\n"
        "\n"
        "/**\n"
        " * Creates a scanner over a text.\n"
        " * @param text The source text.\n"
        " */\n"
        "export function createScanner(text: string): Scanner {\n"
        "    let pos = 0;\n"
        "\n"
        "    function isDigit(ch: string): boolean {\n"
        "        return ch >= \"0\" && ch <= \"9\";\n"
        "    }\n"
        "\n"
        "    function scan(): Token {\n"
        "        while (pos < text.length && text[pos] === \" \") {\n"
        "            pos++;\n"
        "        }\n"
        "        const start = pos;\n"
        "        if (pos >= text.length) {\n"
        "            return { kind: SyntaxKind.EndOfFile, text: \"\", pos: start };\n"
        "        }\n"
        "        if (isDigit(text[pos])) {\n"
        "            while (pos < text.length && isDigit(text[pos])) {\n"
        "                pos++;\n"
        "            }\n"
        "            return { kind: SyntaxKind.NumericLiteral, text: text.slice(start, pos), pos: start };\n"
        "        }\n"
        "        else {\n"
        "            pos++;\n"
        "            return { kind: SyntaxKind.Identifier, text: text.slice(start, pos), pos: start };\n"
        "        }\n"
        "    }\n"
        "\n"
        "    return { scan };\n"
        "}\n"
    ),
    "src/compiler/legacy.ts": (
        "import { Token } from './types';\n"
        "\n"
        "/** Options of the legacy printer. */\n"
        "export interface IPrinterOptions {\n"
        "    newLine: string;\n"
        "}\n"
        "\n"
        "/**\n"
        " * Prints the tokens, the old way.\n"
        " * @param tokens The tokens to print.\n"
        " * @param options The options of the printer.\n"
        " */\n"
        "export function Print_tokens(tokens: Token[], options: IPrinterOptions | null): string {\n"
        "    let out = \"\", count = 0;\n"
        "    for (const index in tokens) {\n"
        "        count++;\n"
        "        out += tokens[index].text;\n"
        "    }\n"
        "    if (count === 0) {\n"
        "      return \"\";\n"
        "    } else {\n"
        "        return out + ( options?.newLine ?? \"\\n\" );\n"
        "    }\n"
        "}\n"
    ),
    "src/services/checker.ts": (
        "import { createScanner } from \"@compiler/scanner\";\n"
        "import { Diagnostic, SyntaxKind, Token } from \"../compiler/types\";\n"
        "\n"
        "/** Options of a check. */\n"
        "interface CheckOptions {\n"
        "    maxErrors?: number;\n"
        "}\n"
        "\n"
        "/**\n"
        " * Checks a program and returns its diagnostics.\n"
        " * @param text The source text of the program.\n"
        " * @param options The options of the check.\n"
        " */\n"
        "export function checkProgram(text: string, options: CheckOptions = {}): Diagnostic[] {\n"
        "    const scanner = createScanner(text);\n"
        "    const diagnostics: Diagnostic[] = [];\n"
        "    const limit = options.maxErrors ?? 10;\n"
        "    let token: Token = scanner.scan();\n"
        "    while (token.kind !== SyntaxKind.EndOfFile && diagnostics.length < limit) {\n"
        "        if (token.kind === SyntaxKind.Identifier && token.text === \"?\") {\n"
        "            diagnostics.push({ message: \"Unexpected character.\", start: token.pos, length: 1 });\n"
        "        }\n"
        "        token = scanner.scan();\n"
        "    }\n"
        "    const messages = diagnostics.map(d => d.message);\n"
        "    messages.forEach((message, index) => {\n"
        "        log(index, message);\n"
        "    });\n"
        "    return diagnostics;\n"
        "}\n"
        "\n"
        "function log(index: number, message: string): void {\n"
        "    if (index === 0) {\n"
        "        console.log(message);\n"
        "    }\n"
        "}\n"
        "\n"
        "/**\n"
        " * Returns the first value of a list.\n"
        " * @param values The values.\n"
        " */\n"
        "export function firstOf<T>(values: readonly T[]): T | undefined {\n"
        "    return values[0];\n"
        "}\n"
    ),
    "src/ui/view.tsx": (
        "import { Diagnostic } from \"../compiler/types\";\n"
        "\n"
        "/**\n"
        " * Renders the diagnostics as a list.\n"
        " * @param diagnostics The diagnostics to show.\n"
        " */\n"
        "export function renderDiagnostics(diagnostics: readonly Diagnostic[]) {\n"
        "    return (\n"
        "        <ul className=\"diagnostics\">\n"
        "            {diagnostics.map(d => <li key={d.start}>{d.message}</li>)}\n"
        "        </ul>\n"
        "    );\n"
        "}\n"
    ),
    "src/types/host.d.ts": (
        "/** Host functions the runtime provides. */\n"
        "export interface Host {\n"
        "    readFile(path: string): string | undefined;\n"
        "    writeFile(path: string, text: string): void;\n"
        "}\n"
    ),

}

# Findings of PROJECT with the `typescript:core` preset (review items of manual rules excluded: they are asked on every
# target).
EXPECTED: list[tuple[str, int, str]] = sorted([
    ("src/compiler/legacy.ts", 1, "TSCORE-Q1"), ("src/compiler/legacy.ts", 4, "TSCORE-N2"), ("src/compiler/legacy.ts", 4, "TSCORE-T3"),
    ("src/compiler/legacy.ts", 13, "TSCORE-N4"), ("src/compiler/legacy.ts", 13, "TSCORE-T3"), ("src/compiler/legacy.ts", 13, "TSCORE-U1"),
    ("src/compiler/legacy.ts", 14, "TSCORE-S7"), ("src/compiler/legacy.ts", 15, "TSCORE-G1"), ("src/compiler/legacy.ts", 20, "TSCORE-S9"),
    ("src/compiler/legacy.ts", 21, "TSCORE-S8"), ("src/compiler/legacy.ts", 22, "TSCORE-S5"), ("src/compiler/legacy.ts", 22, "TSCORE-S5"),
    ("src/compiler/scanner.ts", 4, "TSCORE-T3"), ("src/services/checker.ts", 42, "TSCORE-T3"), ("src/types/host.d.ts", 2, "TSCORE-T3"),
    ("src/ui/view.tsx", 7, "TSCORE-T3"),
])

# Findings of EXPECTED of severity minor and above, which fail the run (`fail_on = minor` of the preset).
COUNTED: int = 9

# Rules of the safe fixes PROJECT needs: the quotes, the indentation, the `else` and the parenthesis spacing.
FIXED_RULES: frozenset[str] = frozenset({"TSCORE-Q1", "TSCORE-S5", "TSCORE-S8", "TSCORE-S9"})

# The legacy module of PROJECT after the safe fixes.
FIXED_LEGACY: str = PROJECT["src/compiler/legacy.ts"].replace("from './types';", 'from "./types";').replace(
    '    if (count === 0) {\n      return "";\n    } else {\n        return out + ( options?.newLine ?? "\\n" );\n',
    '    if (count === 0) {\n        return "";\n    }\n    else {\n        return out + (options?.newLine ?? "\\n");\n')

# Rule count of the `core` set (plan 27, section 17).
CORE_RULES: int = 39

# Pages of the TypeScript team guidance the `docs_url` of the set point into: the coding guidelines of the wiki, the
# Do's and Don'ts and More on Functions of the handbook.
GUIDE_PAGES: frozenset[str] = frozenset({
    "https://github.com/microsoft/TypeScript/wiki/Coding-guidelines",
    "https://www.typescriptlang.org/docs/handbook/declaration-files/do-s-and-don-ts.html",
    "https://www.typescriptlang.org/docs/handbook/2/functions.html",
})


def JT_core_project_findings() -> None:
    """
        The `typescript:core` preset on a realistic project reports the expected findings, every code is `TSCORE-`,
        review items are info and never counted, the type parameter questions are asked once per type parameter (not on
        functions without any; `TSCORE-H2` only on a type parameter with a constraint, so not on `firstOf<T>`), and
        the minor findings fail the run (exit code 84).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(PROJECT, preset_config("core"), addons=(ADDON,))
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion.eq([item for item in rule_findings(result) if item[2].startswith("TSCORE-")], EXPECTED, "findings")
    reviews: list[Any] = [diagnostic for diagnostic in result.diagnostics if diagnostic.review and diagnostic.code.startswith("TSCORE-")]
    Assertion(len(reviews) > 0 and all(diagnostic.severity.name == "INFO" for diagnostic in reviews), "review items, info only")
    Assertion.eq([item for item in findings(result) if item[2] in ("TSCORE-H2", "TSCORE-H3")],
                 [("src/services/checker.ts", 42, "TSCORE-H3")], "type parameter questions")
    Assertion.eq((result.outcome.exit_code, result.outcome.counted), (ExitCode.FINDINGS, COUNTED), "exit code and counted findings")
    Assertion.eq(sorted({code for _, _, code in findings(result) if not code.startswith("TSCORE-")} - {"C-O1"}), [],
                 "no other code but the repository review of the vanilla C set")


def JT_core_rules_cite_their_section() -> None:
    """
        Every rule of the `core` set is active with the preset, has a `TSCORE-` code, a non-empty `[standard] ref` and
        a `docs_url` to that section of a page of the TypeScript team guidance.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({"src/empty.ts": ""}, preset_config("core"), addons=(ADDON,))
    rules: list[Any] = [bound.rule for bound in result.report.plan.rules if bound.rule.language == "typescript"]
    Assertion.eq(len(rules), CORE_RULES, "rules of the set")
    Assertion.eq([rule.code for rule in rules if not rule.code.startswith("TSCORE-")], [], "codes")
    Assertion.eq([rule.code for rule in rules if not rule.standard.ref], [], "non-empty [standard] ref")
    Assertion.eq([rule.code for rule in rules if rule.docs_url.partition("#")[0] not in GUIDE_PAGES or rule.docs_url.partition("#")[2] != rule.standard.ref],
                 [], "docs_url of the cited section")


def JT_presets_check_typescript_only() -> None:
    """
        Both presets write `languages = typescript`, like the Python and C++ presets (plan 37, HARDEN-14): the C and Make
        files of a package are not checked (the field case: 18 C findings on ky).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"src/a.ts": "/** One. */\nexport const one = 1;\n", "native/binding.c": "int main(void) { return 0; }\n",
                             "Makefile": "all:\n\tcc -o x native/binding.c\n"}
    for name in ("core", "google"):
        Assertion("\nlanguages = typescript\n" in preset_config(name), f"{name}: languages written")
        result: CheckResult = run_check(files, preset_config(name), addons=(ADDON,))
        Assertion.eq(sorted({diagnostic.location.path for diagnostic in result.diagnostics if diagnostic.location.path != "src/a.ts"}), [],
                     f"{name}: no finding outside the TypeScript files")


def JT_core_fix_run() -> None:
    """
        `jccs check --fix` with the `typescript:core` preset fixes the quotes, the indentation, the `else` and the
        parenthesis spacing of the legacy module only, every change is the same program for the verifier, a second
        run changes nothing, and the result checked again has no finding of the fixed rules and keeps the others.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: dict[str, str] = assert_safe_fix_run(PROJECT, preset_config("core"), "core")
    Assertion.eq(sorted(path for path in PROJECT if fixed[path] != PROJECT[path]), ["src/compiler/legacy.ts"], "only the legacy module changes")
    Assertion(FIXED_LEGACY != PROJECT["src/compiler/legacy.ts"], "the expected text differs from the original")
    Assertion.eq(fixed["src/compiler/legacy.ts"], FIXED_LEGACY, "legacy module fixed")
    result: CheckResult = run_check(fixed, preset_config("core"), addons=(ADDON,))
    Assertion.eq([item for item in rule_findings(result) if item[2].startswith("TSCORE-")], [item for item in EXPECTED if item[2] not in FIXED_RULES],
                 "fixed findings gone, the others kept")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Runs of the `core` ruleset (plan 27, section 13.1): a realistic project with its expected findings, the rule
# references and the safe fixes.
JTT_TYPESCRIPT_RUNS_Core: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Core.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Core.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Core))
