# 09: Performance

Code:    sources/cache/, sources/engine/incremental.py, sources/engine/api.py, sources/engine/scanner.py,
         sources/analysis/facts.py, sources/analysis/lexer.py
Plans:   01-core-architecture.md, 04-c-source-analysis.md, 05-configuration-system.md, 06-diagnostic-system.md,
         10-integrations.md, 11-testing-and-quality-assurance.md, 14-watch-and-shell.md, 18-addon-system.md,
         20-language-frontends.md
Checked: 2026-12-12
Status:  partial
Version: 2.1.0
Prefix:  PERF-

Decides how JCCS stays fast: measurement, file selection, scheduling inside a file, the result cache (shipped in
2.1.0), incremental analysis, memory and startup; parallelism and the run timeout are deferred.

## 1. Purpose and scope

Roadmap definition: define caching, parallelism, incremental analysis, file selection and memory management.

JCCS is written in Python and runs in three contexts: a student re-running it every few minutes (now also through
`jccs watch`, plan 14), a git hook that MUST finish before the developer loses patience, and CI on large repositories.
The plan starts with measurement and uses a small set of techniques: lazy analysis, content-hash caching, file-granular
incremental runs, and process-level parallelism when measurements justify it.

Principle: correctness and determinism come before speed. Any doubt about cache validity is a cache miss; a cached
run MUST give the same diagnostics as an uncached run.

The parser is hand-written (plan 04); tree-sitter does not apply to any part of this plan. Analysis is single-process.

## 2. Targets and measurements

Targets are provisional until the benchmark harness (section 3) exists.

| Scenario                               | Corpus                | Target                    |
|----------------------------------------|-----------------------|---------------------------|
| Startup: `jccs --version`, `jccs info` | -                     | < 100 ms                  |
| Typical project, cold, 1 core          | ~50 files / ~10k LOC  | < 2 s                     |
| Same, warm cache                       | same                  | < 0.5 s                   |
| Medium, cold                           | ~1k files / ~100k LOC | < 10 s                    |
| Medium, warm cache                     | same                  | < 1 s                     |
| Large                                  | ~10k files / ~1M LOC  | informational, no promise |
| Peak memory                            | medium / large        | < 300 MB / < 1 GB         |

Measurements taken so far, single process, from the `run.timing.phases_ms` of the JSON report
(`sources/engine/api.py:_Stopwatch`, phases `configure`, `discover`, `analyze`, `rules`):

| Corpus      | Run                | Result                           |
|-------------|--------------------|----------------------------------|
| 300 C files | no cache           | 0.96 s                           |
| 300 C files | cache, cold        | 1.07 s                           |
| 300 C files | cache, warm        | 0.42 s                           |
| 300 C files | cache, one changed | 0.44 s                           |
| 837 files   | no cache, by phase | `analyze` ~2.0 s, `rules` ~1.3 s |

The `analyze` phase (load, lex, parse, project context) costs more than the `rules` phase. A pool that runs only the
rules in parallel gains at most part of 1.3 s on 837 files, and pays process start and data transfer; the cache removes
both phases for unchanged files. This finding is the reason parallelism is deferred (section 7).

## 3. Measuring first (PERF-01)

- A `benchmarks/` top-level directory holds a harness script, corpus definitions (synthetic generator and pinned
  open-source projects fetched by script) and result history.
- Metrics: wall time, CPU time, peak RSS, per-phase time, per-rule time, cache hit rate, files per second.
- Tools: `cProfile` or `pyinstrument`, `py-spy` for sampling, `tracemalloc` for memory, `python -X importtime` for
  startup.
- CI runs the harness on a fixed runner class and records trends; warn-only at 15 percent first, gate later
  (plan 11).

## 4. File selection

| Topic                                | Design                                                                                                                                                                                                                               |
|--------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Discovery                            | Inside a git work tree with `use_gitignore = true`: `git ls-files -z --cached --others --exclude-standard` (`engine/scanner.py:_git_files`); else a sorted directory walk that prunes ignored directories (`scanner.py:_walk_files`) |
| Include and exclude                  | Globs from config and flags, compiled once                                                                                                                                                                                           |
| Languages                            | `.c`, `.h` and the other kinds of `sources/analysis/source.py:detect_file_kind`; 3.0.0: the languages of `[jccs] languages`, assigned by `sources/languages/assign.py:assign_language` (plan 20 §3.3)                                |
| Size                                 | Files over `max_file_size` are listed without content (`scanner.py:load_files`)                                                                                                                                                      |
| `--changed-only`                     | File list from git (plan 10); the whole project stays loaded, findings are reported for changed files                                                                                                                                |
| `--stdin-filelist`, positional paths | Used verbatim, then filtered by include and exclude                                                                                                                                                                                  |
| Cache directories                    | The cache directories are removed from the file list (`engine/api.py:_without_caches`)                                                                                                                                               |
| Symlinks                             | Not followed (plan 04)                                                                                                                                                                                                               |
| Ordering                             | Always sorted, so results do not depend on directory enumeration order                                                                                                                                                               |

`.gitignore` (PERF-06): respecting it speeds scans and avoids vendored and build noise. Project-scope rules about
repository contents reason about the listed files, which are the tracked and untracked non-ignored files in git.

## 5. Work scheduling inside a file

1. Plan once per run (`sources/engine/plan.py:build_plan`): from the active rules compute the highest analysis layer
   needed (`ActivePlan.layer`).
2. Lazy layers (plan 04): no tokens when only file and line rules are active, no syntax tree when no syntax rule is.
3. Single-pass dispatch (PERF-04): one walk over tokens and nodes dispatches to interested rules by kind, instead of
   each rule scanning the file.
4. Cheap prefilters: a rule MAY declare required substrings or kinds; files without them skip the rule.
5. Per-rule accounting: cumulative time per rule, shown with `--super-verbose`; budget violations flagged by the
   benchmark job.
6. Lexer (PERF-05): one master regex with named groups (`sources/analysis/lexer.py:TOKEN_PATTERN`); tokens are slotted
   frozen dataclasses (`sources/analysis/tokens.py`). If budgets are missed: optimise hot loops, then compile hot
   modules (mypyc or Cython) as a last resort, with its packaging cost (plan 12).

## 6. Result cache (PERF-03, 2.1.0)

### 6.1 Location and switches

- Per project: `.JCCS/cache/cache.sqlite` (`sources/constants.py:CACHE_FILE_NAME`), stdlib `sqlite3`.
- On by default locally. Off under `--ci` unless `--cache <dir>` is given (clean-room determinism by default).
  `--no-cache` turns it off. Config keys `[jccs] cache` and `cache_dir` (plan 05). Resolution:
  `sources/engine/api.py:resolve_cache_directory`.
- `--stdin` opens the cache read-only: the buffer is not the file on disk (`engine/incremental.py:open_cache`).

### 6.2 What is cached

- Lexical typedef names of each content (`lex:<content hash>`) and per-file facts (`facts:<content>:<types>`): the
  cross-file information of one file (functions, prototypes, variables, typedefs, calls, macros, includes,
  references), serialisable (`sources/analysis/facts.py:FileFacts`). Project indexes are built from facts and units
  are parsed lazily, so unchanged files are never parsed.
- Diagnostics per file, before baseline and display filters, so changing `--fail-on`, `--min-severity` or the
  display flags never invalidates the cache.

### 6.3 Keys

| Component                                                              | Why                                                                                          |
|------------------------------------------------------------------------|----------------------------------------------------------------------------------------------|
| Path and content hash (sha256)                                         | Detect edits                                                                                 |
| Hash of the project typedef names                                      | Parsing depends on the typedefs of other files                                               |
| Plan signature (`engine/incremental.py:PlanSigner`)                    | Applicable checks, arguments, severities, overrides, custom rule files                       |
| Analysis settings (`engine/api.py:analysis_settings`)                  | Settings that change diagnostics without changing the plan (`max_file_size` today)           |
| Dependency digest of the file                                          | Every cross-file fact a check on that file can read                                          |
| `FILE_KEY_VERSION` (`engine/incremental.py`)                           | Change of the key recipe                                                                     |
| Engine fingerprint (`sources/cache/fingerprint.py:engine_fingerprint`) | Hash of every installed `sources/` file, version and schema: any code change wipes the cache |

The dependency digest replaces the separate project-scope entry of the first design. Checks whose findings for one
file depend on the other files analysed in the same run (`engine/incremental.py:FILE_SET_CHECKS`, the C-O4 path
component check) are never cached: they run at every run, without parsing.

### 6.4 Storage

- Tables `meta`, `facts`, `files` with a schema version (`store.py:CACHE_SCHEMA_VERSION`). Corruption, version
  mismatch or any read error discards and rebuilds the database; the reason is shown in verbose mode and in
  `run.cache` of the JSON report.
- Writes happen once, when the store closes, in one transaction, by the main process only. Lock wait:
  `CACHE_BUSY_TIMEOUT` (1 s).
- Least-recently-used pruning on close: at most `CACHE_MAX_FACT_ENTRIES` and `CACHE_MAX_FACT_BYTES` for facts,
  `CACHE_MAX_FILE_ENTRIES` and `CACHE_MAX_FILE_BYTES` for file entries; `PRAGMA incremental_vacuum` returns the space.
- A read-only directory opens the cache read-only; an unusable cache never fails a run.
- After `--fix`, the post-fix analysis is stored too (`engine/api.py:remember_run`).

### 6.5 CI trust (PERF-08)

A cache restored from an untrusted source could hide violations (poisoned entries). CI documentation MUST say:
restore caches only from the protected base branch, never from fork pull requests. An HMAC key in the key material
MAY be added for stricter setups.

### 6.6 Keys in 3.0.0 (PERF-12)

Plan 20 §7 and plan 18 §10.4 change the keys (ADD-11, LANG-08):

| Component          | 2.2.0                                                  | 3.0.0                                                                                                         |
|--------------------|--------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| Engine fingerprint | hash of `sources/`                                     | `sha256(vanilla fingerprint, jccs_api fingerprint, for each enabled addon: name, version, hash of its files)` |
| Lexical pre-pass   | `lex:<content>`                                        | `lex:<language>:<frontend version>:<content>`                                                                 |
| Facts              | `facts:<content>:<type hash>`                          | `facts:<language>:<frontend version>:<content>:<hints hash>`                                                  |
| File results       | path, content, type hash, plan, dependency digest      | + language, frontend version; the hints hash replaces the type hash                                           |
| Plan signature     | checks, arguments, severities, overrides, custom rules | + `[addon:<name>]` values, `[files]`, checked languages (CFG-24)                                              |

- `FILE_KEY_VERSION` and `CACHE_SCHEMA_VERSION` become `2`: the first 3.0.0 run rebuilds the cache once.
- Enabling, disabling or updating an addon changes the fingerprint and wipes the cache; with only C and Make, keys
  differ from 2.2.0 by their version only and the diagnostics are identical (ADD-13).
- `FILE_SET_CHECKS` is replaced by `Primitive.spans_files` (plan 21 §4.1); the C-O4 check keeps its behaviour.
- Frontends are pure and deterministic (plan 20 §4.2), so units of every language are cacheable and, once PERF-02
  resumes, parallelisable per language.

## 7. Parallelism and run timeout (PERF-02: implemented by SPEED-03, PERF-09: deferred)

Update of 2026-12-12: PERF-02 is implemented in 3.3.0 by plan 26 (`26-check-speed.md` §5, SPEED-03): a process pool
over files, `--parallel auto` by default, `-p 1` in one process; that plan is the reference for the design.
`--timeout` (PERF-09) stays deferred. The text below is the history of the decision.

Decision of 2026-12-04: `--parallel` (`-p`) and `check --timeout` are not built for now. Both flags stay declared and
are refused (`sources/constants.py:UNAVAILABLE_FLAGS`); exit code 5 (`TIMEOUT`) stays reserved and
unused. Reason: on 837 files the rules phase is ~1.3 s against ~2.0 s for analysis (section 2), a rules-only pool gains
little, and the warm cache already brings repeated runs under the targets.

The deferred design, kept for when measurements on large corpora justify it:

| Topic        | Design                                                                                                                                       |
|--------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| Mechanism    | `concurrent.futures.ProcessPoolExecutor` (threads gain nothing for CPU-bound lexing and rules); `spawn`-safe code                            |
| Scope        | Lexing, parsing and facts in workers, not only rules; a rules-only pool is rejected by the measurements                                      |
| Worker count | `--parallel auto` = `min(cpu_count, 8)` honouring affinity and cgroup CPU quotas; `--parallel 1` runs in-process                             |
| Small runs   | Serial below a file-count or size threshold, where pool start-up costs more than it saves                                                    |
| Worker init  | The initializer loads the rule catalog and compiled matchers once per worker                                                                 |
| Work unit    | Batches of files by count and size, largest files first to limit stragglers                                                                  |
| Payloads     | Paths and plan signature in; diagnostics and facts out as cache-codec dicts (`sources/cache/codec.py`)                                       |
| Cache        | Written by the main process only, after collecting results                                                                                   |
| Determinism  | Results collected, then sorted (plan 06); completion order never leaks into output                                                           |
| Failures     | A worker crash (`BrokenProcessPool`) marks the in-flight files `jccs/internal-error`, exit 1                                                 |
| Timeout      | `--timeout` sets a deadline: stop submitting, cancel pending work, stop the pool, write a partial report with `run.status` `timeout`, exit 5 |

## 8. Incremental analysis

Analysis is file-granular: files unchanged by content, typedef names, plan and dependency digest are served from the
cache; changed files are re-analysed. Cross-file incrementality comes from the dependency digest (section 6.3): a file
is re-checked when a fact it can read changes. With `--changed-only`, pull-request checks report on changed files
only.

`jccs watch` (plan 14) relies on this cache for its re-runs:

- Each iteration is a normal check with the cache on (`.JCCS/cache`, unless `--no-cache`), so only the files changed
  since the previous iteration are parsed; the rest come from `facts` and `files` entries.
- The first iteration warms the cache; later iterations cost about the warm-cache time plus the changed files
  (0.44 s for one changed file on 300 files, section 2).
- `watch` polls file metadata (plan 14) and never hashes contents itself; the content hash of section 6.3 decides what
  is reused, so a touched but unchanged file is a cache hit.
- `watch` and a concurrent `check` share the cache safely: one writer at a time, `CACHE_BUSY_TIMEOUT` on the lock.

## 9. Memory management

- One file is processed at a time where possible; tokens and trees of a file are released once its facts and
  diagnostics exist (plan 04).
- Slotted frozen dataclasses for tokens, diagnostics and locations; generators over lists where order allows.
- Oversize files are listed, not read in full.
- Diagnostics are capped per file and in total (plan 06) while true counts are kept.
- Decoded text is not retained beyond rule execution, except what fixers need in a fixing run.
- A memory regression check (peak RSS on the medium corpus) belongs to the benchmark job.

## 10. Startup cost (PERF-07)

- Lazy imports at command level (plan 01): `--version`, `--help`, `info` and `--completion` MUST NOT import the
  engine, the rules or the styling library (`info` never imports the engine, `sources/subcommands/info/handler.py`).
- The console adapter initialises on first use, not at import.
- Budget test: total import time of `python -X importtime -m jccs --version` asserted in CI; the top importers are
  reviewed on every release.
- The rule catalog loads metadata only until rules are selected.

## 11. Decisions

| ID        | Topic                 | Decision                                                                                                                | Status      |
|-----------|-----------------------|-------------------------------------------------------------------------------------------------------------------------|-------------|
| `PERF-01` | Approach              | Measure first; targets provisional until the harness exists                                                             | accepted    |
| `PERF-02` | Parallelism           | Process pool over files, in-process at `--parallel 1`; implemented by SPEED-03 (plan 26 §5)                             | implemented |
| `PERF-03` | Cache backend         | SQLite (stdlib), per project `.JCCS/cache/`, main-process writer, file-granular with dependency digests                 | implemented |
| `PERF-04` | Rule scheduling       | Single dispatch pass with triggers and prefilters                                                                       | proposed    |
| `PERF-05` | Lexer implementation  | Master regex with named groups; compile only if budgets are missed                                                      | implemented |
| `PERF-06` | `.gitignore` handling | Respect it through `git ls-files` when `use_gitignore = true`                                                           | implemented |
| `PERF-07` | Startup               | Lazy imports with a CI budget test                                                                                      | partial     |
| `PERF-08` | CI cache trust        | Restore only from protected branches; document the risk                                                                 | accepted    |
| `PERF-09` | Run timeout           | `check --timeout` deadline with partial report and exit 5; not built now                                                | deferred    |
| `PERF-10` | Cache under `--ci`    | Off unless `--cache` is given                                                                                           | implemented |
| `PERF-11` | Cache for `watch`     | Every `watch` iteration uses the project cache; no separate in-memory cache                                             | accepted    |
| `PERF-12` | Cache keys in 3.0.0   | Fingerprint with `jccs_api` and enabled addons; language and frontend version in keys; cache schema 2 (ADD-11, LANG-08) | accepted    |

## 12. Risks

| Risk                                           | Impact             | Mitigation                                                                           |
|------------------------------------------------|--------------------|--------------------------------------------------------------------------------------|
| Python too slow for large repositories         | Poor CI times      | Cache, `--changed-only`; parallelism when measured useful; compile hot paths last    |
| Process pool overhead dominates small projects | Slower than serial | Serial below a threshold (deferred design)                                           |
| Cache invalidation bugs                        | Wrong results      | Key includes every input; doubt is a miss; differential test cached against uncached |
| SQLite locking in a shared cache               | Failures           | Single writer at close; busy timeout; read-only open; corruption fallback            |
| Cache growth                                   | Disk use           | LRU pruning by entries and bytes, incremental vacuum                                 |
| Memory growth with many workers                | OOM in containers  | Cap workers by memory estimate; batch sizing (deferred design)                       |

## 13. Invariants and limits

INVARIANT: a run with the cache gives the same diagnostics as a run without it (differential tests, group `ENGINE`).
INVARIANT: any change of the installed `sources/` files wipes the cache (`cache/fingerprint.py:engine_fingerprint`);
           in 3.0.0 so does any change of `jccs_api/` or of the set, versions or files of the enabled addons (PERF-12).
INVARIANT: an unusable cache never fails a run; it is rebuilt or bypassed (`cache/store.py:CacheStore`).
INVARIANT: only the main process writes the cache, once per run, in one transaction (`cache/store.py:CacheStore.close`).
INVARIANT: discovery output is sorted, whatever the enumeration order (`engine/scanner.py:discover_files`).
LIMIT:     every discovered file is read and hashed at each run; there is no `(mtime, size)` pre-check.
LIMIT:     the whole project stays loaded with `--changed-only` and positional paths; only reporting is narrowed.
LIMIT:     `--parallel` and `--timeout` are refused (exit 2); exit code 5 is reserved and unused.
LIMIT:     the C-O4 path component check is never cached (`engine/incremental.py:FILE_SET_CHECKS`).
LIMIT:     the cache is coarse with addons: any change of an enabled addon wipes every entry (18-addon-system.md §16).
TODO:      benchmark harness, corpora and CI trend job (PERF-01, plan 11).
TODO:      single-pass dispatch and prefilters (PERF-04).
TODO:      import-time budget test (PERF-07).
TODO:      per-rule time under `--super-verbose`.
TODO:      cache schema 2 and the 3.0.0 keys (PERF-12, 20-language-frontends.md §7).

## 14. Open questions

1. What worker memory ceiling should `--parallel auto` assume in constrained CI containers, if PERF-02 is resumed?
2. Should an `(mtime, size)` pre-check skip hashing unchanged files, now that `watch` re-runs often?
3. Which corpus size makes the deferred pool worth building (measure on a 10k-file corpus)?
