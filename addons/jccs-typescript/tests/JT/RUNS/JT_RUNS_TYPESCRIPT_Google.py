import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON

from ..helpers import (JCCS_LAUNCHER, assert_safe_fix_run, findings, internal_errors, jccs_command, preset_config, rule_findings, suite_exit_code,
                       write_project)


# A small application written in the Google style (2-space indentation, single quotes, JSDoc on exports, snake_case
# file names, a path alias in the tsconfig, a `.tsx` component and a `.d.ts` file), with one legacy module that holds
# the usual slips: `var`, a `_` prefix, a method `;`, `any`, `Array<T>`, `==`, double quotes, a missing semicolon and a
# default export. It also uses every permission of plan 27 section 10.12.
PROJECT: dict[str, str] = {
    "tsconfig.json": (
        "{\n"
        "  // Compiler options of the demo application.\n"
        "  \"compilerOptions\": {\n"
        "    \"strict\": true,\n"
        "    \"jsx\": \"react-jsx\",\n"
        "    \"baseUrl\": \".\",\n"
        "    \"paths\": {\"@app/*\": [\"src/*\"]},\n"
        "  },\n"
        "}\n"
    ),
    "package.json": (
        "{\"name\": \"user-directory\", \"main\": \"./dist/index.js\", \"types\": \"./dist/index.d.ts\"}\n"
    ),
    "src/index.ts": (
        "/**\n"
        " * @fileoverview Public entry point of the user directory.\n"
        " */\n"
        "\n"
        "export {User, UserRole} from './models/user';\n"
        "export {UserService} from './services/user_service';\n"
        "export {formatName} from './utils/strings';\n"
    ),
    "src/models/user.ts": (
        "/**\n"
        " * @fileoverview User records of the directory.\n"
        " */\n"
        "\n"
        "/** Roles a user can hold. */\n"
        "export enum UserRole {\n"
        "  ADMIN = 'admin',\n"
        "  MEMBER = 'member',\n"
        "}\n"
        "\n"
        "/** A user of the directory. */\n"
        "export interface User {\n"
        "  readonly id: number;\n"
        "  name: string;\n"
        "  email?: string;\n"
        "  role: UserRole;\n"
        "}\n"
        "\n"
        "/** Number of users a page of the directory shows. */\n"
        "export const PAGE_SIZE = 20;\n"
        "\n"
        "/**\n"
        " * Whether a user can administrate the directory.\n"
        " * @param user The user to check.\n"
        " */\n"
        "export function isAdmin(user: User): boolean {\n"
        "  return user.role === UserRole.ADMIN;\n"
        "}\n"
    ),
    "src/services/user_service.ts": (
        "/**\n"
        " * @fileoverview Storage of the users, in memory.\n"
        " */\n"
        "\n"
        "import {PAGE_SIZE, User, UserRole} from '../models/user';\n"
        "import {formatName} from '../utils/strings';\n"
        "\n"
        "/** Error thrown when a user is not found. */\n"
        "export class UserNotFoundError extends Error {\n"
        "  constructor(readonly id: number) {\n"
        "    super(`user ${id} not found`);\n"
        "  }\n"
        "}\n"
        "\n"
        "/**\n"
        " * Stores the users of the directory and answers queries about them.\n"
        " *\n"
        " * Create one service per directory; it is not thread-safe.\n"
        " */\n"
        "export class UserService {\n"
        "\n"
        "  private readonly users = new Map<number, User>();\n"
        "  private nextId = 1;\n"
        "\n"
        "  constructor(private readonly owner: string) {}\n"
        "\n"
        "  /**\n"
        "   * Adds a user and returns it.\n"
        "   * @param name The full name of the user.\n"
        "   * @param role The role of the user.\n"
        "   */\n"
        "  add(name: string, role: UserRole = UserRole.MEMBER): User {\n"
        "    const user: User = {id: this.nextId++, name: formatName(name), role};\n"
        "    this.users.set(user.id, user);\n"
        "    return user;\n"
        "  }\n"
        "\n"
        "  /**\n"
        "   * Returns a user by id.\n"
        "   * @param id The id of the user.\n"
        "   */\n"
        "  get(id: number): User {\n"
        "    const user = this.users.get(id);\n"
        "    if (user === undefined) {\n"
        "      throw new UserNotFoundError(id);\n"
        "    }\n"
        "    return user;\n"
        "  }\n"
        "\n"
        "  /**\n"
        "   * Returns one page of users, sorted by name.\n"
        "   * @param page The page number, from 0.\n"
        "   */\n"
        "  page(page: number): User[] {\n"
        "    const sorted = [...this.users.values()].sort((a, b) => a.name.localeCompare(b.name));\n"
        "    return sorted.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);\n"
        "  }\n"
        "\n"
        "  /** Returns the names of every user, for the owner. */\n"
        "  names(): string[] {\n"
        "    const names: string[] = [];\n"
        "    this.users.forEach((user) => {\n"
        "      names.push(user.name);\n"
        "    });\n"
        "    return names;\n"
        "  }\n"
        "\n"
        "  /** Returns a description of the service. */\n"
        "  describe(): string {\n"
        "    return `${this.owner}: ${String(this.users.size)} users`;\n"
        "  }\n"
        "}\n"
    ),
    "src/utils/strings.ts": (
        "/**\n"
        " * @fileoverview Helpers for the text shown to the users.\n"
        " */\n"
        "\n"
        "/**\n"
        " * Formats a full name: trimmed, each word capitalised.\n"
        " * @param name The name to format.\n"
        " */\n"
        "export function formatName(name: string): string {\n"
        "  const words = name.trim().split(/\\s+/);\n"
        "  for (let i = 0; i < words.length; i++) {\n"
        "    words[i] = words[i].charAt(0).toUpperCase() + words[i].slice(1);\n"
        "  }\n"
        "  return words.join(' ');\n"
        "}\n"
        "\n"
        "/**\n"
        " * Whether a text holds something other than spaces.\n"
        " * @param text The text to check.\n"
        " */\n"
        "export function hasText(text: string | undefined): boolean {\n"
        "  const present = !!text;\n"
        "  return present && Boolean(text?.trim());\n"
        "}\n"
        "\n"
        "/**\n"
        " * Indents every line of a text with two spaces.\n"
        " * @param text The text to indent.\n"
        " */\n"
        "export function indent(text: string): string {\n"
        "  return `\n"
        "  ${text.split('\\n').join('\\n  ')}\n"
        "`;\n"
        "}\n"
        "\n"
        "/**\n"
        " * Numbers every line of a text.\n"
        " * @param lines The lines to number.\n"
        " */\n"
        "export function numbered(lines: string[]): string[] {\n"
        "  return lines.map(line => `${lines.indexOf(line) + 1}: ${line}`);\n"
        "}\n"
    ),
    "src/components/user_card.tsx": (
        "/**\n"
        " * @fileoverview Card that shows one user.\n"
        " */\n"
        "\n"
        "import {User} from '../models/user';\n"
        "import {hasText} from '../utils/strings';\n"
        "\n"
        "/** Properties of a user card. */\n"
        "export interface UserCardProps {\n"
        "  user: User;\n"
        "  onSelect: (id: number) => void;\n"
        "}\n"
        "\n"
        "/**\n"
        " * Shows the name and the email of a user.\n"
        " * @param props The user and the selection callback.\n"
        " */\n"
        "export function UserCard(props: UserCardProps) {\n"
        "  const {user, onSelect} = props;\n"
        "  return (\n"
        "    <div className=\"user-card\" onClick={() => onSelect(user.id)}>\n"
        "      <h2>{user.name}</h2>\n"
        "      {hasText(user.email) && <p>{user.email}</p>}\n"
        "    </div>\n"
        "  );\n"
        "}\n"
    ),
    "src/types/globals.d.ts": (
        "/**\n"
        " * @fileoverview Globals the host page defines.\n"
        " */\n"
        "\n"
        "declare global {\n"
        "  interface Window {\n"
        "    /** Name of the directory shown in the title. */\n"
        "    directoryName: string;\n"
        "  }\n"
        "}\n"
        "\n"
        "export {};\n"
    ),
    "src/legacy/report.ts": (
        "/**\n"
        " * @fileoverview Plain-text reports of the directory, written before the style guide was adopted.\n"
        " */\n"
        "\n"
        "import {User, UserRole} from '../models/user';\n"
        "import {formatName} from '@app/utils/strings';\n"
        "\n"
        "var reportCount = 0;\n"
        "\n"
        "/** Cache of the reports already built, by title. */\n"
        "export class ReportCache {\n"
        "  private _entries = new Map<string, string>();\n"
        "\n"
        "  /**\n"
        "   * Returns a cached report.\n"
        "   * @param title The title of the report.\n"
        "   */\n"
        "  get(title: string): string | undefined {\n"
        "    return this._entries.get(title);\n"
        "  };\n"
        "}\n"
        "\n"
        "/**\n"
        " * Builds the report of some users.\n"
        " * @param users The users to list.\n"
        " * @param title The title of the report.\n"
        " */\n"
        "export function buildReport(users: User[], title: any): string {\n"
        "  reportCount++;\n"
        "  const lines: Array<string> = [];\n"
        "  for (const user of users) {\n"
        "    if (user.email == null) continue;\n"
        "    if (user.role == UserRole.ADMIN) {\n"
        "      lines.push(formatName(user.name) + \" (admin)\")\n"
        "    }\n"
        "    lines.push(`${formatName(user.name)} <${user.email}>`);\n"
        "  }\n"
        "  return title + '\\n' + lines.join('\\n');\n"
        "}\n"
        "\n"
        "export default buildReport;\n"
    ),

}

# Findings of PROJECT with the `typescript:google` preset (review items of manual rules excluded: they are asked on
# every target).
EXPECTED: list[tuple[str, int, str]] = sorted([
    ("src/components/user_card.tsx", 9, "TSGOOGLE-S13"), ("src/components/user_card.tsx", 18, "TSGOOGLE-S13"),
    ("src/components/user_card.tsx", 18, "TSGOOGLE-T5"), ("src/index.ts", 5, "TSGOOGLE-S18"),
    ("src/legacy/report.ts", 6, "TSGOOGLE-S7"), ("src/legacy/report.ts", 8, "TSGOOGLE-V1"),
    ("src/legacy/report.ts", 11, "TSGOOGLE-S13"), ("src/legacy/report.ts", 12, "TSGOOGLE-C13"),
    ("src/legacy/report.ts", 12, "TSGOOGLE-N3"), ("src/legacy/report.ts", 20, "TSGOOGLE-C4"),
    ("src/legacy/report.ts", 28, "TSGOOGLE-S13"), ("src/legacy/report.ts", 28, "TSGOOGLE-T15"),
    ("src/legacy/report.ts", 30, "TSGOOGLE-T11"), ("src/legacy/report.ts", 33, "TSGOOGLE-K20"),
    ("src/legacy/report.ts", 34, "TSGOOGLE-P1"), ("src/legacy/report.ts", 34, "TSGOOGLE-X8"),
    ("src/legacy/report.ts", 41, "TSGOOGLE-S12"), ("src/legacy/report.ts", 41, "TSGOOGLE-S13"),
    ("src/models/user.ts", 26, "TSGOOGLE-S13"), ("src/services/user_service.ts", 9, "TSGOOGLE-S13"),
    ("src/types/globals.d.ts", 5, "TSGOOGLE-X15"), ("src/utils/strings.ts", 30, "TSGOOGLE-S13"),
    ("src/utils/strings.ts", 40, "TSGOOGLE-S13"),
])

# Findings of EXPECTED of severity minor and above, which fail the run (`fail_on = minor` of the preset).
COUNTED: int = 9

# Rules of the safe fixes PROJECT needs: the method `;`, the quotes and the missing semicolon of the legacy module.
FIXED_RULES: frozenset[str] = frozenset({"TSGOOGLE-C4", "TSGOOGLE-P1", "TSGOOGLE-X8"})

# Rule count of the `google` set (plan 27, section 17).
GOOGLE_RULES: int = 210

# Section of the Google TypeScript Style Guide every `docs_url` of the set points into.
GUIDE_URL: str = "https://google.github.io/styleguide/tsguide.html"

# Code allowed by the permissions of plan 27 section 10.12, one snippet per permission; no rule may report it.
PERMISSIONS: dict[str, dict[str, str]] = {
    "blank_lines_in_class": {
        "src/counter.ts": "class Counter {\n\n  private count = 0;\n\n  increment(): number {\n    return ++this.count;\n  }\n\n}\n\n"
                          "console.log(new Counter().increment());\n",
    },
    "arrow_parameter_parentheses": {
        "src/numbers.ts": "const doubled = [1, 2].map(x => x * 2);\nconst tripled = [1, 2].map((x) => x * 3);\nconsole.log(doubled, tripled);\n",
    },
    "template_indentation": {
        "src/page.ts": "const name = 'world';\nconst page = `\n    <p>\n        Hello ${name}\n  </p>\n`;\nconsole.log(page);\n",
    },
    "no_import_type": {
        "src/area.ts": "import {Shape} from './shape';\n\nfunction area(shape: Shape): number {\n  return shape.width * shape.height;\n}\n\n"
                       "console.log(area({width: 1, height: 2}));\n",
        "src/shape.ts": "/** A rectangle. */\nexport interface Shape {\n  width: number;\n  height: number;\n}\n",
    },
    "for_each_and_indexed_for": {
        "src/loops.ts": "const values = [1, 2, 3];\nvalues.forEach((value) => {\n  console.log(value);\n});\n"
                        "for (let i = 0; i < values.length; i++) {\n  console.log(values[i]);\n}\n",
    },
    "string_boolean_double_bang": {
        "src/coercion.ts": "const count = 3;\nconst label = String(count);\nconst present = Boolean(label);\nconst truthy = !!label;\n"
                           "console.log(label, present, truthy);\n",
    },
}

# A module with the `var`, `let` and brace slips that an unsafe fix must leave alone or fix without changing what the
# code does (plan 28, D-05 to D-07): a redeclared `var` and `let`, a `var` read outside its block, a loop variable
# captured by a closure, and a function whose `var`s and unbraced `if` can be fixed.
DECLARATIONS: str = (
    "export {};\n"
    "var c = 1;\n"
    "var c = 2;\n"
    "{ var k = 2; }\n"
    "console.log(k, c);\n"
    "for (var i = 0; i < 3; i++) {\n"
    "  setTimeout(() => console.log(i));\n"
    "}\n"
    "let d = 1;\n"
    "let d = 2;\n"
    "console.log(d);\n"
    "function f(x: number): number {\n"
    "  var total = 0;\n"
    "  for (var j = 0; j < x; j++) {\n"
    "    total += j;\n"
    "  }\n"
    "  if (x > 1)\n"
    "    console.log(x);  // big\n"
    "  return total;\n"
    "}\n"
    "f(1);\n"
)

# DECLARATIONS after `jccs check --fix --unsafe-fixes`: only the function changes.
DECLARATIONS_FIXED: str = DECLARATIONS.replace("  var total", "  let total").replace("for (var j", "for (let j") \
    .replace("  if (x > 1)\n    console.log(x);  // big\n", "  if (x > 1) {\n    console.log(x);  // big\n  }\n")



def _assert_permission(name: str) -> None:
    """
        A snippet of PERMISSIONS checked with the `typescript:google` preset: no finding of an automatic or heuristic
        rule, exit code OK, no internal error.

        Parameters
        ----------
        name : str
            Key of PERMISSIONS.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(PERMISSIONS[name], preset_config("google"), addons=(ADDON,))
    Assertion.eq((rule_findings(result), result.outcome.exit_code), ([], ExitCode.OK), f"{name}: no finding")
    Assertion.eq(internal_errors(result), [], f"{name}: no analysis, syntax or internal error")


def JT_google_project_findings() -> None:
    """
        The `typescript:google` preset on a realistic project reports the expected findings, every code is
        `TSGOOGLE-`, review items (manual and heuristic rules) are info and never counted, and the minor findings fail
        the run (exit code 84).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check(PROJECT, preset_config("google"), addons=(ADDON,))
    Assertion.eq(internal_errors(result), [], "no analysis, syntax or internal error")
    Assertion.eq([item for item in rule_findings(result) if item[2].startswith("TSGOOGLE-")], EXPECTED, "findings")
    reviews: list[Any] = [diagnostic for diagnostic in result.diagnostics if diagnostic.review and diagnostic.code.startswith("TSGOOGLE-")]
    Assertion(len(reviews) > 0 and all(diagnostic.severity.name == "INFO" for diagnostic in reviews), "review items, info only")
    Assertion.eq((result.outcome.exit_code, result.outcome.counted), (ExitCode.FINDINGS, COUNTED), "exit code and counted findings")
    Assertion.eq(sorted({code for _, _, code in findings(result) if not code.startswith("TSGOOGLE-")} - {"C-O1"}), [],
                 "no other code but the repository review of the vanilla C set")


def JT_google_rules_cite_their_section() -> None:
    """
        Every rule of the `google` set is active with the preset, has a `TSGOOGLE-` code, a non-empty `[standard] ref`
        and a `docs_url` to that section of the Google guide.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({"src/empty.ts": ""}, preset_config("google"), addons=(ADDON,))
    rules: list[Any] = [bound.rule for bound in result.report.plan.rules if bound.rule.language == "typescript"]
    Assertion.eq(len(rules), GOOGLE_RULES, "rules of the set")
    Assertion.eq([rule.code for rule in rules if not rule.code.startswith("TSGOOGLE-")], [], "codes")
    Assertion.eq([rule.code for rule in rules if not rule.standard.ref], [], "non-empty [standard] ref")
    Assertion.eq([rule.code for rule in rules if rule.docs_url != f"{GUIDE_URL}#{rule.standard.ref}"], [], "docs_url of the cited section")


def JT_google_permission_blank_lines_in_class() -> None:
    """
        Blank lines inside class braces are free (`#class-members`): never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("blank_lines_in_class")


def JT_google_permission_arrow_parameter_parentheses() -> None:
    """
        Parentheses around a single arrow parameter are optional: both forms are never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("arrow_parameter_parentheses")


def JT_google_permission_template_indentation() -> None:
    """
        Indentation inside a multi-line template literal is free: never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("template_indentation")


def JT_google_permission_no_import_type() -> None:
    """
        `import type` is optional: a plain import used only as a type is never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("no_import_type")


def JT_google_permission_for_each_and_indexed_for() -> None:
    """
        `forEach` and the indexed `for` loop are allowed: never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("for_each_and_indexed_for")


def JT_google_permission_string_boolean_double_bang() -> None:
    """
        `String()`, `Boolean()` and `!!` outside conditions are allowed coercions: never reported.

        Returns
        ----------
        None
            Nothing.
    """
    _assert_permission("string_boolean_double_bang")


def JT_google_fix_run() -> None:
    """
        `jccs check --fix` with the `typescript:google` preset fixes the method `;`, the quotes and the missing
        semicolon of the legacy module only, every change is the same program for the verifier, a second run changes
        nothing, and the result checked again has no finding of the fixed rules and keeps the others.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: dict[str, str] = assert_safe_fix_run(PROJECT, preset_config("google"), "google")
    Assertion.eq(sorted(path for path in PROJECT if fixed[path] != PROJECT[path]), ["src/legacy/report.ts"], "only the legacy module changes")
    Assertion.eq(fixed["src/legacy/report.ts"], PROJECT["src/legacy/report.ts"].replace("    return this._entries.get(title);\n  };\n", "    return this._entries.get(title);\n  }\n")
                 .replace('" (admin)")\n', "' (admin)');\n"), "legacy module fixed")
    result: CheckResult = run_check(fixed, preset_config("google"), addons=(ADDON,))
    Assertion.eq([item for item in rule_findings(result) if item[2].startswith("TSGOOGLE-")], [item for item in EXPECTED if item[2] not in FIXED_RULES],
                 "fixed findings gone, the others kept")

def JT_google_unsafe_declaration_fix_run() -> None:
    """
        `bin/jccs check --fix --unsafe-fixes` with the `typescript:google` preset leaves the redeclared `var` and `let`,
        the `var` read outside its block and the loop variable captured by a closure alone, replaces the other `var`s,
        puts the closing brace of the `if` after the comment of its body, and a second run changes nothing. Skipped when
        the JCCS launcher is not reachable.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-") as directory:
        root: Path = Path(directory) / "project"
        write_project(root, {"src/declarations.ts": DECLARATIONS, ".JCCS/jccs.ini": "[addons]\nenable = typescript\n\n" + preset_config("google")})
        global_dir: Path = Path(directory) / "global"
        first: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Traceback" not in first.stdout + first.stderr, "first run: no traceback")
        fixed: str = (root / "src/declarations.ts").read_text(encoding="utf-8")
        Assertion.eq(fixed, DECLARATIONS_FIXED, "only the safe declarations and the braces change")
        second: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--fix", "--unsafe-fixes")
        Assertion("Fixed: 0 fix(es)" in second.stdout, f"second run fixes nothing: {second.stdout[-200:]!r}")
        Assertion.eq((root / "src/declarations.ts").read_text(encoding="utf-8"), fixed, "second run changes nothing")



# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Runs of the `google` ruleset (plan 27, section 13.1): a realistic project with its expected findings, the rule
# references, the permissions of section 10.12, the safe fixes and the unsafe declaration and brace fixes.
JTT_TYPESCRIPT_RUNS_Google: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Google.fetch()
if not JCCS_LAUNCHER.is_file():
    print(f"JT_google_unsafe_declaration_fix_run skipped: {JCCS_LAUNCHER} not found (the addon is not inside a JCCS checkout).")
    JTT_TYPESCRIPT_RUNS_Google.get_tests()["JT_google_unsafe_declaration_fix_run"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Google.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Google))
