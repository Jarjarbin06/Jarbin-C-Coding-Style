import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import JCCS_LAUNCHER, jccs_command, preset_config, rename_public, rule_findings, suite_exit_code, write_project


# A module whose exports are not documented, with the documentation slips the unsafe fixers repair: the arrow function
# of the request (`not_found`), a generator, an implementation comment above an export, a tool pragma, a JSDoc between
# decorators and a class, parameter properties documented in the parameter list, typed `@param`/`@return`, and a
# `/* */` comment inside a function.
FILES: dict[str, str] = {
    "src/handlers.ts": (
        "import {Request, Response} from 'express';\n"
        "\n"
        "export const not_found = (req: Request, res: Response): void => {\n"
        "  res.status(404).send('Not found');\n"
        "};\n"
        "\n"
        "export function* ids(start: number): Generator<number> {\n"
        "  yield start;\n"
        "}\n"
        "\n"
        "// Computes the answer.\n"
        "export function compute(value: number): number {\n"
        "  return value;\n"
        "}\n"
        "\n"
        "// eslint-disable-next-line no-console\n"
        "export function noisy(): void {\n"
        "  console.log('x');\n"
        "}\n"
    ),
    "src/coffee.ts": (
        "declare function Component(options: object): ClassDecorator;\n"
        "\n"
        "@Component({selector: 'brew'})\n"
        "/** Brews coffee. */\n"
        "export class Brew {\n"
        "  constructor(\n"
        "      /** The percolator used for brewing. */\n"
        "      private readonly percolator: string,\n"
        "      // The beans to brew,\n"
        "      // freshly ground.\n"
        "      private readonly beans: string[]) {}\n"
        "}\n"
        "\n"
        "/**\n"
        " * Adds one.\n"
        " * @param {number} a The number.\n"
        " * @return {number} The sum.\n"
        " */\n"
        "export function add_one(a: number): number {\n"
        "  /*\n"
        "   * Never overflows here.\n"
        "   */\n"
        "  return a + 1;\n"
        "}\n"
    ),
}

# The request's example once fixed: a function declaration (TSGOOGLE-F1, `arrow_to_declaration`) renamed in
# lowerCamelCase (TSGOOGLE-N12, the project rename of an exported name), a description placeholder whose mention of
# the name follows the rename, one `@param` per parameter, no type and no `@return` (the function returns `void`).
NOT_FOUND_FIXED: str = (
    "/**\n"
    " * Describes `notFound`.\n"
    " * @param req Describes `req`.\n"
    " * @param res Describes `res`.\n"
    " */\n"
    "export function notFound(req: Request, res: Response): void {\n"
)

# The coffee module once fixed (`add_one` renamed by TSGOOGLE-N12).
COFFEE_FIXED: str = (
    "declare function Component(options: object): ClassDecorator;\n"
    "\n"
    "/** Brews coffee. */\n"
    "@Component({selector: 'brew'})\n"
    "export class Brew {\n"
    "  /**\n"
    "   * @param percolator The percolator used for brewing.\n"
    "   * @param beans The beans to brew,\n"
    "   *     freshly ground.\n"
    "   */\n"
    "  constructor(\n"
    "      private readonly percolator: string,\n"
    "      private readonly beans: string[]) {}\n"
    "}\n"
    "\n"
    "/**\n"
    " * Adds one.\n"
    " * @param a The number.\n"
    " * @return The sum.\n"
    " */\n"
    "export function addOne(a: number): number {\n"
    "  // Never overflows here.\n"
    "  return a + 1;\n"
    "}\n"
)

# Rules whose findings the unsafe documentation fixes remove from FILES.
FIXED_RULES: frozenset[str] = frozenset({"TSGOOGLE-J3", "TSGOOGLE-J11", "TSGOOGLE-J15", "TSGOOGLE-J16", "TSGOOGLE-J20"})


def _codes(files: dict[str, str]) -> Counter[str]:
    """
        Codes of the automatic and heuristic findings of the `google` preset on files.

        Parameters
        ----------
        files : dict[str, str]
            Content by relative path.

        Returns
        ----------
        Counter[str]
            Count by code.
    """
    result: CheckResult = run_check(files, preset_config("google"), addons=(ADDON,))
    return Counter(code for _, _, code in rule_findings(result))


def _read(root: Path) -> dict[str, str]:
    """
        Content of the files of FILES in a scratch project.

        Parameters
        ----------
        root : Path
            Project folder.

        Returns
        ----------
        dict[str, str]
            Content by relative path.
    """
    return {path: (root / path).read_text(encoding="utf-8") for path in FILES}


def JT_unsafe_documentation_fix_run() -> None:
    """
        `bin/jccs check --fix` leaves the documentation alone (the fixes are unsafe); `--fix --unsafe-fixes` writes the
        templates and the comment fixes (with `rename_public = true`, so that exported names are renamed too), the
        `google` preset checked again finds none of the fixed rules and nothing
        new, and a second run changes nothing. Skipped when the JCCS launcher is not reachable.

        Returns
        ----------
        None
            Nothing.
    """
    before: Counter[str] = _codes(FILES)
    Assertion.eq(sorted(code for code in before if code in FIXED_RULES), sorted(FIXED_RULES), "every fixed rule reports before")
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-") as directory:
        root: Path = Path(directory) / "project"
        write_project(root, {**FILES, ".JCCS/jccs.ini": "[addons]\nenable = typescript\n\n" + rename_public(preset_config("google"))})
        global_dir: Path = Path(directory) / "global"
        safe: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix")
        Assertion("Traceback" not in safe.stdout + safe.stderr, "safe run: no traceback")
        Assertion.eq(_read(root), FILES, "--fix alone applies no unsafe fix")
        first: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Traceback" not in first.stdout + first.stderr, "unsafe run: no traceback")
        Assertion("unsafe" in first.stdout, f"unsafe fixes counted: {first.stdout[-300:]!r}")
        fixed: dict[str, str] = _read(root)
        Assertion(NOT_FOUND_FIXED in fixed["src/handlers.ts"], "template of the request's example")
        Assertion("/**\n * Describes `ids`.\n * @param start Describes `start`.\n * @return Describes the returned value.\n */\n" in fixed["src/handlers.ts"],
                  "generator template")
        Assertion("/**\n * Computes the answer.\n * @param value Describes `value`.\n * @return Describes the returned value.\n */\n" in fixed["src/handlers.ts"],
                  "comment reused")
        Assertion("/** Describes `noisy`. */\n// eslint-disable-next-line no-console\n" in fixed["src/handlers.ts"], "pragma kept next to the code")
        Assertion.eq(fixed["src/coffee.ts"], COFFEE_FIXED, "coffee module")
        after: Counter[str] = _codes(fixed)
        Assertion.eq(sorted(code for code in after if code in FIXED_RULES), [], "no finding of the fixed rules")
        Assertion.eq({code: count for code, count in after.items() if count > before[code]}, {}, "no new finding")
        second: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Fixed: 0 fix(es)" in second.stdout, f"second run fixes nothing: {second.stdout[-200:]!r}")
        Assertion.eq(_read(root), fixed, "second run changes nothing")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# End-to-end run of the unsafe documentation fixes of the `google` ruleset through `bin/jccs check --fix
# --unsafe-fixes` in a scratch project.
JTT_TYPESCRIPT_RUNS_DocumentationFixes: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_DocumentationFixes.fetch()
if not JCCS_LAUNCHER.is_file():
    print(f"JT_unsafe_documentation_fix_run skipped: {JCCS_LAUNCHER} not found (the addon is not inside a JCCS checkout).")
    JTT_TYPESCRIPT_RUNS_DocumentationFixes.get_tests()["JT_unsafe_documentation_fix_run"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_DocumentationFixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_DocumentationFixes))
