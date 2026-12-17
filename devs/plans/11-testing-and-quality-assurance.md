# 11: Testing and quality assurance

Code:    tests/, sources/selftest/, sources/subcommands/test/, Makefile, .github/workflows/
Plans:   01-core-architecture.md, 02-cli-specification.md, 03-rule-system.md, 07-automatic-fixing.md,
         08-output-and-reporting.md, 09-performance.md, 12-distribution-and-maintenance.md, 13-insights.md,
         14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md, 18-addon-system.md,
         19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-17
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
    helpers.py             suite_exit_code, expect_error, require, program_command, module_command
    JT_JCCS_<Name>.py      global groups (Constants, Enums, Errors)
    CLI/                   sources/cli/
    ANALYSIS/              sources/analysis/
    RULES/                 sources/rules/, sources/configs/ini.py
    ENGINE/                sources/engine/, sources/cache/, sources/insights/, sources/configs/project.py
    FIXERS/                sources/fixers/
    LANG/                  sources/languages/ (3.0.0)
    API/                   jccs_api/ (3.0.0)
    ADDONS/                sources/addons/ (3.0.0)
    SETUP/                 sources/setup/: presets, git hook, pre-commit, wizard
    DOCTOR/                jccs doctor against a sandbox machine: faults, contract, coverage, install matrix
    APPLICATION/           end to end through sources/application.py:main, one group per subcommand
    UI/                    jccs ui through the Textual pilot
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
| `diagnostics`     | Ordering, de-duplication, caps, fingerprints, suppression grammar, baseline matching                              | `ENGINE/Runner`, `Suppressions`        |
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
- Project-level rules (files organisation) use fixture trees under
  `sources/rules/sets/<ruleset>/<category>/fixtures/`.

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
expectation change is reviewed in the pull request. The text snapshots of `UI/Visual` (`tests/JT/UI/snapshots/`)
are the exception: `JCCS_UPDATE_SNAPSHOTS=1` rewrites them instead of comparing them.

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
built-in code, and the score formula table of section 10.9 holds. They are not built: `selftest/` holds the
environment, rule example and golden cases only (`sources/selftest/cases.py:selftest_cases`).

`jccs test` stays vanilla (QA-22). `jccs addons --test [<name>]` runs a third family of ids, `addons/<name>/...`, for
every installed addon (plan 18 §12.3), with the runner and flags of `jccs test`: `addons/<name>/manifest`,
`addons/<name>/rules/<category>/<rule>/<example>`, `addons/<name>/selftest/<case>` (the `SelfTestCase` objects of the
manifest `selftest` function) and, since 3.5.0, `addons/<name>/native/<language>/<tool>/<n>`
(`sources/addons/selftest.py:addon_test_cases`). `--filter addons/python/*` selects one addon; a failing addon case
exits 84 and never stops the other cases (section 10.11).

## 9. Performance tests

Owned by plan 09; meant to run as CI jobs: benchmark harness on fixed corpora with trend recording, start-up
import-time budget, peak-memory check. Warn-only at plus or minus 15 percent first, gating after the baselines are
stable. Today `scripts/bench_check.py` times one run phase by phase by hand, and no CI job runs a performance check.
The cache correctness tests (`ENGINE/Incremental`) are functional, not performance, tests.

## 10. Testing the 2.2.0 and 3.0.0 features

Every 2.2.0 feature MUST land with its JarTest groups in the same change (project rule, `.claude/CLAUDE.md`). Common
rules for this section:

- No test sleeps. Time, polling and waiting are injected; a test drives a loop step by step.
- No test touches the user's home: every test that runs a command which may record history sets `JCCS_GLOBAL_DIR`
  to a `tempfile.TemporaryDirectory()` in the `env` given to `main` or to the subprocess; `run_main` passes an empty
  environment (no `HOME`, so no global directory and no history). A shared helper `tests/JT/helpers.py:global_dir`
  (to add) returns such an environment; today each group builds it.
- No network: `doctor` runs with `--offline` or a fake fetcher, like `APPLICATION/Update`.
- External tools (bash, zsh, fish, git, notify-send, Textual) are optional: a missing tool skips its part with
  `Assertion(True, "<tool> not installed: skipped")`, the pattern of
  `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Completion.py:JT_completion_shells`.
- Read-only commands are checked by a tree snapshot: list every path, size and mtime under the project and the
  global directory before and after the command, and assert equality (plan 01 invariants).

### 10.1 Target groups

The groups of the 2.2.0 features live in the existing areas: the internals in `ENGINE`, `SETUP`, `DOCTOR` and `UI`,
command-line behaviour in `APPLICATION`. The `INSIGHTS`, `WATCH`, `INTEGRATIONS` and `EXPLAIN` areas of earlier
drafts were not created.

| Group                                            | Covers                                                                                    |
|--------------------------------------------------|-------------------------------------------------------------------------------------------|
| `ENGINE/JT_ENGINE_JCCS_Insights.py`              | `sources/insights/store.py`: location, schema, unusable store; status line; score formula |
| `APPLICATION/JT_APPLICATION_JCCS_History.py`     | Recording matrix, global `config.ini` precedence, `jccs history`, `--forget`, `--graph`   |
| `APPLICATION/JT_APPLICATION_JCCS_Stats.py`       | `jccs stats`: aggregations, density, top N ordering                                       |
| `APPLICATION/JT_APPLICATION_JCCS_Score.py`       | `jccs score`, `--fail-under`, SVG badge and shields JSON                                  |
| `APPLICATION/JT_APPLICATION_JCCS_Watch.py`       | `jccs watch` flags, refusals, `--on-change`; poller, loop, notifications through fakes    |
| `APPLICATION/JT_APPLICATION_JCCS_Prompt.py`      | `jccs prompt --shell`, `--status`, snippets in real shells                                |
| `APPLICATION/JT_APPLICATION_JCCS_Explain.py`     | `jccs explain` and `check --explain`                                                      |
| `SETUP/JT_SETUP_JCCS_Presets.py`                 | Presets load, validate, give the documented verdict settings                              |
| `DOCTOR/`                                        | Each doctor check and repair on a sandbox machine (plan 29)                               |
| `APPLICATION/JT_APPLICATION_JCCS_Doctor.py`      | `jccs doctor`, `--fix`, `--json`, exit codes                                              |
| `APPLICATION/JT_APPLICATION_JCCS_Init.py`        | `jccs init`, presets, hooks, wizard, `--dry-run`                                          |
| `UI/`                                            | Textual pilot: screens, keys, mouse                                                       |
| `APPLICATION/JT_APPLICATION_JCCS_Ui.py`          | `jccs ui` refusals (no TTY, Textual missing)                                              |
| `APPLICATION/JT_APPLICATION_JCCS_Display.py`     | `--group-by`, `--top`, `--since-last`, K20 to K30; `check --fix -i`, K16 to K19           |

The global `config.ini` is read by `sources/configs/project.py`.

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
backend exists. Backend selection is tested through the injected lookup of
`sources/integrations/notify/notifier.py:select_backend` (fake `notify-send` and `gdbus` paths), and the commands
through an injected runner that records them.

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
  command fails the test. Today `JT_prompt_snippets_builtins_only` checks the snippet text for external commands, and
  the shells run with the caller's `PATH`.
- The `p10k` snippet runs in zsh with a stub `p10k` function. There is no `starship` snippet: `--shell starship` is
  refused (plan 14, WATCH-13).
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
  argument writes `.JCCS/jccs.ini` only after the confirmation dialog; an invalid value is refused by the same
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
fractions (`13-insights.md` section 7.1). `ENGINE/Insights` tests the vectors of section 7.2 there and every grade
boundary (`JT_score_formula_vectors`, `JT_score_grades`); the rows above hold with the shipped formula. The table is
meant to ship in `selftest/` as well (QA-18), which is not built. Badges: the SVG text is asserted (same output twice,
grade colour, title, no script and no external reference); `--shields` JSON is compared with the expected object.

### 10.10 Explain, init, doctor

- `explain`: every code of `explain --list` renders in text and JSON without error; the list equals the catalog;
  unknown codes give exit 2 with at most three suggestions; the tree snapshot shows no write and no `.JCCS` or
  global directory created.
- `init`: each preset writes the documented keys; `--dry-run` writes nothing; existing config without `--force`
  exits 2; `--force` keeps `jccs.ini.bak`; `--hooks git` outside a git tree exits 4; the wizard runs on the fake
  TTY with scripted answers, and without TTY behaves as `-y`.
- `doctor`: each check is tested on a crafted environment (temp `HOME`, temp `JCCS_GLOBAL_DIR`, temp `PATH` with or
  without tools, stale completion file, corrupt cache and store); `--fix` repairs only the listed safe cases and
  never edits a file outside the project, the global directory and the existing completion path.
- New JSON outputs carry `schema_version` and validate against their schema file (plan 08); only the report has a
  schema file today (plan 08, OUT-16).

### 10.11 Addon system (3.0.0)

Plans 18 to 22. Every vanilla test keeps passing without any addon, with unchanged expectations except qualified
rule IDs (ADD-13, LANG-10, SET-04).

| Group                                                                      | Covers                                                                                  |
|----------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| `API/JT_API_JCCS_Surface.py`                                               | Public surface against `tests/JT/API/surface.json` (API-04); light import; same classes |
| `API/JT_API_JCCS_Addon.py`                                                 | Manifest objects, names and reserved names, lazy references, addon errors               |
| `API/JT_API_JCCS_Testing.py`                                               | `jccs_api.testing` helpers on the sample addon                                          |
| `APPLICATION/JT_APPLICATION_JCCS_Docs.py`                                  | `docs/reference/api/` up to date, with the rest of the generated reference              |
| `ADDONS/JT_ADDONS_JCCS_Discovery.py`                                       | Entry points of fake distributions, `JCCS_ADDON_PATH`, naming and reserved names        |
| `ADDONS/JT_ADDONS_JCCS_Loader.py`                                          | `validate_manifest`, `requires`, API versions, statuses                                 |
| `ADDONS/JT_ADDONS_JCCS_Config.py`                                          | `[addons] enable`, addon sections, global disable                                       |
| `LANG/JT_LANG_JCCS_Kinds.py`                                               | File kind registry, aliases, `<language>` and `any` in `applies_to`                     |
| `LANG/JT_LANG_JCCS_Assign.py`                                              | Claims, strengths, `[files]`, vanilla wins, addon conflicts, shebangs                   |
| `LANG/JT_LANG_JCCS_Frontend.py`                                            | `check_frontend` on the C and Make frontends                                            |
| `LANG/JT_LANG_JCCS_Mixed.py`                                               | C plus the sample addon: one report, per-language layers and cache                      |
| `LANG/JT_LANG_JCCS_Verifier.py`                                            | C verifier unchanged, generic verifier, no safe fix without a verifier                  |
| `RULES/JT_RULES_JCCS_Registry.py` and others of plan 21 §9                 | Registries, schema 4, selectors, primitive languages                                    |
| `APPLICATION/JT_APPLICATION_JCCS_Addons.py`, `_AddonTests.py`              | `jccs addons`, `--test`, `check` with the sample addon, addon presets, `doctor`, `info` |
| `RULES/JT_RULES_JCCS_Rulesets.py`, `_Selection.py`, `_Linux.py`, `_Gnu.py` | Rulesets of plan 22 §11                                                                 |
| `APPLICATION/JT_APPLICATION_JCCS_Migration.py`                             | 2.x configurations and bare IDs refused with the migration message (SET-11)             |

- Isolation (QA-19, ADD-15): JCCS tests never read the real entry points. They pass the candidates of
  `sources/addons/testing.py:fixture_addons(*names)`, or none, to `Services` (`addon_candidates`), or point
  `JCCS_ADDON_PATH` to `addons/`. A test that runs a subprocess sets `JCCS_ADDON_PATH` and `JCCS_GLOBAL_DIR` to
  temporary or fixture directories. Groups that build `Services` without `addon_candidates` (`APPLICATION/Score`,
  `Stats`, `History` among others) still read the entry points of the development environment.
- Sample addon (QA-20, ADD-12): `addons/jccs-sample/` is a complete addon (language `sample`, files
  `*.smp`, a tiny frontend, two primitives, one fixer, three rules with examples, two presets, one config key, one
  error, two self-test cases) with its own JarTest suite built on `addon_contract_suite`. It is both the fixture of
  the groups above and the template of real addons.
- Test kit (QA-21, API-09): `jccs_api.testing` uses JarTest only, never pytest; it is shipped and installed with the
  extra `[addon-dev]` (not built: JarTest is in the `dev` group only, plan 12 DIST-16). Addons run their own suites
  in their repositories with the layout of JCCS.
- Self-test (QA-22): `jccs test` stays vanilla; `jccs addons --test` runs the `addons/<name>/...` cases (plan 18
  §12.3); the `APPLICATION/AddonTests` group covers `--test`, `--filter`, `--list` and `--no-addons` with the sample
  addon on `JCCS_ADDON_PATH`.
- Official addon suites (ADD-21): `make tests-addons` runs `addons/<name>/tests` of every addon of `addons/` (the
  sample addon included), each in its own process; `make tests` runs the JCCS suite only (since 3.3.0). CI runs both,
  in separate workflows (section 14).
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

CI runs the suites on Python 3.12 on Linux (`ubuntu-latest`) for pull requests to `main` (section 14). Release runs
install the built wheel in a clean environment, with and without `[ui]`, and run `jccs test` (plan 12); they are not
built.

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

Three workflows run on pull requests to `main` only, in parallel: `tests.yml` (`make tests`), `tests-addons.yml`
(`make tests-addons`) and `tests-doctor-install.yml` (`make tests-doctor-install`), next to CodeQL (`codeql.yml`).
No test workflow runs on push, on a schedule or on a tag, and none runs `bin/jccs test`, lint, types or coverage;
maintainers run `bin/jccs test` before each release.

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

| ID      | Topic                   | Decision                                                                                                  | Status             |
|---------|-------------------------|-----------------------------------------------------------------------------------------------------------|--------------------|
| `QA-01` | Test runners            | JarTest for the repository suite; shipped self-test on the same JCCS runner; pytest and unittest rejected | implemented        |
| `QA-02` | Rule fixtures           | Inline `//~` markers in C fixtures                                                                        | superseded (QA-08) |
| `QA-03` | Golden files            | Scripted update with diffs reviewed in pull requests                                                      | proposed           |
| `QA-04` | Gates                   | Section 12 thresholds                                                                                     | partial            |
| `QA-05` | Supported matrix        | Linux only, Python 3.12 (section 11)                                                                      | implemented        |
| `QA-06` | Official-checker parity | Nightly differential, never gating                                                                        | deferred           |
| `QA-07` | Property-based testing  | Generator-based properties on core invariants, inside JarTest functions                                   | proposed           |
| `QA-08` | Rule examples           | `[example:*]` sections in rule files, run by `ENGINE/Examples` and `selftest/`                            | implemented        |
| `QA-09` | `jccs test`             | Two suites `selftest/` and `jartest/`, filter, seed, per-test timeout, text, json, junit                  | implemented        |
| `QA-10` | End-to-end level        | `run_main` in process; subprocess only for shells, pty, signals                                           | implemented        |
| `QA-11` | Time in tests           | Fake clock and step-driven loops for `watch`, `ui --watch`, notifications, history dates                  | implemented        |
| `QA-12` | Global directory        | `JCCS_GLOBAL_DIR` set to a temp dir in every test that may record                                         | implemented        |
| `QA-13` | UI tests                | Textual `App.run_test()` pilot inside JarTest functions; Textual in the dev group                         | implemented        |
| `QA-14` | Notifications           | Backend interface replaced by a recorder; fake `notify-send`/`gdbus` through an injected lookup           | implemented        |
| `QA-15` | Prompt snippets         | Executed in real bash, zsh, fish when installed, with an empty `PATH`                                     | partial            |
| `QA-16` | Interactive fix         | Fake TTY in process, plus one pty subprocess test for K19 and Ctrl-C                                      | partial            |
| `QA-17` | Read-only commands      | Tree snapshot before and after                                                                            | implemented        |
| `QA-18` | Score                   | Formula table with grade boundaries, in `ENGINE/Insights` and `selftest/`                                 | partial            |
| `QA-19` | Addon isolation         | Candidates injected through `Services` or `JCCS_ADDON_PATH` on fixtures; never real entry points (ADD-15) | partial            |
| `QA-20` | Sample addon            | `addons/jccs-sample/`: fixture of the `API`, `ADDONS`, `LANG` groups and addon template (ADD-12)          | implemented        |
| `QA-21` | Addon test kit          | `jccs_api.testing` on JarTest only, extra `[addon-dev]` (API-09)                                          | partial            |
| `QA-22` | Addon self-test         | `jccs addons --test` ids `addons/<name>/manifest`, `.../rules/...`, `.../selftest/<case>`                 | implemented        |

## 17. Invariants and limits

INVARIANT: every test module runs alone and exits non-zero on failure (`tests/JT/helpers.py:suite_exit_code`).
INVARIANT: tests write only in temporary directories, including the global directory (`JCCS_GLOBAL_DIR`).
INVARIANT: tests never use the network (`APPLICATION/Update` injects the fetcher).
INVARIANT: every `[example:*]` of every built-in rule runs in `ENGINE/Examples` and in `selftest/`.
LIMIT:     tests needing bash, zsh, fish, git or Textual run only the parts whose tool is installed.
LIMIT:     `jccs test --timeout` needs POSIX interval timers; the timeout test of `APPLICATION/Test` is skipped
elsewhere.
LIMIT:     a few tests still pause on real time, against section 13: `JT_completion_zsh_compsys` polls `zsh/zpty` with
0.05 s pauses up to a 10 s deadline, `JT_watch_poller_and_loop` and the `UI` helpers sleep a few milliseconds, and
`ENGINE/Budget` and `APPLICATION/Test` sleep on purpose to exceed a time budget.
LIMIT:     JarTest runs tests sequentially in one process; tests are not run in parallel.
LIMIT:     `make tests` runs neither the addon suites (`make tests-addons`) nor the doctor install matrix
(`make tests-doctor-install`, which writes to the uv cache).
TODO:      CI runs only on pull requests to `main`: no push, nightly or release stage, no `bin/jccs test` step
(section 14).
TODO:      ruff, mypy, coverage and import contracts as gates (`QA-04`).
TODO:      corpus snapshots and fetch scripts (section 6).
TODO:      shared helper `tests/JT/helpers.py:global_dir`; each group builds its temporary environment (section 10).
TODO:      two-writer concurrency test and privacy canary test of the history store (section 10.4).
TODO:      prompt snippets run in real shells with an empty `PATH`; today the shells keep the caller's `PATH` (`QA-15`).
TODO:      pty subprocess test of `check --fix -i` for K19 and Ctrl-C; only the fake TTY test exists (`QA-16`).
TODO:      shipped self-test cases for presets, `explain` and the score table of section 10.9 (section 8, `QA-18`).
TODO:      groups that build `Services` without `addon_candidates` read the real entry points (`QA-19`).
TODO:      extra `[addon-dev]` for the test kit `jccs_api.testing` (`QA-21`, plan 12 DIST-16).

## 18. Open questions

1. How much real-world corpus can be redistributed, and how much MUST be fetched?
2. Should gating on benchmark regressions start before the baselines of plan 09 are stable?
3. Which Textual version is pinned in the dev group and in `[ui]`, and how often is it bumped?
