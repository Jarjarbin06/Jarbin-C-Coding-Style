# 11: Testing and quality assurance

Code:    tests/, sources/selftest/, sources/subcommands/test/, Makefile
Plans:   01-core-architecture.md, 02-cli-specification.md, 03-rule-system.md, 07-automatic-fixing.md,
         08-output-and-reporting.md, 09-performance.md, 12-distribution-and-maintenance.md, 13-insights.md,
         14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md, 18-addon-system.md,
         19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-10
Status:  partial
Version: 2.2.0
Prefix:  QA-

How JCCS is tested: the JarTest suite of the repository, the self-test shipped with the program, the quality gates,
and how each 2.2.0 feature is tested.

## 1. Purpose and scope

People use the output of JCCS to gate merges and grades. False negatives hide problems, false positives erode
trust, and non-determinism breaks CI. The test strategy covers, in this order: rule correctness on real C, contract
stability (CLI, schemas, exit codes), determinism, robustness against hostile input, and safe fixing.

In scope: unit, integration, regression, performance and compatibility testing; the shipped self-test (`jccs test`);
quality gates; the test plan of the 2.2.0 features (plans 13 to 17).

Out of scope: the benchmark harness itself (plan 09), the release pipeline (plan 12).

The suite uses JarTest (`jarbin-toolkit-jartest`, development dependency) and never pytest or unittest. How the
suite is laid out, collected and extended is described in `devs/docs/tests.md`; this plan holds the decisions behind
it and the intended coverage.

## 2. Test levels and layout

The suite is one JarTest tree: a main suite (`tests/__main__.py:JTT_JCCS`), global groups for the top-level modules
of `sources/`, and one area per layer (`tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py`).

```text
tests/
  __main__.py              main suite JTT_JCCS
  JT/
    helpers.py             suite_exit_code, expect_error
    JT_JCCS_Constants.py   global groups (constants, enums, errors)
    CLI/                   sources/cli/
    ANALYSIS/              sources/analysis/
    RULES/                 sources/rules/, sources/configs/ini.py
    ENGINE/                sources/engine/, sources/cache/, sources/configs/project.py
    FIXERS/                sources/fixers/
    APPLICATION/           end to end through sources/application.py:main, one group per subcommand
sources/selftest/          packaged subset run by jccs test in every installation (section 8)
```

| Level       | Scope                                                             | Where                                               | Speed target       |
|-------------|-------------------------------------------------------------------|-----------------------------------------------------|--------------------|
| Unit        | One module, no I/O (fakes through `sources/services.py:Services`) | `CLI`, `ANALYSIS`, `RULES`, `FIXERS`, global groups | whole suite < 30 s |
| Rule        | One rule on its `[example:*]` sections                            | `ENGINE/Examples`, `selftest/`                      | with unit          |
| Integration | Engine, config, rules and renderers on small temp projects        | `ENGINE`                                            | < 2 min            |
| End to end  | `main(argv)` with in-memory streams, real files in temp dirs      | `APPLICATION` (`run_main`)                          | < 3 min            |
| Real shells | bash, zsh, fish, git, pty driven as subprocesses                  | `APPLICATION/Completion`, `Integrations`            | with end to end    |
| Scheduled   | Parity, corpus regression, fuzz, benchmarks                       | not built (section 6, 7, 9)                         | nightly            |

End-to-end tests call `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py:run_main` in process instead of starting
`python -m ...` as a subprocess: same argument parsing, same exit codes, no interpreter start-up per case. Behaviour
that needs a real process (shells, a terminal, signals) runs as a subprocess of `bin/jccs`.

## 3. Unit tests

Priority modules and what MUST be pinned down:

| Module            | Key tests                                                                                                         | Group                                  |
|-------------------|-------------------------------------------------------------------------------------------------------------------|----------------------------------------|
| `analysis/lexer`  | Losslessness, never raises, line splices, unterminated strings and comments, EOL variants, BOM, multibyte columns | `ANALYSIS/Lexer`, `Source`             |
| `configs/ini`     | Dialect violations, `file:line` provenance, append (`key+`) semantics                                             | `RULES/Ini`                            |
| `configs/project` | Precedence, list merge, unknown keys                                                                              | `ENGINE/Project`                       |
| `rules` loader    | Metadata validation, argument coercion and ranges, selector resolution, aliases                                   | `RULES/Loader`, `Catalog`, `Arguments` |
| `diagnostics`     | Ordering, de-duplication, caps, fingerprints, suppression grammar, baseline matching                              | `ENGINE/Runner`                        |
| `fixers`          | Overlap resolution, edit application, whitespace-only invariant, journal and rollback                             | `FIXERS/Fixers`, `APPLICATION/Fix`     |
| `engine/outcome`  | Threshold, budget and `--exit-zero` truth table (plan 02 §4.3)                                                    | `APPLICATION/Check`                    |
| `cli`             | Every conflict row K1 to K15, "did you mean", help output                                                         | `CLI/Parser`, `APPLICATION/Entry`      |

The byte-exact INI round trip and single-line edits of the `rule` editor are tested in `APPLICATION/Rule`.

## 4. Rule tests

Each rule file carries `[example:*]` sections (plan 03) with a bad or good source and its expected findings and
fixes. `sources/engine/examples.py` runs them; `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py:JT_builtin_rule_examples`
runs every example of every built-in rule, and `selftest/` runs the same examples in every installation, so the
documentation of a rule cannot drift from its behaviour.

- A rule MUST have at least one failing and one passing example; a meta-test fails when one is missing or its
  metadata is incomplete.
- Severity, message text and fix output are asserted by the example runner, not by line markers alone.
- Project-level rules (files organisation) use fixture trees under `sources/rules/categories/<category>/fixtures/`.

Inline expectation markers in C fixtures (QA-02, deferred) remain an option for rules whose examples grow large:

| Marker                 | Meaning                                                               |
|------------------------|-----------------------------------------------------------------------|
| `//~ <rule-id>`        | A diagnostic of that rule is expected on this line                    |
| `//~^ <rule-id>`       | A diagnostic is expected on the previous line                         |
| `//~ <rule-id> @<col>` | A diagnostic is expected at that column                               |
| (no marker)            | No diagnostic expected on the line (any extra finding fails the test) |

## 5. Integration and end-to-end tests

Integration tests run in process on temp projects: discovery with include, exclude and git lists, config discovery,
cache hit and miss correctness (`ENGINE/Cache`, `ENGINE/Incremental`), suppression flow, fix pipeline, every
renderer.

End-to-end tests are table-driven: `(argv, files, env) -> (exit code, stdout, stderr)`.

| Suite       | Contract                                                                  | Group              | Status      |
|-------------|---------------------------------------------------------------------------|--------------------|-------------|
| Exit codes  | One case per code of plan 02 §8                                           | `Check`, `Entry`   | implemented |
| Conflicts   | One case per K1 to K15 row, asserting exit 2 and the message              | `Check`, `Fix`     | implemented |
| Streams     | `check --format json` prints only JSON on stdout; warnings only on stderr | `Formats`          | implemented |
| Determinism | `--ci` run twice gives byte-identical reports                             | `Formats`          | partial     |
| Environment | `NO_COLOR`, `FORCE_COLOR`, `CI`, `GITHUB_ACTIONS`                         | `Check`, `Formats` | implemented |
| Git         | `--changed-only` with renames, `:staged`, real repositories               | `Integrations`     | implemented |
| Fix         | `--fix`, `--fix --diff`, `--rollback`, interrupted write                  | `Fix`              | implemented |
| Update      | Offline behaviour, unsupported install method, fake network and runner    | `Update`           | implemented |
| Docs        | Generated reference up to date, `docs/STYLE.md` rules, links, anchors     | `Docs`             | implemented |

Golden outputs (help text, reports) are compared in the group that owns them. A scripted update of golden files with
reviewed diffs (QA-03) is proposed and not built: today expectations are edited by hand in the test file, and every
expectation change is reviewed in the pull request.

## 6. Regression testing

- Every bug fix adds a test that fails before the fix.
- Corpus snapshots (proposed): run JCCS on pinned real-world C projects, fetched by a script and never committed,
  and snapshot the diagnostic counts per rule per project. A rule behaviour change updates the snapshot on purpose,
  which makes drift visible in review.
- False-positive review: each new or changed rule is run on clean and real-world sources; findings are triaged
  before merge (rule definition of done, plan 03).
- Schema compatibility: reports of a released version MUST still validate against the current schema for the same
  `schema_version` (`APPLICATION/Info` checks the schema contract).

## 7. Property-based, fuzz and differential testing

| Technique              | Targets                                         | Properties                                                                                                   | Status      |
|------------------------|-------------------------------------------------|--------------------------------------------------------------------------------------------------------------|-------------|
| Property-based (QA-07) | Lexer, INI, edits, fingerprints, column mapping | Losslessness; no exception on arbitrary text or bytes; fix idempotence; fingerprint stable under line shifts | proposed    |
| Fuzzing (nightly)      | Lexer, parser, suppression and config readers   | No crash, no hang beyond budget, bounded memory                                                              | proposed    |
| Differential (QA-06)   | JCCS against the official Epitech checker       | Per-rule agreement, false positive and negative lists, parity percentage over time; never gating             | deferred    |
| Metamorphic            | Fixers                                          | Safe fixes never change the non-whitespace token stream; a second run changes nothing                        | implemented |

Property-based tests, when built, run inside JarTest functions: the generator library is called from a `JT_*`
function and the failing example is reported through `Assertion`.

The parser is hand-written (plan 04); the tree-sitter rows of earlier drafts (fuzzing the binding, dependency
version matrix) do not apply.

## 8. Self-test shipped with the program

`tests/` is not in the wheel, so `jccs test` cannot depend on it. `jccs test` runs two suites through one JCCS runner
built on the JarTest objects (no output parsing):

- `selftest/...` (`sources/selftest/cases.py`, shipped): environment checks (Python, pinned dependencies, built-in
  rules), every `[example:*]` of every rule (findings and fixes), and golden runs (lossless lexer, config template,
  sample project findings and exit code, every report format with the JSON report validated against the shipped
  schema, fix round trip).
- `jartest/...`: the development suite of `tests/` (`sources/subcommands/test/runner.py:jartest_cases`), run when the
  installation has `tests/` and `jarbin-toolkit-jartest`; otherwise skipped with a notice (exit 4 when `--filter`
  targets it).

| Aspect | Decision                                                                                                                                                  |
|--------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| Runner | `sources/subcommands/test/runner.py`, on JarTest objects; output captured per test; each test in a fresh `Benchmark`                                      |
| Flags  | `--filter` (glob on IDs or a group prefix such as `jartest/CLI`), `--list`, `--seed`, `--timeout` (per test, `SIGALRM`), `-f text`, `json`, `junit`, `-o` |
| Exit   | 0 pass, 84 any failure or error, 2 empty selection or unsupported `--timeout`, 4 JarTest suite targeted but unavailable                                   |
| Scope  | Fast (< 10 s); proves the installed tool works, not full development coverage                                                                             |

`--list` conflicts with `--seed` and `--timeout` and cannot be JUnit. `--timeout` needs POSIX interval timers
(`sources/subcommands/test/runner.py:timeout_supported`); elsewhere it is refused with exit 2.

2.2.0 adds shipped cases: every preset of `sources/configs/presets/` loads and validates, `explain` renders every
built-in code, and the score formula table of section 10.9 holds.

3.0.0 adds a third family of ids, `addons/<name>/...`, for every installed addon unless `--no-addons` (plan 18
§12.3): `addons/<name>/manifest`, `addons/<name>/rules/<category>/<rule>/<example>` and
`addons/<name>/selftest/<case>` (the `SelfTestCase` objects of the manifest `selftest` function). `--filter
addons/python/*` selects one addon; a failing addon case exits 84 and never stops the other cases (section 10.11).

## 9. Performance tests

Owned by plan 09; run as CI jobs when CI exists: benchmark harness on fixed corpora with trend recording, start-up
import-time budget, peak-memory check. Warn-only at plus or minus 15 percent first, gating after the baselines are
stable. The cache correctness tests (`ENGINE/Incremental`) are functional, not performance, tests.

## 10. Testing the 2.2.0 and 3.0.0 features

Every 2.2.0 feature MUST land with its JarTest groups in the same change (project rule, `.claude/CLAUDE.md`). Common
rules for this section:

- No test sleeps. Time, polling and waiting are injected; a test drives a loop step by step.
- No test touches the user's home: every test that runs a command which may record history sets `JCCS_GLOBAL_DIR`
  to a `tempfile.TemporaryDirectory()` in the `env` given to `run_main` or to the subprocess. A shared helper
  `tests/JT/helpers.py:global_dir` (to add) returns such an environment.
- No network: `doctor` runs with `--offline` or a fake fetcher, like `APPLICATION/Update`.
- External tools (bash, zsh, fish, git, notify-send, Textual) are optional: a missing tool skips its part with
  `Assertion(True, "<tool> not installed: skipped")`, the pattern of
  `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Completion.py:JT_completion_shells`.
- Read-only commands are checked by a tree snapshot: list every path, size and mtime under the project and the
  global directory before and after the command, and assert equality (plan 01 invariants).

### 10.1 Target groups

New areas mirror the new packages of `tree.md`; command-line behaviour goes to `APPLICATION`.

| Group (to add)                                   | Covers                                                                                    |
|--------------------------------------------------|-------------------------------------------------------------------------------------------|
| `INSIGHTS/JT_INSIGHTS_JCCS_Store.py`             | `sources/insights/store.py`: location, creation mode, schema, migrations, WAL, corruption |
| `INSIGHTS/JT_INSIGHTS_JCCS_Recorder.py`          | Run rows, `projects/<id>.json`, `.JCCS/status`, scope, retention, privacy                 |
| `INSIGHTS/JT_INSIGHTS_JCCS_Score.py`             | Score formula and grade table                                                             |
| `INSIGHTS/JT_INSIGHTS_JCCS_Stats.py`             | Aggregations, density, top N ordering                                                     |
| `INSIGHTS/JT_INSIGHTS_JCCS_Badge.py`             | SVG badge and shields JSON                                                                |
| `WATCH/JT_WATCH_JCCS_Poller.py`                  | Change detection on snapshots, debounce, re-discovery                                     |
| `WATCH/JT_WATCH_JCCS_Loop.py`                    | Loop driven step by step with a fake clock                                                |
| `INTEGRATIONS/JT_INTEGRATIONS_JCCS_Notify.py`    | Backend choice, message text, urgency, rate limit, through a recorder                     |
| `INTEGRATIONS/JT_INTEGRATIONS_JCCS_Shell.py`     | Prompt snippets in real shells                                                            |
| `EXPLAIN/JT_EXPLAIN_JCCS_Model.py`               | Explanation model of every built-in code, fallbacks                                       |
| `SETUP/JT_SETUP_JCCS_Presets.py`                 | Presets load, validate, give the documented verdict settings                              |
| `SETUP/JT_SETUP_JCCS_Doctor.py`                  | Each doctor check on a crafted environment                                                |
| `UI/JT_UI_JCCS_Screens.py`                       | Textual pilot: screens, keys, mouse                                                       |
| `ENGINE/JT_ENGINE_JCCS_GlobalConfig.py`          | `sources/configs/global_config.py`, precedence, invalid file ignored with a warning       |
| `APPLICATION/JT_APPLICATION_JCCS_Watch.py`       | `jccs watch` flags, refusals, exit codes, `--on-change`                                   |
| `APPLICATION/JT_APPLICATION_JCCS_Explain.py`     | `jccs explain` and `check --explain`                                                      |
| `APPLICATION/JT_APPLICATION_JCCS_Stats.py`       | `jccs stats`                                                                              |
| `APPLICATION/JT_APPLICATION_JCCS_Score.py`       | `jccs score`, `--fail-under`, `--badge`, `--shields`                                      |
| `APPLICATION/JT_APPLICATION_JCCS_History.py`     | `jccs history`, `--forget`, `--graph`, `--projects`                                       |
| `APPLICATION/JT_APPLICATION_JCCS_Doctor.py`      | `jccs doctor`, `--fix`, `--json`, exit codes                                              |
| `APPLICATION/JT_APPLICATION_JCCS_Init.py`        | `jccs init`, presets, hooks, wizard, `--dry-run`                                          |
| `APPLICATION/JT_APPLICATION_JCCS_Prompt.py`      | `jccs prompt --shell`, `--status`                                                         |
| `APPLICATION/JT_APPLICATION_JCCS_Ui.py`          | `jccs ui` refusals (no TTY, Textual missing)                                              |
| `APPLICATION/JT_APPLICATION_JCCS_Display.py`     | `--group-by`, `--top`, `--since-last`, K20 to K30                                         |
| `APPLICATION/JT_APPLICATION_JCCS_Interactive.py` | `check --fix -i`, K16 to K19                                                              |

Each new area gets its aggregator `tests/JT/JT_<AREA>.py`, its import in `tests/__main__.py` and its rows in
`devs/docs/tests.md` §3 and §5.

### 10.2 Watch

- `sources/watch/poller.py` MUST separate the snapshot (paths with mtime and size) from the comparison, so tests
  compare two snapshots without touching the disk, and also run on a temp project where files are changed with
  `os.utime` to set explicit mtimes (no wait for the filesystem clock).
- `sources/watch/loop.py` MUST receive its clock and its wait function as parameters. Tests pass a fake clock and a
  wait function that advances it, then run the loop one step at a time: N changes inside the debounce window give
  one run; a change during a run gives exactly one following run; `q` on the injected stdin stops with exit 0.
- Each run uses the cache: the test asserts the cache hit count of the second run (only the changed file parsed).
- `New` and `Fixed` between iterations, the header line, `--no-clear`, non-TTY output without clear codes, and JSON
  mode (one compact object per line) are asserted on the captured stdout.
- `--on-change`: a temp shell script records its environment (`JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW`, `JCCS_FIXED`)
  to a file; a failing command is reported on stderr and the loop continues; the command is not run after an exit 1
  to 4 check.
- History: after N iterations the global store of the temp `JCCS_GLOBAL_DIR` holds no new row; `.JCCS/status` holds
  the last iteration.
- Refusals and exit codes of `watch` (plan 14) are one table-driven test.

### 10.3 Notifications

The notify backends (`notify-send`, `gdbus`) are reached through one backend interface. Tests replace it with a
recorder that stores each `(title, body, urgency)`. Asserted: `--notify-on change|new|always`, urgency `critical` on
PASSED to FAILED, the rate limit of one notification per 2 s against the fake clock, and a single warning when no
backend exists. Backend selection is tested with a temp `PATH` holding fake `notify-send` or `gdbus` scripts that
write their arguments to a file.

### 10.4 Insights: global store, history, stats

- Every test sets `JCCS_GLOBAL_DIR` to a temp dir; the store is created with mode `0700` on first write, and never
  by `explain`, `prompt --status`, `doctor` without `--fix`, or `history` without a store.
- The recording matrix of plan 13 is one table: each excluding flag (`--no-history`, `--ci`, `--stdin`, `--diff`,
  `--rollback`, config `history = false`, a global `false` under a project `true`) gives no row; `--extreme-silent`
  and `--exit-zero` give a row; scope `full` or `partial` follows the rules of plan 13.
- Timestamps come from an injected clock so that `history --since 7d` and retention (`[history] limit`) are
  deterministic.
- Migrations: a test builds a store of each previous schema version with raw SQL, opens it, and asserts the current
  version and the preserved rows. A store with a newer schema version is not written to and `check` keeps its exit
  code.
- Corruption: a store file with random bytes gives a stderr warning, no row, the same exit code; `doctor --fix`
  moves it to `<name>.corrupt-<timestamp>`.
- Concurrency: two subprocesses record into the same store; both rows are present (WAL, `busy_timeout`).
- Privacy: the C sources hold a canary string in a comment and a string literal; no file under the global directory
  and no `.JCCS/status` contains it.
- `history --forget --all` without TTY and without `-y` exits 2; with `-y` it leaves no project row and no
  `projects/*.json`.

### 10.5 Display pipeline: group-by, top, since-last, explain

- Determinism: each of `--group-by file|rule|severity`, with and without `--top N`, run twice and with files created
  in a different order, gives byte-identical stdout. Ties are ordered by name (plan 08).
- The pipeline order of plan 08 is asserted with a project where `--min-severity` and `--since-last` both drop
  diagnostics, and `New`/`Fixed` count only shown severities (K25).
- `--since-last` with no previous full run prints the notice and treats every diagnostic as new; after a fix, the
  fixed fingerprints are counted; with a positional PATH, `Fixed` only counts paths among the analysed files.
- The exit code is compared with and without every display flag on the same project: always equal (verdict
  invariant, plan 01).
- `--explain`: text lines `why:` and `see:`, `diagnostics[].explanation` in JSON, `rule.help.markdown` in SARIF;
  junit and github outputs are byte-identical with and without `--explain`.
- K20 to K30: one table-driven test, exit code and message.

### 10.6 Interactive fix

- In process: `run_main` with a fake TTY (a `StringIO` whose `isatty` returns true, seen through
  `sources/services.py:Services.is_tty`) and scripted answers. Asserted for each answer `y`, `n`, `a`, `A`, `q`,
  `?`: the written files, and the journal holding exactly the accepted edits; `--rollback` restores the files.
- Through a pty: one subprocess test runs `bin/jccs check --fix -i` on `pty.openpty()` descriptors, answers with
  writes and reads with `select` and a deadline (no sleep). It covers the real TTY check (K19) and Ctrl-C (`\x03`):
  nothing written for the current file, earlier files kept, exit 130.
- Without a TTY on stdin or stdout: exit 2 with `--interactive needs a terminal`.

### 10.7 Shell prompt

- `jccs prompt --shell bash|zsh|fish` output is sourced in the real shell when installed (as
  `JT_completion_shells` does), in a temp project whose `.JCCS/status` is written by the test for each state
  (`pass`, `fail`, `error`) and with an epoch older than one hour (`~` marker).
- The snippet MUST use builtins only: the test runs the shell with `PATH` set to an empty directory, so any external
  command fails the test.
- `starship` and `p10k` snippets are compared with expected text; they run only when the tool is installed.
- `prompt --status` output matches the shell output for the same status file, for each `--symbols` value.

### 10.8 Terminal UI

- Textual is in the development dependency group (pinned), so CI runs the UI tests; on an installation without
  Textual the `UI` area is skipped with a notice.
- Each `JT_*` function runs `asyncio.run(...)` around `App.run_test()`, and drives the app with the pilot: key
  presses (`j`, `k`, `/`, `?`, `q`, `ctrl+p`), mouse clicks on widgets selected by id, double-click to open a file,
  scroll. Assertions read the widget state (selected row, filters, screen stack), never the rendered characters.
- The engine runs in a Textual worker; tests wait with the pilot's own `pause()` and `wait_for_scheduled_animations()`
  calls, never with a sleep.
- Writes: applying a safe fix from the File screen creates a journal entry identical to `--fix`; editing a rule
  argument writes `.JCCS/.jccs.ini` only after the confirmation dialog; an invalid value is refused by the same
  validation as `jccs rule`.
- Live mode (`--watch`) uses the fake clock of section 10.2.
- Refusals (`APPLICATION/Ui`): no TTY gives exit 2; Textual missing (import blocked by a fake `sys.modules` entry)
  gives exit 4 with the install command.

### 10.9 Score and badge

The score formula (plan 13) is tested with a table of inputs and expected outputs, including every grade boundary:

| fatal | major | minor | review | strict | lines | Expected score | Grade |
|-------|-------|-------|--------|--------|-------|----------------|-------|
| 0     | 0     | 0     | 0      | no     | 500   | 100            | A     |
| 0     | 0     | 1     | 0      | no     | 1000  | 91             | A     |
| 1     | 0     | 0     | 0      | no     | 1000  | 50             | E     |
| 0     | 0     | 0     | 4      | yes    | 1000  | 83             | B     |
| 0     | 3     | 0     | 0      | no     | 3000  | 77             | C     |

`kloc` is `max(1, lines / 1000)`, so a 500-line project weighs as 1000 lines. Rounding is half up on exact
fractions (`13-insights.md` section 7.1), so the vectors of section 7.2 there are tested too. The table is shipped
in `selftest/` as well. Badges: the SVG is parsed with `xml.etree` and its texts and colour per grade asserted;
`--shields` JSON is compared with the expected object.

### 10.10 Explain, init, doctor

- `explain`: every code of `explain --list` renders in text and JSON without error; the list equals the catalog;
  unknown codes give exit 2 with at most three suggestions; the tree snapshot shows no write and no `.JCCS` or
  global directory created.
- `init`: each preset writes the documented keys; `--dry-run` writes nothing; existing config without `--force`
  exits 2; `--force` keeps `.jccs.ini.bak`; `--hooks git` outside a git tree exits 4; the wizard runs on the fake
  TTY with scripted answers, and without TTY behaves as `-y`.
- `doctor`: each check is tested on a crafted environment (temp `HOME`, temp `JCCS_GLOBAL_DIR`, temp `PATH` with or
  without tools, stale completion file, corrupt cache and store); `--fix` repairs only the listed safe cases and
  never edits a file outside the project, the global directory and the existing completion path.
- New JSON outputs carry `schema_version` and validate against their schema file (plan 08).

### 10.11 Addon system (3.0.0)

Plans 18 to 22. Every vanilla test keeps passing without any addon, with unchanged expectations except qualified
rule IDs (ADD-13, LANG-10, SET-04).

| Group (to add)                                             | Covers                                                                                              |
|------------------------------------------------------------|-----------------------------------------------------------------------------------------------------|
| `API/JT_API_JCCS_Surface.py`                               | Public surface of `jccs_api` against `tests/JT/API/surface.json` (API-04)                           |
| `API/JT_API_JCCS_Isolation.py`                             | `import jccs_api` loads no engine, parser or primitive                                              |
| `API/JT_API_JCCS_Errors.py`                                | Re-exports are the same classes; outcome exit codes refused; `[<addon>]` prefix                     |
| `API/JT_API_JCCS_Testing.py`                               | `jccs_api.testing` helpers on the sample addon                                                      |
| `API/JT_API_JCCS_Docs.py`                                  | `docs/reference/api/` up to date                                                                    |
| `ADDONS/JT_ADDONS_JCCS_Discovery.py`                       | Entry points of fake distributions, `JCCS_ADDON_PATH`, naming and reserved names                    |
| `ADDONS/JT_ADDONS_JCCS_Manifest.py`                        | `validate_manifest` order, lazy references, API versions                                            |
| `ADDONS/JT_ADDONS_JCCS_Activation.py`                      | `[addons] enable`, `requires`, conflicts, `--no-addons`, global disable, missing addon exit 4       |
| `LANG/JT_LANG_JCCS_Kinds.py`                               | File kind registry, aliases, `<language>` and `any` in `applies_to`                                 |
| `LANG/JT_LANG_JCCS_Assign.py`                              | Claims, strengths, `[files]`, vanilla wins, addon conflicts, shebangs                               |
| `LANG/JT_LANG_JCCS_Frontend.py`                            | `check_frontend` on the C and Make frontends                                                        |
| `LANG/JT_LANG_JCCS_Mixed.py`                               | C plus the sample addon: one report, per-language layers and cache                                  |
| `LANG/JT_LANG_JCCS_Verifier.py`                            | C verifier unchanged, generic verifier, no safe fix without a verifier                              |
| `RULES/JT_RULES_JCCS_Registry.py` and others of plan 21 §9 | Registries, schema 4, selectors, primitive languages                                                |
| `APPLICATION/JT_APPLICATION_JCCS_Addons.py`                | `jccs addons` (`--test` included), `check` with the sample addon, `init` with addon presets, `doctor` and `info` output |
| `RULES/JT_RULES_JCCS_Rulesets.py`, `_Selection.py`, `_Linux.py`, `_Gnu.py` | Rulesets of plan 22 §11                                                         |
| `APPLICATION/JT_APPLICATION_JCCS_Migration.py`             | 2.x configurations and bare IDs refused with the migration message (SET-11)                         |

- Isolation (QA-19, ADD-15): JCCS tests never read the real entry points. They build an `AddonSet` with
  `sources/addons/testing.py:fixture_addons(*names)` and pass it through `Services`, or point `JCCS_ADDON_PATH` to
  `addons/`. A test that runs a subprocess sets `JCCS_ADDON_PATH` and `JCCS_GLOBAL_DIR` to temporary
  or fixture directories.
- Sample addon (QA-20, ADD-12): `addons/jccs-sample/` is a complete addon (language `sample`, files
  `*.smp`, a tiny frontend, two primitives, one fixer, three rules with examples, two presets, one config key, one
  error, two self-test cases) with its own JarTest suite built on `addon_contract_suite`. It is both the fixture of
  the groups above and the template of real addons.
- Test kit (QA-21, API-09): `jccs_api.testing` uses JarTest only, never pytest; it is shipped and installed with the
  extra `[addon-dev]`. Addons run their own suites in their repositories with the layout of JCCS.
- Self-test (QA-22): `jccs test` stays vanilla; `jccs addons --test` runs the `addons/<name>/...` cases (plan 18
  §12.3); the `APPLICATION/Addons` group covers `--test`, `--filter`, `--list` and `--no-addons` with the sample
  addon on `JCCS_ADDON_PATH`.
- Official addon suites (ADD-21): `make tests` runs `addons/<name>/tests` of every official addon in its own process
  after the JCCS suite; `make tests-addons` runs them alone.
- New areas `API`, `ADDONS`, `LANG` get their aggregators `tests/JT/JT_<AREA>.py`, their imports in
  `tests/__main__.py` and their rows in `devs/docs/tests.md`.

## 11. Compatibility matrix

| Dimension      | Values                                                                                      | Status      |
|----------------|---------------------------------------------------------------------------------------------|-------------|
| Python         | 3.12 (`requires-python >=3.12`, `.python-version`); newer versions when released and tested | partial     |
| OS             | Linux x86_64 only (supported since 2.0.0); macOS and Windows not supported                  | implemented |
| Install method | pipx or pip from PyPI, checkout with `make install` and `bin/jccs`                          | partial     |
| Locale         | UTF-8 and `C`/POSIX locale; piped and tty stdout                                            | partial     |
| Git            | Minimum supported 2.x, newest stable; shallow and full clones                               | proposed    |
| Line endings   | LF and CRLF sources (lexer tests)                                                           | implemented |
| Dependencies   | Exact pins of the jarbin toolkit packages; Textual pin for `[ui]` (2.2.0)                   | implemented |
| Terminals      | tty, dumb, CI log                                                                           | partial     |
| Shells         | bash, zsh, fish when installed                                                              | implemented |

When CI exists: pull requests run the suite on the minimum Python on Linux; release runs install the built wheel in a
clean environment, with and without `[ui]`, and run `jccs test` (plan 12).

## 12. Quality gates

| Gate                | Tool                                                       | Threshold                                                                                        | Status      |
|---------------------|------------------------------------------------------------|--------------------------------------------------------------------------------------------------|-------------|
| Tests               | `make tests`, `bin/jccs test`                              | all pass                                                                                         | implemented |
| Generated docs      | `make docs`, `APPLICATION/Docs`                            | no diff, links and anchors valid                                                                 | implemented |
| Lint and format     | `ruff`                                                     | clean                                                                                            | proposed    |
| Types               | `mypy --strict` on `sources/`                              | clean                                                                                            | proposed    |
| Architecture        | import contracts (plan 01)                                 | clean                                                                                            | proposed    |
| Coverage            | `coverage.py` around `python -m tests`                     | 90 percent lines on `analysis`, `configs`, `diagnostics`, `fixers`, `engine`; 85 percent overall | proposed    |
| Help                | expected `--help` output                                   | no unreviewed diff                                                                               | partial     |
| Security            | CodeQL (`.github/workflows/codeql.yml`), `pip-audit`       | no high findings                                                                                 | partial     |
| Licences            | licence check over dependencies                            | allowed list                                                                                     | proposed    |
| Mutation (optional) | mutation tool on `diagnostics`, `fixers`, `engine/outcome` | tracked, not gating                                                                              | proposed    |

## 13. Test data and hygiene

- Fixtures are small, named by behaviour, and licence-clean; real-world corpora are downloaded by pinned commit and
  kept outside the repository.
- Time, randomness, network and installers are injected; tests MUST NOT sleep.
- Every project, report, state file and global directory lives in `tempfile.TemporaryDirectory()`; the repository
  is never modified by `make tests`.
- Flaky tests are fixed or deleted within one week.
- Hostile inputs (huge lines, deep nesting) are generated by the test, not committed.

## 14. Pipeline stages

No CI pipeline runs the suite yet (`.github/workflows/` holds CodeQL only); maintainers run `make tests` and
`bin/jccs test` before each release.

| Stage   | Trigger      | Contents                                                                    | Budget      |
|---------|--------------|-----------------------------------------------------------------------------|-------------|
| Fast    | every push   | lint, types, unit areas (`CLI`, `ANALYSIS`, `RULES`, `FIXERS`)              | < 5 min     |
| PR      | pull request | Fast, `ENGINE`, `APPLICATION`, generated-docs diff, coverage                | < 10 min    |
| Nightly | schedule     | full matrix, corpus regression, parity, fuzz, benchmarks                    | < 60 min    |
| Release | tag          | build, install from the wheel in a clean environment, `jccs test` installed | see plan 12 |

## 15. Definition of done

- Feature: code, then JarTest tests, then documentation, in the same change (`.claude/CLAUDE.md`); flag tables
  (plans 02, 08) updated; expectation changes reviewed; no gate regression.
- Rule: plan 03 definition of done, passing and failing examples, corpus snapshot updated when it exists,
  performance measured.
- Fix: idempotence and token-stream invariant tests; journal and rollback test.
- Bug fix: regression test first.

## 16. Decisions

| ID      | Topic                   | Decision                                                                                                  | Status                |
|---------|-------------------------|-----------------------------------------------------------------------------------------------------------|-----------------------|
| `QA-01` | Test runners            | JarTest for the repository suite; shipped self-test on the same JCCS runner; pytest and unittest rejected | implemented           |
| `QA-02` | Rule fixtures           | Inline `//~` markers in C fixtures                                                                        | superseded by `QA-08` |
| `QA-03` | Golden files            | Scripted update with diffs reviewed in pull requests                                                      | proposed              |
| `QA-04` | Gates                   | Section 12 thresholds                                                                                     | partial               |
| `QA-05` | Supported matrix        | Linux only, Python 3.12 (section 11)                                                                      | implemented           |
| `QA-06` | Official-checker parity | Nightly differential, never gating                                                                        | deferred              |
| `QA-07` | Property-based testing  | Generator-based properties on core invariants, inside JarTest functions                                   | proposed              |
| `QA-08` | Rule examples           | `[example:*]` sections in rule files, run by `ENGINE/Examples` and `selftest/`                            | implemented           |
| `QA-09` | `jccs test`             | Two suites `selftest/` and `jartest/`, filter, seed, per-test timeout, text, json, junit                  | implemented           |
| `QA-10` | End-to-end level        | `run_main` in process; subprocess only for shells, pty, signals                                           | implemented           |
| `QA-11` | Time in tests           | Fake clock and step-driven loops for `watch`, `ui --watch`, notifications, history dates                  | accepted              |
| `QA-12` | Global directory        | `JCCS_GLOBAL_DIR` set to a temp dir in every test that may record                                         | accepted              |
| `QA-13` | UI tests                | Textual `App.run_test()` pilot inside JarTest functions; Textual in the dev group                         | accepted              |
| `QA-14` | Notifications           | Backend interface replaced by a recorder; fake `notify-send`/`gdbus` on a temp `PATH`                     | accepted              |
| `QA-15` | Prompt snippets         | Executed in real bash, zsh, fish when installed, with an empty `PATH`                                     | accepted              |
| `QA-16` | Interactive fix         | Fake TTY in process, plus one pty subprocess test for K19 and Ctrl-C                                      | accepted              |
| `QA-17` | Read-only commands      | Tree snapshot before and after                                                                            | accepted              |
| `QA-18` | Score                   | Formula table with grade boundaries, in `INSIGHTS/Score` and `selftest/`                                  | accepted              |
| `QA-19` | Addon isolation         | `AddonSet` injected through `Services` or `JCCS_ADDON_PATH` on fixtures; never the real entry points (ADD-15) | accepted          |
| `QA-20` | Sample addon            | `addons/jccs-sample/`: fixture of the `API`, `ADDONS`, `LANG` groups and addon template (ADD-12) | accepted        |
| `QA-21` | Addon test kit          | `jccs_api.testing` on JarTest only, extra `[addon-dev]` (API-09)                                          | accepted              |
| `QA-22` | Addon self-test         | `jccs test` ids `addons/<name>/manifest`, `.../rules/...`, `.../selftest/<case>`                          | accepted              |

## 17. Invariants and limits

INVARIANT: every test module runs alone and exits non-zero on failure (`tests/JT/helpers.py:suite_exit_code`).
INVARIANT: tests write only in temporary directories, including the global directory (`JCCS_GLOBAL_DIR`).
INVARIANT: tests never use the network (`APPLICATION/Update` injects the fetcher).
INVARIANT: every `[example:*]` of every built-in rule runs in `ENGINE/Examples` and in `selftest/`.
INVARIANT: no JCCS test reads the entry points of the real Python environment (QA-19).
LIMIT:     tests needing bash, zsh, fish, git or Textual run only the parts whose tool is installed.
LIMIT:     `jccs test --timeout` needs POSIX interval timers; the timeout test of `APPLICATION/Test` is skipped
elsewhere.
LIMIT:     `JT_completion_zsh_compsys` waits with `sleep` inside its zsh driver, against section 13.
LIMIT:     JarTest runs tests sequentially in one process; tests are not run in parallel.
TODO:      CI workflow running `make tests` and `bin/jccs test` on pull requests (section 14).
TODO:      ruff, mypy, coverage and import contracts as gates (`QA-04`).
TODO:      corpus snapshots and fetch scripts (section 6).
TODO:      `tests/JT/helpers.py:global_dir` and the 2.2.0 groups of section 10.1.
TODO:      the `API`, `ADDONS`, `LANG` groups and the sample addon of section 10.11 (3.0.0).

## 18. Open questions

1. How much real-world corpus can be redistributed, and how much MUST be fetched?
2. Should gating on benchmark regressions start before the baselines of plan 09 are stable?
3. Which Textual version is pinned in the dev group and in `[ui]`, and how often is it bumped?
4. Should the zsh completion test drive `zsh/zpty` with a deadline loop instead of `sleep`?
