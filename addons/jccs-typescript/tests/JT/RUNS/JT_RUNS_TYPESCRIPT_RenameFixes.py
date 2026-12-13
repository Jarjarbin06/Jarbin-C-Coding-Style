from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_fix
from jccs_typescript.addon import ADDON

from ..helpers import preset_codes, preset_config, suite_exit_code, unsafe_fix_run


# A module with the naming slips the file-local renames of plan 28 milestone M3 repair: a parameter with `opt_`, a
# local and a function in the wrong case, an acronym, a private name `#x`, a private member with `_`, enum members in
# the wrong case.
MODULE: str = (
    "/**\n"
    " * Loads a value.\n"
    " * @param opt_count The count.\n"
    " * @return The value.\n"
    " */\n"
    "export function loadValue(opt_count: number): number {\n"
    "  const Result = opt_count * 2;\n"
    "  const {size} = {size: Result};\n"
    "  const parse_URL = (u: string): string => u;\n"
    "  return size + Result + parse_URL('x').length;\n"
    "}\n"
    "\n"
    "class Counter {\n"
    "  #value = 0;\n"
    "  private _step = 1;\n"
    "\n"
    "  bump(): void {\n"
    "    this.#value += this._step;\n"
    "  }\n"
    "}\n"
    "\n"
    "enum Color {\n"
    "  Red,\n"
    "  dark_blue,\n"
    "}\n"
    "\n"
    "/** Used. */\n"
    "export const used = [new Counter(), Color.Red, Color.dark_blue];\n"
)

# The module once fixed with the `google` preset (`opt_count` is renamed by TSGOOGLE-N12 first, whose rule ID sorts
# before N4: `optCount` no longer has the prefix).
GOOGLE_FIXED: str = (
    "/**\n"
    " * Loads a value.\n"
    " * @param optCount The count.\n"
    " * @return The value.\n"
    " */\n"
    "export function loadValue(optCount: number): number {\n"
    "  const result = optCount * 2;\n"
    "  const {size} = {size: result};\n"
    "  const parseUrl = (u: string): string => u;\n"
    "  return size + result + parseUrl('x').length;\n"
    "}\n"
    "\n"
    "class Counter {\n"
    "  private value = 0;\n"
    "  private readonly step = 1;\n"
    "\n"
    "  bump(): void {\n"
    "    this.value += this.step;\n"
    "  }\n"
    "}\n"
    "\n"
    "enum Color {\n"
    "  RED,\n"
    "  DARK_BLUE,\n"
    "}\n"
    "\n"
    "/** Used. */\n"
    "export const used = [new Counter(), Color.RED, Color.DARK_BLUE];\n"
)

# Rules of the `google` preset whose findings the renames remove from MODULE.
GOOGLE_RULES: frozenset[str] = frozenset({"TSGOOGLE-C12", "TSGOOGLE-N3", "TSGOOGLE-N4", "TSGOOGLE-N9", "TSGOOGLE-N12", "TSGOOGLE-N13"})

# Rules of the `core` preset whose findings the renames remove from MODULE.
CORE_RULES: frozenset[str] = frozenset({"TSCORE-N3", "TSCORE-N6", "TSCORE-N7"})

# An exported class with a private member `_v`, and a subclass in another file that declares `v`.
PROJECT: dict[str, str] = {
    "src/a.ts": "/** A. */\nexport class A {\n  private _v = 1;\n\n  /** Reads. */\n  read(): number {\n    return this._v;\n  }\n}\n",
    "src/b.ts": "import {A} from './a';\n\n/** B. */\nexport class B extends A {\n  /** V. */\n  v = 2;\n}\n",
}


def _assert_preset(preset: str, rules: frozenset[str], expected: str | None) -> None:
    """
        Assert an unsafe fix run of a preset on MODULE: the fixed rules report before and not after, no rule gets a new
        finding, the text is the expected one, and a second run changes nothing.

        Parameters
        ----------
        preset : str
            `google` or `core`.
        rules : frozenset[str]
            Codes of the rules the renames fix.
        expected : str | None
            The fixed text (None: not compared).

        Returns
        ----------
        None
            Nothing.
    """
    before: dict[str, int] = preset_codes(MODULE, preset)
    Assertion.eq(sorted(code for code in rules if before.get(code)), sorted(rules), f"{preset}: every fixed rule reports before")
    fixed, kinds, left = unsafe_fix_run(MODULE, preset)
    Assertion("rename" in kinds, f"{preset}: renamed")
    if expected is not None:
        Assertion.eq(fixed, expected, f"{preset}: fixed text")
    Assertion.eq(sorted(code for code in left if code in rules), [], f"{preset}: no finding of the fixed rules")
    Assertion.eq({code: count for code, count in left.items() if count > before.get(code, 0)}, {}, f"{preset}: no new finding")
    again, kinds, _ = unsafe_fix_run(fixed, preset)
    Assertion.eq((again, kinds), (fixed, []), f"{preset}: second run changes nothing")


def JT_google_renames() -> None:
    """
        `--fix --unsafe-fixes` with the `google` preset renames the parameter, the locals, the private name and member
        and the enum members of the module, with every use; nothing new is reported and a second run is idle.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_preset("google", GOOGLE_RULES, GOOGLE_FIXED)


def JT_core_renames() -> None:
    """
        The same run with the `core` preset (TSCORE-N3 PascalCase enum members, N6 camelCase locals, N7 private `_`).

        Returns
        ----------
        None
            Nothing.
    """
    _assert_preset("core", CORE_RULES, None)


def JT_subclass_in_another_file() -> None:
    """
        A private member of an exported class is not renamed to a name a subclass in another file declares (the
        project index of the run, C5), and is renamed once the subclass uses another name.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = run_fix(PROJECT, preset_config("google"), addons=(ADDON,), unsafe=True)
    Assertion("this._v" in result.files["src/a.ts"] and "rename" not in [fix.kind for fix in result.applied], "kept: the subclass declares v")
    other: dict[str, str] = {**PROJECT, "src/b.ts": PROJECT["src/b.ts"].replace("/** V. */\n  v = 2", "/** W. */\n  w = 2")}
    result = run_fix(other, preset_config("google"), addons=(ADDON,), unsafe=True)
    Assertion("this.v;" in result.files["src/a.ts"] and "rename" in [fix.kind for fix in result.applied], "renamed: no subclass declares v")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check --fix --unsafe-fixes` runs of the file-local renames of plan 28 milestone M3 (T-10, T-12, T-13,
# T-52) with the `google` and `core` presets, and a project whose subclass blocks a rename.
JTT_TYPESCRIPT_RUNS_RenameFixes: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_RenameFixes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_RenameFixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_RenameFixes))
