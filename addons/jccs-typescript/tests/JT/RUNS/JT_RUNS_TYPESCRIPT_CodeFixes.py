import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import JCCS_LAUNCHER, jccs_command, preset_config, rule_findings, suite_exit_code, write_project


# A module with the slips the unsafe code fixes of plan 28 milestone M2 repair: a type-only import used as a value
# (S17), a mutable export (S15), a useless constructor (C11), a redundant JSDoc tag (J17), a property never written
# again (C13), a debugger statement (X10), a thrown string (K11), an empty catch block (K14) and a function expression
# (F3). Every export is documented, so that the JSDoc templates do not mix in.
FILES: dict[str, str] = {
    "src/foo.ts": "/** Foo. */\nexport class Foo {}\n",
    "src/store.ts": (
        "import type {Foo} from './foo';\n"
        "\n"
        "/** The count. */\n"
        "export let count = 0;\n"
        "\n"
        "/** The base. */\n"
        "export class Base {}\n"
        "\n"
        "/** The child. */\n"
        "export class Child extends Base {\n"
        "  constructor() {\n"
        "    super();\n"
        "  }\n"
        "}\n"
        "\n"
        "class Store {\n"
        "  /** @private */\n"
        "  private items: string[] = [];\n"
        "\n"
        "  list(): string[] {\n"
        "    return this.items;\n"
        "  }\n"
        "}\n"
        "\n"
        "/**\n"
        " * Fails.\n"
        " * @param code Describes `code`.\n"
        " */\n"
        "export function fail(code: number): number[] {\n"
        "  debugger;\n"
        "  if (code > 0) {\n"
        "    throw 'failed';\n"
        "  }\n"
        "  try {\n"
        "    JSON.parse('x');\n"
        "  } catch (e: unknown) {\n"
        "  }\n"
        "  return [1].map(function (x) {\n"
        "    return x * 2;\n"
        "  });\n"
        "}\n"
        "\n"
        "/** A foo. */\n"
        "export const made = new Foo();\n"
        "console.log(new Store());\n"
    ),
}

# The store module once fixed.
STORE_FIXED: str = (
    "import {Foo} from './foo';\n"
    "\n"
    "/** The count. */\n"
    "export const count = 0;\n"
    "\n"
    "/** The base. */\n"
    "export class Base {}\n"
    "\n"
    "/** The child. */\n"
    "export class Child extends Base {}\n"
    "\n"
    "class Store {\n"
    "  private readonly items: string[] = [];\n"
    "\n"
    "  list(): string[] {\n"
    "    return this.items;\n"
    "  }\n"
    "}\n"
    "\n"
    "/**\n"
    " * Fails.\n"
    " * @param code Describes `code`.\n"
    " */\n"
    "export function fail(code: number): number[] {\n"
    "  if (code > 0) {\n"
    "    throw new Error('failed');\n"
    "  }\n"
    "  try {\n"
    "    JSON.parse('x');\n"
    "  } catch (e: unknown) {\n"
    "    // Describe why the error is ignored.\n"
    "  }\n"
    "  return [1].map((x) => {\n"
    "    return x * 2;\n"
    "  });\n"
    "}\n"
    "\n"
    "/** A foo. */\n"
    "export const made = new Foo();\n"
    "console.log(new Store());\n"
)

# Rules whose findings the unsafe code fixes remove from FILES.
FIXED_RULES: frozenset[str] = frozenset({"TSGOOGLE-C11", "TSGOOGLE-C13", "TSGOOGLE-F3", "TSGOOGLE-J17", "TSGOOGLE-K11", "TSGOOGLE-K14", "TSGOOGLE-S15",
                                         "TSGOOGLE-S17", "TSGOOGLE-X10"})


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


def JT_unsafe_code_fix_run() -> None:
    """
        `bin/jccs check --fix` leaves the code alone (the fixes are unsafe); `--fix --unsafe-fixes` applies the code
        fixes of plan 28 milestone M2, the `google` preset checked again finds none of the fixed rules and nothing new,
        and a second run changes nothing. Skipped when the JCCS launcher is not reachable.

        Returns
        ----------
        None
            Nothing.
    """
    before: Counter[str] = _codes(FILES)
    Assertion.eq(sorted(code for code in before if code in FIXED_RULES), sorted(FIXED_RULES), "every fixed rule reports before")
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-") as directory:
        root: Path = Path(directory) / "project"
        write_project(root, {**FILES, ".JCCS/jccs.ini": "[addons]\nenable = typescript\n\n" + preset_config("google")})
        global_dir: Path = Path(directory) / "global"
        safe: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix")
        Assertion("Traceback" not in safe.stdout + safe.stderr, "safe run: no traceback")
        Assertion.eq(_read(root), FILES, "--fix alone applies no unsafe fix")
        first: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Traceback" not in first.stdout + first.stderr, "unsafe run: no traceback")
        fixed: dict[str, str] = _read(root)
        Assertion.eq(fixed["src/store.ts"], STORE_FIXED, "store module")
        after: Counter[str] = _codes(fixed)
        Assertion.eq(sorted(code for code in after if code in FIXED_RULES), [], "no finding of the fixed rules")
        Assertion.eq({code: count for code, count in after.items() if count > before[code]}, {}, "no new finding")
        second: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Fixed: 0 fix(es)" in second.stdout, f"second run fixes nothing: {second.stdout[-200:]!r}")
        Assertion.eq(_read(root), fixed, "second run changes nothing")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# End-to-end run of the unsafe code fixes of the `google` ruleset (plan 28, milestone M2) through `bin/jccs check --fix
# --unsafe-fixes` in a scratch project.
JTT_TYPESCRIPT_RUNS_CodeFixes: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_CodeFixes.fetch()
if not JCCS_LAUNCHER.is_file():
    print(f"JT_unsafe_code_fix_run skipped: {JCCS_LAUNCHER} not found (the addon is not inside a JCCS checkout).")
    JTT_TYPESCRIPT_RUNS_CodeFixes.get_tests()["JT_unsafe_code_fix_run"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_CodeFixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_CodeFixes))
