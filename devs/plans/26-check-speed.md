# 26: Check speed

Code:    sources/engine/runner.py, sources/engine/api.py, sources/engine/incremental.py, sources/engine/plan.py,
         sources/engine/pool.py, sources/analysis/project.py, sources/rules/primitives/,
         sources/subcommands/check/, sources/ui/backend/check.py, sources/constants.py,
         addons/jccs-python/jccs_python/primitives/, addons/jccs-python/jccs_python/frontend.py,
         addons/jccs-python/jccs_python/tree.py, addons/jccs-cpp/jccs_cpp/primitives/
Plans:   02-cli-specification.md, 09-performance.md, 14-watch-and-shell.md, 17-terminal-ui.md,
         20-language-frontends.md, 23-python-addon.md, 24-cpp-addon.md, 27-typescript-addon.md, 30-fix-speed.md
Checked: 2026-12-21
Status:  implemented
Version: 3.3.0
Prefix:  SPEED-

How a cold `jccs check` of a large addon project goes from minutes to seconds: per-file memoisation in the
primitives, cheaper rule selection, a process pool over files (PERF-02 reactivated), and a result cache that survives
file additions. It ships in 3.3.0, a minor release, because it makes `--parallel` available.

## 1. Purpose and scope

In scope: the rules phase and the analysis phase of `check_project`, for the vanilla languages and the official
addons, with or without the result cache. Out of scope: start-up (PERF-07), rendering, `--fix`.

Reference run (2026-12-12, this repository, `python:pep8` preset, no cache, Python 3.12, 12 cores): 1641 files,
692 Python files checked, 949 `other` files, 103 rules, 79 164 diagnostics. About 5 min without a profiler; under
`cProfile`, 1067 s of which `rules` is 1063 s, `analyze` 2.7 s, `discover` 0.2 s, `configure` 1.1 s. The rules
phase is 99.6 % of the run: the work is in the checks, not in parsing.

## 2. Measurements

Profile of the reference run (`cProfile`, cumulative seconds; one Python file gets about 104 check runs):

| Hot spot                                              | Calls       | Cumulative | Share | Calls per file |
|-------------------------------------------------------|-------------|-----------:|------:|---------------:|
| `layout.FileLayout.logical` (`_build_logical`)        | 24 248      | 368 s      | 35 %  | 35             |
| `code.bindings` (`walk_scope`, `_statement_bindings`) | 6 920       | 253 s      | 24 %  | 10             |
| `code.Code.nodes` (`ast.walk` and sort)               | 15 900      | 162 s      | 15 %  | 23             |
| `layout.continuation_issues`                          | 5 536       | 92 s       | 9 %   | 8              |
| `layout.blank_lines_issues`, `comments_issues`        | 2 768, 3 460 | 111 s     | 10 %  | 4, 5           |
| `layout.FileLayout.__init__` (`_unit_layout`)         | 33 216      | 33 s       | 3 %   | 48             |
| Python frontend `analyse` (tokenize, `ast.parse`)     | 692         | 41 s       | 4 %   | 1              |

Python version, same subset (sources/engine, sources/configs, sources/ui/backend), no profiler, best of 2:

| Interpreter | Total   | `rules` | `analyze` |
|-------------|--------:|--------:|----------:|
| 3.12.16     | 26.1 s  | 24.5 s  | 1.29 s    |
| 3.15.2      | 23.3 s  | 21.8 s  | 1.26 s    |

3.15 is about 11 % faster. Its lazy imports (PEP 810) only shorten start-up (`configure` 0.15 s to 0.12 s); they do
nothing for the rules phase. A newer interpreter is a bonus, not the fix: the run does the same per-file work about
10 to 48 times over (section 3).

## 3. Memoise per file (SPEED-01)

Each Python file gets about 100 `Primitive.run` calls (one per check). Every call rebuilds the same derived models.
Each model MUST be built once per file and shared by every check of the run.

| Model                                                       | Where                                          | Rebuilt per file | Fix                                                                                      |
|-------------------------------------------------------------|------------------------------------------------|-----------------:|------------------------------------------------------------------------------------------|
| `FileLayout` (tokens copy, `line_starts`, `stream`)         | `layout.py:_unit_layout` (3186)                | 48               | One `FileLayout` per unit, kept on the unit or in a `WeakKeyDictionary`                  |
| Logical lines (`FileLayout.logical`)                        | `layout.py:651`                                | 35               | Follows from the shared `FileLayout` (already memoised on it)                            |
| Continuation errors (E12x pass)                             | `layout.py:continued_indentation` (1262)       | 5 to 6           | Compute every `ContinuationError` once per layout, filter by aspect                      |
| `indent_chars`, `bracket_info` (depth sum per token)        | `layout.py:769`, `977`                         | about 10, 6      | Memoise on the layout; running depth counter instead of `sum(stack)`                     |
| `Code.nodes` (full `ast.walk` and sort)                     | `code.py:524`                                  | 23               | One position-sorted node list per `Code`, filtered by class                              |
| `bindings(code)`                                            | `code.py:3335`                                 | 10               | Cache on `Code`                                                                          |
| Whole-file `ast.parse`                                      | `tree.py:931`, then again `code.py:570`        | 2                | Keep the `ast.Module` of `build_tree` on the unit, reuse it in `code_of`                 |
| `definitions(unit)` (docstrings)                            | `docstrings.py:511`                            | 4                | Cache per unit                                                                           |
| Party names (module index of every Python path)             | `code.py:_party_names` (1516)                  | per check run    | Read `project.language_hints("python")` (`FIRST_PARTY_HINT`), already computed once     |
| Parameters with defaults (`with_defaults`, `settings_of`)   | `layout.py:801`, `code.py:2417`                | per check run    | Bind once per check, not per (check, file)                                               |
| Ancestor tuples of `walk_nodes` (`manual_review`)           | `sources/rules/primitives/generic.py:62`       | 9 walks          | Parent stack; cache matching nodes per (unit, target)                                    |

Expected gain: the four first rows alone are 77 % of the profile and drop by a factor of 10 to 35; the rules phase
SHOULD fall by a factor of 4 to 5 on one core (5 min to about 1 min on the reference run).

The memo lives as long as the unit: `ProjectContext` drops a unit after its file is done (section 6), so the memo
never outlives its file. The same rule applies to `jccs-cpp` and to the C primitives (`CUnit`-derived models).

## 4. Cheaper rule selection (SPEED-02)

`execute_plan` evaluates `rule.accepts(path)` and `plan.check_enabled_for(bound, path, active)` for every
(check, file): about 100 × 1641 = 164 000 pairs, each building two `SelectedRule`s and walking the overrides. The
same filter runs again in `PlanSigner.applicable` (cache keys) and in `store_results`.

- Group the checks by (rule include/exclude globs, file kinds); evaluate each group once per path.
- Compute the per-path check list once per run and share it between `PlanSigner`, `execute_plan` and
  `store_results`.
- Files of kind `other` only meet the repository checks: index the checks by file kind so that a Markdown file
  never visits the 100 Python checks.

## 5. Process pool over files (SPEED-03, reactivates PERF-02)

After section 3, the per-file loop of `execute_plan` (one file, then the next) is the natural unit of parallelism:
a per-file check only reads its own file and the project-wide data computed before the loop.

### 5.1 The `--parallel` flag

| Topic          | Behaviour                                                                                                               |
|----------------|-------------------------------------------------------------------------------------------------------------------------|
| Commands       | `check` (and `watch`, which shares the check flags, `WATCH_SHARED_FLAGS`)                                               |
| Values         | `--parallel N` (`-p N`, N >= 1) or `--parallel auto`; `1` runs every file in the main process                           |
| Default        | `auto`, without the flag (decision of 2026-12-12)                                                                       |
| `auto`         | Number of CPUs the process may use (`os.sched_getaffinity`, `os.process_cpu_count` on 3.13+), no fixed cap              |
| Small runs     | `auto` runs serial when the run forecast (`sources/engine/forecast.py:estimate_run`) is below 2 s or the run has fewer than 50 files of a checked language; an explicit `N` always uses N workers |
| `N` above CPUs | Accepted; the workers share the CPUs                                                                                    |
| `--stdin`      | Always serial (one buffer)                                                                                              |
| `--ci`         | `auto` as elsewhere: CI runners report their CPU quota through the affinity mask                                        |
| Output         | Identical to a serial run: same diagnostics, order, fingerprints, exit code, report formats (INVARIANT, section 12)     |
| Progress       | The `Checking` line counts the files done by every worker, in completion order (plan of 3.2.0, `CheckProgress`)          |
| Run log, JSON  | The run log records the worker count; the JSON report does not change (no schema bump)                                  |
| Refusals       | `--parallel 0` or a non-number: exit 2, `Invalid value '<v>' for --parallel: expected a number >= 1 or auto.`           |

`parallel` leaves `UNAVAILABLE_FLAGS`; `--baseline` and `--timeout` stay refused. No configuration key in 3.3.0: the
flag and its default are enough (open question 1).

### 5.2 Workers

| Topic        | Design                                                                                                                       |
|--------------|------------------------------------------------------------------------------------------------------------------------------|
| Module       | `sources/engine/pool.py`: the pool, the worker initializer and the batch function; `execute_plan` calls it for its file loop |
| Start method | `jccs check`, `jccs watch`: `fork` (explicit `multiprocessing.get_context("fork")`; 3.14 changed the default)                |
| Shared state | With `fork`, the workers inherit the project context, the plan and the language hints copy-on-write: nothing is sent         |
| Work unit    | Batches of about 2 x workers per worker, largest files first, so that no worker waits on one long file at the end            |
| Spanning     | The parent runs the spanning checks (`FILE_SET_CHECKS`) once, after the pool                                                 |
| Results      | Per batch: diagnostics as cache-codec dicts (`sources/cache/codec.py`), analysis failures, crashed check indexes, files done |
| Merge        | The parent decodes, then sorts and fingerprints as today: completion order never reaches the output                          |
| Crashes      | A check that crashes stops in its worker; the parent keeps one `jccs/internal-error` per check, on the first file in path order, with every file the check lost in `data.files` |
| Worker crash | `BrokenProcessPool`: the in-flight files get `jccs/internal-error` (`check 'jccs:pool' crashed`), exit 1                     |
| Ctrl+C       | The parent stops the pool (`shutdown(cancel_futures=True)`), then exit 130 as today                                          |
| Cache        | Written by the parent only, as today; with the cache, only the misses go to the pool                                         |
| Addons       | Addon frontends and primitives are inherited with the fork; an addon that keeps global state per process still works         |

### 5.3 `jccs ui` (decision of 2026-12-12: the fastest safe way)

`fork` from a job thread of a running Textual app copies a process whose other threads may hold locks (import lock,
stream locks); a worker can then deadlock, and 3.12+ warns about it. The UI MUST NOT fork from a job thread.

The UI starts a `forkserver` before Textual starts its threads (`multiprocessing.set_forkserver_preload` with the
JCCS modules and the enabled addons), so every later worker is a fork of a single-threaded, already-imported
process: no import cost, no lock copied. The server lives for the whole session; the pool itself is one per check
(one per `execute_plan` call), not one per session: the run state of a worker is the project of one check (its
configuration, plan and file contents), which a later check changes anyway, so kept workers would have to rebuild it
at every check, and a pool per check needs no invalidation when the addons, the configuration or the files change.
Starting the workers from a running server costs a few milliseconds each.

A `forkserver` worker does not inherit the project context of the check. Per check, each worker receives once (the
initializer, `pool.RunSpec` and `pool.LoopSpec`): the start directory, the working directory, the `CheckOptions`
fields that define the run, the environment of the addon discovery, the include mask of the checks and the files of
the call, and a digest of the files and configuration the check loaded. It then rebuilds the run with the code of
`check_project` (`api.prepare_run`, `api.project_context`, without cache) and `runner.build_file_loop`, and refuses
a project whose digest or check list differs (`PoolRebuildError`): the checking process then checks that batch
itself. Each batch carries its paths, as with `fork`.

Cost per check: the run rebuild in every worker in parallel (about 0.2 s on `.bench/corpus-s1`), against several
seconds saved on a large project. Small runs stay serial (section 5.1). Rejected: forking from the job thread (deadlock risk), and
running the whole check in a child `jccs check --format json` (loses the structured report the UI reads in-process).

## 6. Memory (SPEED-04)

`ProjectContext._memo["language_units"]` keeps every unit (tokens, tree, AST) until the end of the run. Now that
checks run file by file, a unit and its memo (section 3) SHOULD be dropped once its file is done, unless a spanning
check or a cross-file index still needs it. With the pool, each worker only holds the units of its batch.

## 7. Result cache (SPEED-05)

The cache already serves unchanged files. Three defects make it miss more than needed, or not enough:

- `hints_hash` (incremental.py) hashes every Python hint, including `MODULES_HINT` (every module path). Adding,
  removing or renaming any `.py` file invalidates every Python cache entry. The module list is read by one check:
  `PYGOOGLE-I1` (`code.py:_modules_only`) decides with it whether `from pkg import name` imports a module, so its
  findings on a file depend on the other files of the project (corrected 2026-12-12; an earlier version of this plan
  said no check read it).
- `LanguageFrontend.dependency_digest` exists but `_file_keys` never calls it: only the C digest
  (`ProjectContext.dependency_digest`) enters the file keys, so the cross-file dependencies of addon languages
  (C++ headers, Python modules) are not tracked by the cache.
- Decision: `_file_keys` adds the frontend's `dependency_digest(path)` for addon languages; the Python frontend
  digests, per file, the module names under the first-party packages the file imports from. `MODULES_HINT` then
  leaves the hints of `jccs-python`, and `_party_names` reads the first-party names from the hints, computed by the
  same function as the check used. Adding a module invalidates only the files that import from its package.
- The cache is off under `--ci` (PERF-10) unless `--cache` is given; `jccs ui` runs keep the project cache on.

Also cacheable across runs, keyed by mtime and size: the two `RuleCatalog.load` calls of `check_project`
(api.py) and the rule file hashes of `PlanSigner._source_hash`.

## 8. Smaller fixes (SPEED-06)

- `_to_diagnostic` builds two dicts and a `string.Formatter` per finding: precompile each message template once per
  check.
- `assign_fingerprints` calls `dataclasses.replace` per diagnostic (79 164 on the reference run): build the final
  `Diagnostic` once with its fingerprint.
- `text_regex` with `on="bytes"` recompiles its pattern per call: compile once per bound check.
- `project_view` builds a `ContextView` per call and loses its `_indexes` cache: one view per (project, language).
- `check_project` loads the built-in `RuleCatalog` twice: load once.
- `split_lines` (sources/analysis/source.py) is 1.3 s for 1641 files: skip it for files whose kind is `other` when
  no repository check reads their lines.

## 9. Python version (SPEED-07)

`requires-python` stays `>=3.12`. Every optimisation above works on 3.12. Newer interpreters add about 11 % (3.15,
section 2); the free-threaded builds (3.13t, 3.14t) could replace the process pool with threads later, once the
dependencies (Textual, the jarbin toolkits) support them. No interpreter change is needed to reach the targets.

## 10. Order of work and targets

All steps ship together in 3.3.0.

| Step | Work                                                   | Reference run (5 min today)     |
|------|--------------------------------------------------------|---------------------------------|
| 1    | Benchmark harness: the reference run, timed, in CI     | baseline recorded               |
| 2    | SPEED-01 for `jccs-python` (rows 1 to 7 of section 3)  | about 1 min                     |
| 3    | SPEED-02, SPEED-06                                     | about 50 s                      |
| 4    | SPEED-03 (`--parallel auto` as the default)            | about 10 s on 8 to 12 cores     |
| 5    | SPEED-04, SPEED-05                                     | warm runs after a file add: 2 s |
| 6    | SPEED-01 for `jccs-cpp` and the C primitives           | same factors on C/C++ projects  |

Each step MUST keep the diagnostics identical (same sorted list and fingerprints on the reference run and on the
test corpora), measured before and after.

Results (2026-12-12, `scripts/bench_check.py`, cold runs without cache, Python 3.12, 12 CPUs: 4 performance cores
with hyper-threading and 4 efficiency cores), every digest identical to the 3.2.0 code:

| Corpus (`.bench/`, local)                      | Files |   3.2.0 | 3.3.0, `-p 1` | 3.3.0, `auto`             |
|------------------------------------------------|------:|--------:|--------------:|---------------------------|
| This repository, `python:pep8` (`corpus-full`) |  1642 | 129.5 s |        22.9 s | 6.7 s                     |
| C, rule examples x3 (`corpus-c`)               |   777 |   2.7 s |         0.9 s | 1.0 s (small run: serial) |
| C++, jccs-cpp corpus x60 (`corpus-cpp`)        |   480 | 743.5 s |         5.1 s | 2.7 s                     |

Peak memory of the serial run of `corpus-full`: 1759 MB in 3.2.0, 255 MB in 3.3.0.

## 11. Decisions

| ID         | Topic                 | Decision                                                                                           | Status      |
|------------|-----------------------|----------------------------------------------------------------------------------------------------|-------------|
| `SPEED-01` | Per-file memoisation  | Derived models (layout, logical lines, AST nodes, bindings, parse) built once per file             | implemented |
| `SPEED-02` | Rule selection        | Checks grouped and indexed by file kind; one per-path check list shared by the run                 | implemented |
| `SPEED-03` | Parallelism           | Process pool over files; `--parallel auto` by default; `fork` for the CLI, `forkserver` for the UI | implemented |
| `SPEED-04` | Memory                | Units and their memo dropped once their file is done                                               | implemented |
| `SPEED-05` | Cache keys            | Addon `dependency_digest` in file keys; then `MODULES_HINT` removed; catalog cache if it pays      | implemented |
| `SPEED-06` | Small costs           | Precompiled message templates, single fingerprint pass, compiled regexes, one catalog load         | implemented |
| `SPEED-07` | Python version        | Stay on `>=3.12`; newer interpreters are a bonus, free threading later                             | implemented |
| `SPEED-08` | Release               | Ships in 3.3.0 (minor: `--parallel` becomes available); PERF-02 becomes implemented                | implemented |

## 12. Invariants and limits

INVARIANT: every optimisation keeps the report identical: same diagnostics, order, fingerprints and exit code.
INVARIANT: `--parallel 1` and a serial small run give the same output as the pool.
LIMIT:     the process pool relies on `fork` and `forkserver`, which JCCS supports on Linux only (plan 12); another
           platform runs serial.
INVARIANT: `jccs ui` never forks from a thread of the running app (section 5.3).
LIMIT:     a project-wide index of an addon (the C++ class index) is linked once before the fork for the CLI
           (`pool.py:_warm_indexes`); `forkserver` workers of `jccs ui` link it again each, so C++ checks of the UI
           scale less than CLI checks.
LIMIT:     the `hints` pre-pass of a language (lexing every C++ file) runs serial in the parent before the pool.
LIMIT:     the profile shares (section 2) come from one Python project; a C project spends a larger share in the
           analysis phase (plan 09 §2).
TODO:      `scripts/bench_check.py` (step 1 of section 10) runs by hand on local corpora (`.bench/`): no CI job runs it
           and no committed baseline or tolerance compares its timings (PERF-01, IDEAS 8.1).

## 13. Documentation to update

Written when the code lands (project rule: code, tests, documentation), in the same change:

| Page                                         | Change                                                                                       |
|----------------------------------------------|----------------------------------------------------------------------------------------------|
| `docs/reference/cli/check.md`, `flags.md`    | Regenerated by `make docs` from the `parallel` flag spec (new description, default `auto`)   |
| `docs/guides/caching.md`                     | New section "Run on several cores": `--parallel`, `auto`, small runs, `-p 1`                 |
| `docs/getting-started/first-check.md`        | One sentence: a large project is checked on every core                                        |
| `docs/integrations/ci-github.md`, `ci-gitlab.md`, `ci-other.md` | CPU quota of the runners, `-p 1` for reproducible timings                 |
| `docs/guides/ui.md`                          | Checks of the UI use every core (forkserver started with the UI)                             |
| `docs/troubleshooting.md`                    | Remove `--parallel` from "Flag is not available yet"; new entry for a worker crash          |
| `docs/reference/exit-codes.md`               | Remove `--parallel` from the exit 2 row                                                      |
| `devs/docs/sources/engine.md`                | Section on `pool.py`, memoisation rules, INVARIANT of identical output; remove the TODO      |
| `devs/docs/sources/subcommands.md`           | `UNAVAILABLE_FLAGS` without `parallel`                                                       |
| `devs/docs/sources/ui.md`                    | Forkserver start, pool per session                                                           |
| `devs/plans/09-performance.md`               | PERF-02 implemented (by SPEED-03), section 7 points here                                     |
| `devs/plans/flags-status.xit`                | Status of `--parallel` (owned by the user: reported, not edited)                             |
| `CHANGELOG.md`                               | 3.3.0: Added `--parallel`; Changed: faster checks, `jccs-python` hints                       |
| `addons/jccs-python/CHANGELOG.md`            | Faster primitives, `modules` hint removed (next addon version)                               |

## 14. Open questions

1. A `[jccs] parallel` configuration key, for projects that want `1` by default: not in 3.3.0; add it if asked.
