# 38: Memory budget

Code:    sources/analysis/project.py, sources/analysis/source.py, sources/analysis/unit.py, sources/engine/runner.py,
         sources/engine/pool.py, sources/engine/forecast.py, sources/fixers/session.py, sources/fixers/scope.py,
         sources/outputs/json/, sources/outputs/sarif/, sources/outputs/html/, sources/outputs/jsonl/,
         sources/configs/project.py, sources/constants.py, scripts/bench.py, scripts/field.py,
         addons/jccs-python/, addons/jccs-cpp/, addons/jccs-typescript/
Plans:   37-hardening.md, 26-check-speed.md, 30-fix-speed.md, 09-performance.md, 20-language-model.md,
         19-public-api.md, 39-incremental-fix.md
Checked: 2026-12-23
Status:  accepted
Version: 3.9.2
Prefix:  MEM-

JCCS 3.9.2 keeps every check and fix under 1 GB of memory on large projects, and under the budget a project sets
with `[jccs] max_memory`, by keeping only the facts of the files it does not check, streaming the large reports,
bounding its caches in bytes and admitting work against a measured budget.

## 1. Purpose and scope

Plan 37 (HARDEN-48) set the goal: under 1 GB of resident memory, parent and workers together, for every
`jccs check` with or without `--fix` and any `-p`, on the field projects of 2026-12-23 (redis `src` included), and a
`[jccs] max_memory` setting (empty or absent: no limit) that JCCS respects or ends with a clean exit 4, never an
out-of-memory kill. This plan is the design, from the memory study of 2026-12-23 (measures under a 1.5 GB cgroup,
`memory.peak` of parent and workers; scripts kept in `/tmp/jccs-manual/memory/scripts/` until the plan is done).

In scope: the project context, the source files, the large reports, the fix caches, the addon contexts, the budget
and its measurement, the memory bench. Out of scope: a compact token representation (section 9), the bounded reads
of user inputs (plan 37 HARDEN-47, 3.9.1), the speed fixes of plan 37 (HARDEN-44, HARDEN-46, 3.9.1).

## 2. Measures

| Case                                              | Peak 3.9.0      | Where the memory goes                                   |
|---------------------------------------------------|-----------------|---------------------------------------------------------|
| redis, `check src/ziplist.c` (one 100 KB target)  | over 1.5 GB     | units of all 848 C files of the project kept            |
| redis, `check src -p 1`                           | 1.6 GB          | the same, plus 118 840 diagnostics (about 90 MB)        |
| redis, `check src -p 1 -f json`                   | (killed)        | plus the whole JSON document and its 76 MB string       |
| jq, `check src/parser.c --fix` (140 KB)           | 1.1 GB          | 64 single-file contexts of about 13 MB each             |
| one 1 MB C file                                   | 196 MB          | the unit of that file                                   |

A C unit costs about 95 bytes per byte of source (`ziplist.c`, 100 KB: 0.67 MB of source file, 4.59 MB of tokens,
4.09 MB of tree, index and facts). Its `FileFacts` cost 0.08 MB, 120 times less.

`sources/analysis/project.py:build_project_context` keeps the tokens of every C file in a local dict during the lex
pass, then `units.store(unit)` keeps the unit of every file; `release()` frees only the analysed files. The other
files' units stay until the end of the run, although only their `FileFacts` and typedef names are read: with the
units released after their facts, a run rebuilds 1 unit for `ziplist.c` and 227 for `src/` (exactly the targets).

With a study patch that keeps the facts only: `ziplist.c` 350 MB, `src -p 1` 501 MB (text), `src -p 2` 886 MB for
both processes (596 MB for the largest). `-f json` still adds 630 MB (section 4). The fix caches bounded to 4 and 8
entries bring `parser.c --fix` to 402 MB.

## 3. Project context keeps facts (MEM-01 to MEM-03)

- MEM-01, facts only: `build_project_context` keeps, for every file that is not a target of the run, its
  `FileFacts` and the lexical names the context needs (typedef names, `remember_project`), never its tokens nor
  its unit. The lex pass frees the tokens of a file as soon as its facts and names are taken. A target's unit is
  built when its checks run and released after them (already the rule of `release()`). A unit asked for a context
  file (a rule that reads another file's unit) is rebuilt on demand and not kept.
  - The rebuild costs a second lex of the targets (about +40 % of the cold analyze phase on redis, 13 s). A token
    cache bounded in bytes, `CONTEXT_TOKEN_CACHE_BYTES` (64 MiB, counted in the budget of section 7), keeps the
    tokens of the most recent files and avoids most of it.
  - `JT_facts_lazy_units` keeps its meaning (units are built lazily) and gains: no unit of a context file is alive
    after the context is built.
  - As built: the units of the checked files are kept from the parse pass up to `CONTEXT_UNIT_KEEP_BYTES` (256 MiB,
    in path order, the order of the checks), so that a project that fits is parsed once; beyond it they are parsed
    again for their checks (redis `src -p 1`: 41 s to about 60 s, 1.7 GB to about 640 MB). A file without the word
    `typedef` is not lexed for its typedef names (it can declare none).
- MEM-02, no parse without project rules: when the plan of a language has no rule at the project layer
  (`plan.language_layer(language) < Layer.PROJECT`), its context files are lexed for their names and not parsed.
- MEM-03, lazy source files: for a file that is not a target, `SourceFile` keeps its raw bytes and their hash;
  `text`, `lines` and `line_starts` are computed on first use and not kept (the class stays frozen; the derived
  values move to a side cache bounded in bytes). Estimated saving: 150 to 200 MB on redis (the source files of the
  1 965 project files reach 240 MB today).

Cache keys and results do not change: the digests already come from the facts and the raw content. The JSON report
and the SARIF digests of the corpus and of the bench stay byte-identical.

## 4. Streaming reports (MEM-04)

- MEM-04: the JSON, JSON Lines, SARIF and HTML renderers write to the destination stream piece by piece (one
  diagnostic at a time, with the same indentation), instead of building the whole document and one string. The
  output stays byte-identical (bench and corpus digests, `JT_APPLICATION_JCCS_Formats`). `render_report` keeps its
  string form for small reports and the tests; the handler calls the stream form for files and stdout. Saving on
  redis `src -f json`: 630 MB.
- The HTML report embeds the JSON report: it streams it into its `<script type="application/json">` element.

## 5. Fix caches in bytes (MEM-05)

- MEM-05: the caches of the fix engine are bounded by their size in bytes, not by a count: `SINGLE_FILES_KEPT` (64
  single-file contexts) and `FIX_KEPT_UNITS` (512 units) become `FIX_CONTEXT_CACHE_BYTES` and
  `FIX_UNIT_CACHE_BYTES` (each 128 MiB by default, inside the budget), with an estimate of each entry from its
  source size (section 7). Measured: `parser.c --fix` 1.1 GB to about 400 MB.
- The unit `fixers/session.py:_single_file` builds for a proof is the one `fixers/scope.py:ScopedCounter._patched`
  uses (plan 37 HARDEN-44): one analysis per proof, not two.

## 6. Addons (MEM-06)

- MEM-06: the contexts the addons build follow MEM-01: `ContextView.link_index` keeps the units it builds for the
  facts of a language up to `CONTEXT_UNIT_KEEP_BYTES`, and drops the others once their facts are taken. As built: the
  cache of parsed modules of jccs-python that this section named no longer exists (its only `lru_cache` holds 4
  module indexes), so no addon code changes and no addon release is needed. `jccs_api` gains revision 4 for the lazy
  source files of MEM-03 (`SourceFile.lazy`, `build_source_file(lazy=)`); `Token` and the unit types are unchanged.

## 7. Budget (MEM-07, MEM-08)

- MEM-07, `[jccs] max_memory` and `--max-memory <size>`: a size (`768M`, `1G`, `1.5G`; units `K`, `M`, `G`, base
  1024), in the project file or the global `config.ini` (the project wins), or on the command line of `check`,
  `watch` and `ui` (the flag wins over both files, for that run; `--max-memory none` lifts a limit of the files);
  empty or absent means no limit. `PROJECT_CONFIG_VERSION` 8. `jccs init` writes the key commented. A value below
  `MAX_MEMORY_FLOOR` (256M) is refused: exit 3 in a file, exit 2 on the command line. The same budget applies to
  `check`, `--fix`, `watch` (each run) and the checks of `jccs ui`.
- MEM-08, enforcement:
  - Measure: the sum of the proportional set size (`Pss` of `/proc/<pid>/smaps_rollup`) of the parent and its
    live workers, sampled every `MEMORY_SAMPLE_SECONDS` (0.1) by a watchdog thread of the parent; RSS would count
    the copy-on-write pages of the workers twice. Where `/proc` is not readable, `resource.getrusage` peaks are the
    fallback and the budget is applied to the estimates only.
  - Estimate: each file costs `FILE_PEAK_BYTES_PER_SOURCE_BYTE` (220, measured: a C file of 1.6 MB peaks at 440 MB
    against a 96 MB base) times its size, plus a base per process (`MEMORY_BASE_BYTES` 96 MiB, `WORKER_BASE_BYTES`
    64 MiB), the same for every language (`engine/memory.py:file_estimate`).
  - Admission: a file, or a batch of the pool, starts only when `current + estimate <= budget`; otherwise it waits
    for a worker to finish. The worker count is `min(cpus, -p, (budget - parent) // (worker base + largest file
    estimate))`, at least 1; `engine/pool.py:make_batches` bounds the weight of a batch.
  - Refusal: a file of a checked language (checked, or read for its facts) whose estimate alone exceeds
    `budget - base` ends the run with exit 4: `jccs: error: <path> needs about <n> MB, more than [jccs] max_memory =
    <budget>` (hint: raise `max_memory`, exclude the file, or lower `max_file_size`).
  - Safety net: at 95 % of the budget, the watchdog stops the run cleanly (the workers end their batch with an
    error result, the parent raises an environment error). The run always exits 4, whatever the findings of the
    files already checked; the message gives the measured peak and the budget. No report file is written (a partial
    report could be read as a complete one), the cache keeps the files already checked, and `--fix` writes no file.
    The fix engine applies the same check before each proof and shrinks its caches first.
- Without `max_memory`, the admission still uses the estimates to choose the worker count of `-p auto` so that the
  1 GB goal holds (an internal default budget of 1 GB for that choice only; no refusal, no watchdog stop); an
  explicit `-p <n>` starts the workers asked.
- As built, the size parser is `sources/utils/sizes.py` (shared by the flag converter, the configuration and the
  engine), and an invalid global `max_memory` is ignored like any invalid global configuration.

## 8. Bench and gates (MEM-09)

- MEM-09: `scripts/bench.py` records the peak memory of each workload (the `memory.peak` of a systemd scope when
  available, else the `ru_maxrss` of the parent and the children) next to its time, and fails above the budget
  of the workload, like the time budgets. New workloads: redis-like large project, `src -p 1 -f json` under 500 MB;
  `-p auto` under 1 GB; jq `--fix` under 500 MB; one 1 MB C file under 150 MB.
- The corpus (`scripts/corpus.py`) records the peak of each project; `make field` (plan 37 HARDEN-49) checks the
  1 GB goal on redis and the refusal path of `max_memory` (a budget smaller than one file gives exit 4).
- Tests: the budget parser and its refusals (CONFIG), the admission and worker count from estimates (ENGINE, with a
  fake memory reader), the watchdog stop (ENGINE, fake reader), streaming renderers byte-identical (APPLICATION
  Formats), lazy contexts (ANALYSIS, `JT_facts_lazy_units` and a test that no context unit is alive).

## 9. Not in 3.9.2

- Compact tokens (arrays and flyweight views instead of one object per token, about 70 % of the token memory):
  `jccs_api` exposes `Token` as a protocol, but the C primitives rely on token identity and equality. A later plan.
- Compact diagnostics (tuples, about 50 % of their 90 MB on redis): after MEM-04, the diagnostics are the largest
  remaining item; a later plan measures them again.
- Garbage collector tuning (`gc.freeze`, thresholds): time only, not memory.

## 10. Order of work

| Step | Work                                                   | Done when                                                |
|------|--------------------------------------------------------|----------------------------------------------------------|
| 1    | Memory bench and field measures (MEM-09)               | Peaks recorded for every workload before any change      |
| 2    | Facts-only context, no parse, lazy sources (MEM-01-03) | redis `src -p 1` under 550 MB; digests unchanged         |
| 3    | Streaming reports (MEM-04)                             | `-f json` adds under 50 MB; outputs byte-identical       |
| 4    | Fix caches in bytes (MEM-05), addons (MEM-06)          | jq `--fix` under 500 MB; addon releases                  |
| 5    | Budget (MEM-07, MEM-08)                                | Refusal, admission and watchdog tests; `-p auto` < 1 GB  |
| 6    | Gate: tests, bench, fuzz, corpus, field, `/release 3.9.2` | Every workload within its time and memory budget     |

## 11. Decisions

| ID       | Topic            | Decision                                                                            | Status   |
|----------|------------------|-------------------------------------------------------------------------------------|----------|
| `MEM-01` | Facts only       | Context files keep facts and names, never tokens nor units; 64 MiB token cache      | accepted |
| `MEM-02` | No needless parse | Context files are not parsed when the language has no project rule                 | accepted |
| `MEM-03` | Lazy sources     | Context source files keep raw bytes; derived text on demand                         | accepted |
| `MEM-04` | Streaming        | JSON, JSON Lines, SARIF, HTML written piece by piece, byte-identical                | accepted |
| `MEM-05` | Fix caches       | Fix caches bounded in bytes; one analysis per proof                                 | accepted |
| `MEM-06` | Addons           | Addon contexts lazy; parsed-module cache bounded in bytes; no API change            | accepted |
| `MEM-07` | Setting          | `[jccs] max_memory` and `--max-memory` (empty: no limit), schema 8, floor 256M      | accepted |
| `MEM-08` | Enforcement      | Pss watchdog, estimates, admission, worker count; refusal and safety stop: exit 4   | accepted |
| `MEM-09` | Bench            | Peak memory per workload with budgets; corpus and field record it                   | accepted |

## 12. Invariants and limits

INVARIANT: no context file's tokens or unit are alive after the project context is built.
INVARIANT: the reports, the cache keys and the digests are the same before and after this plan.
INVARIANT: with `max_memory` set, a run either stays under it or ends with exit 4 and a message naming the budget;
it is never killed for memory.
LIMIT:     the budget measures Linux `Pss`; elsewhere it relies on the estimates and the `ru_maxrss` peaks.
LIMIT:     a single file larger than the budget allows cannot be checked; it must be excluded or the budget raised.
LIMIT:     as built, two bench targets of section 8 are not reached and the bench records the measured budgets: the
           large project with its JSON report peaks at about 530 MiB (target 500: the 256 MiB of units a check keeps,
           MEM-01), and one file of 1 MB at about 200 MiB (target 150: its unit and tokens alone). `-p auto` stays
           under 1 GB (670 MiB) and the fix of one large file at 49 MiB.

## 13. Open questions

None. Answered on 2026-12-23:

1. MEM-01: the token cache of 64 MiB is kept (no second lex on cold runs).
2. MEM-07: the budget is set in `jccs.ini` (and the global `config.ini`) and on the command line (`--max-memory`).
3. MEM-08: a run stopped by the safety net always exits 4.
