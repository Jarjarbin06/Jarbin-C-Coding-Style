# 09 — Performance

|                     |                                                                              |
|---------------------|------------------------------------------------------------------------------|
| **Status**          | Draft v0.1 — proposal for review; **targets are provisional until spike S3** |
| **Date**            | 2026-11-30                                                                   |
| **Depends on**      | 04 C source analysis, 05 Configuration, 06 Diagnostics                       |
| **Feeds**           | 10, 11, 12                                                                   |
| **Decision prefix** | `PERF-`                                                                      |

> **Implementation note (2026-12-03).** The parser is hand-written (plan 04 note): mentions of tree-sitter below
> (cache key, payloads, lazy imports) do not apply. Analysis is single-process; `--parallel` and `--cache` are not
> implemented.

## 1. Purpose and scope

Roadmap definition: *define caching, parallelism, incremental analysis, file selection and memory management.*

JCCS is written in Python and runs in three very different contexts: a student re-running it every few minutes, a git hook that must finish before the developer loses patience, and CI on large repositories. The plan therefore starts with **measurement** and uses a small set of well-understood techniques: lazy analysis, single-pass dispatch, content-hash caching, and process-level parallelism.

**Principle:** correctness and determinism beat speed. Any doubt about cache validity is a cache miss; parallel runs must produce the same bytes as serial runs.

## 2. Targets (provisional — validate in spike S3)

| Scenario                               | Corpus                | Target                          |
|----------------------------------------|-----------------------|---------------------------------|
| Startup: `jccs --version`, `jccs info` | —                     | < 100 ms                        |
| Typical project, cold, 1 core          | ~50 files / ~10k LOC  | < 2 s                           |
| Same, warm cache                       | same                  | < 0.5 s                         |
| Medium, cold, 4 cores                  | ~1k files / ~100k LOC | < 10 s                          |
| Medium, warm cache                     | same                  | < 1 s                           |
| Large                                  | ~10k files / ~1M LOC  | informational in v1, no promise |
| Peak memory                            | medium / large        | < 300 MB / < 1 GB               |

**Spike S3 (2 days):** build the benchmark harness (section 10), measure a naive prototype of lexer + three rules on the corpora, and adjust the numbers above and the design below accordingly.

## 3. Measuring first

- `benchmarks/` (new top-level directory) with a harness script, corpora definitions (synthetic generator + pinned open-source projects fetched by script), and result history.
- Metrics: wall time, CPU time, peak RSS, per-phase time (discover, read, lex, parse, rules, post-process, render), per-rule time, cache hit rate, files/s.
- Tools: `cProfile`/`pyinstrument`, `py-spy` for sampling, `tracemalloc` for memory, `python -X importtime` for startup.
- CI runs the harness on a fixed runner class and **records trends**; initially warn-only at ±15%, gate later (plan 11).

## 4. File selection

| Topic                                 | Design                                                                                                                                  |
|---------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| Discovery                             | Iterative `os.scandir` walk; **prune excluded and hidden directories before descending** (hidden = dot-prefixed, as in the legacy tool) |
| Include/exclude                       | Compile globs once into a matcher (gitignore-like semantics; library vs in-house decided in an ADR — keep dependencies minimal)         |
| Languages                             | Extension map from config (`c`, `h` by default)                                                                                         |
| Size/binary                           | Stat first; skip over the cap (plan 04); binary detection reads a small prefix only                                                     |
| Git fast path                         | Inside a git repository, `git ls-files -z` (plus untracked when configured) is faster and honours `.gitignore` (PERF-06)                |
| `--changed-only`                      | File list from git diff (plan 10); project-scope rules still see the full file list but report only on changed files                    |
| `--stdin-filelist` / positional paths | Used verbatim, then filtered by include/exclude                                                                                         |
| Symlinks                              | Not followed (plan 04)                                                                                                                  |
| Ordering                              | Always sorted so results are independent of directory enumeration order                                                                 |

**`.gitignore` question (PERF-06):** respecting it speeds scans and avoids vendored/build noise, but project-scope rules about repository contents (e.g. "no build artifacts committed") must reason about **tracked** files, not the working tree. Proposal: `use_gitignore = true` for file-level rules; project-scope rules use the tracked-file list (`git ls-files`) when in git, else the walked list.

## 5. Work scheduling inside a file

1. **Plan once per run** (plan 01 `engine/plan.py`): from the active rules compute the highest layer needed and the union of `triggers`.
2. **Lazy layers** (plan 04): no tokens if only file/line rules; no syntax tree if no syntax rules (PERF-04 context).
3. **Single pass dispatch:** one walk over tokens/nodes dispatches to interested rules by kind, instead of each rule scanning the file (O(rules × tokens) -> O(tokens + matches)).
4. **Cheap prefilters:** a rule may declare required substrings/kinds; files without them skip the rule entirely.
5. **Per-rule accounting:** cumulative time per rule recorded always, surfaced with `--super-verbose`; budget violations flagged in CI benchmarks.
6. **Lexer:** a single master regex with named groups (PERF-05); token objects use `__slots__`. Escalation path if budgets are missed: optimise hot loops, then consider compiling hot modules (mypyc/Cython) — which has packaging cost (plan 12) and is a last resort.

## 6. Caching (PERF-03)

**What is cached:** the list of *raw* diagnostics per file (after inline suppression, before baseline and severity threshold) so changing `--baseline` or `--fail-on` never invalidates the cache.

**Key** = hash of:

| Component                                                                                   | Why                                                                                                                             |
|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| File content (sha256)                                                                       | Detect edits; `(mtime, size)` is only a fast pre-check that avoids hashing unchanged files — any mismatch falls back to hashing |
| Effective per-file rule set + arguments (from `ResolvedConfig`, incl. `[override]` effects) | Config changes                                                                                                                  |
| Rule implementation fingerprint (rule version/hash)                                         | Rule behaviour changes                                                                                                          |
| JCCS version + analysis version + tree-sitter version                                       | Parser behaviour changes                                                                                                        |
| Selected options that alter analysis (`tab_width`, `max_file_size`, EOL options)            | Same                                                                                                                            |

**Not cached per file:** project-scope rule results (keyed by a hash of the file list and relevant facts, stored separately).

**Storage:** a single SQLite database (`.jccs/cache/cache.sqlite`, stdlib `sqlite3`), written by the **main process only**, with a schema version. Corruption, version mismatch, or any read error -> discard and rebuild silently (log in verbose). Size cap with least-recently-used pruning. `--cache <path>` points CI at a restored directory; `--no-cache` disables reads and writes.

**Defaults:** caching on locally; under `--ci`, caching only when `--cache` is given explicitly (clean-room determinism by default).

**CI trust (PERF-08):** a cache restored from an untrusted source could hide violations (poisoned entries). Guidance: restore caches only from the protected base branch, never from fork pull requests; optionally include an HMAC key in the key material for stricter setups.

### 6.1 Implemented design (2.1.0)

Decisions of 2026-12-04: per-project `.JCCS/cache/`, off under `--ci` unless `--cache`, both config keys (`[jccs] cache`,
`cache_dir`) and flags, and the complete cache (file-granular, cross-file checks included).

- Per-file *facts* (`sources/analysis/facts.py`): the cross-file information of one file (functions, prototypes,
  variables, typedefs, calls, macros, includes, references), serialisable, keyed by content hash and the hash of the
  project typedef names. Project indexes are built from facts; units are parsed lazily, so unchanged files are never
  parsed.
- File entry key: path, content hash, typedef-names hash, plan signature (applicable checks, arguments, severities,
  overrides, custom rule files), analysis options, and the file's *dependency digest* (every cross-file fact a check on
  that file can read). This replaces the separate project-scope entry of the original design.
- Engine fingerprint (hash of every installed `sources/` file + version + schema) wipes the cache on any code change.
- Checks reporting once per directory across files (C-O4 path components) are never cached.
- Measured on 300 C files: no cache 0.96 s, cold 1.07 s, warm 0.42 s, one file changed 0.44 s.

## 7. Parallelism (PERF-02)

| Topic        | Design                                                                                                                                                                                  |
|--------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Mechanism    | `concurrent.futures.ProcessPoolExecutor` (GIL makes threads useless for CPU-bound lexing/rules); start method `spawn`-safe so macOS/Windows behave                                      |
| Worker count | `--parallel auto` = `min(cpu_count, 8)` honouring affinity and container CPU quotas (cgroups); `--parallel 1` runs **in-process** (debuggable, no pool)                                 |
| Worker init  | Initializer loads the rule catalog and compiled matchers once per worker; lazy imports keep spawn cost low                                                                              |
| Work unit    | Batches of files (by count and total size) to amortise IPC; largest files first to limit stragglers                                                                                     |
| Payloads     | Send paths + config hash; return diagnostics as slotted frozen dataclasses/tuples (small, picklable). Tree-sitter objects never cross process boundaries                                |
| Determinism  | Results are collected, then sorted (plan 06); completion order never leaks into output                                                                                                  |
| Failures     | A worker crash (`BrokenProcessPool`) marks the in-flight files `jccs/internal-error` and the run exits 1 — never a silent pass                                                          |
| Timeouts     | `--timeout` sets a global deadline: stop submitting, cancel pending work, terminate the pool, write a partial report, exit 5; per-file/per-rule budgets guard runaway regexes (plan 03) |
| Windows      | Supported only if plan 01 open question 1 says yes; keep `spawn`-compatible code regardless                                                                                             |

## 8. Incremental analysis

v1 is **file-granular**: unchanged files (by content hash + config/rules hashes) are served from cache; changed files are re-analysed. Cross-file incrementality is deliberately out of scope — project-scope rules are designed to need only file lists and small facts, so recomputing them is cheap. Combined with `--changed-only` this gives fast pull-request checks. Watch mode (`--watch`) is a later candidate, not part of v1.

## 9. Memory management

- Stream: a worker handles one file (or batch) at a time and **releases** tokens/tree/model before the next (PERF context in plan 04).
- Slotted frozen dataclasses for `Token`, `Diagnostic`, `Location`; generators over lists where order allows.
- Skip oversize/binary files before reading them fully.
- Diagnostics are capped per file/total (plan 06) while true counts are tracked separately.
- Avoid retaining decoded text beyond rule execution, except what fixers need in a fixing run.
- Add a memory regression check (peak RSS on the medium corpus) to the benchmark job.

## 10. Startup cost (PERF-07)

- Lazy imports at command level (plan 01 P8): `--version`, `--help`, `info`, `--completion` never import the engine, rules, tree-sitter, or the styling library.
- The legacy code initialised the console library at import time; the new adapter initialises on first use.
- Budget test: `python -X importtime -m jccs --version` total import time asserted in CI; the top importers are reviewed on every release.
- Rule catalog loads **metadata only** until rules are selected; `.ini` parsing is lazy per rule, cached in the SQLite cache keyed by file hash for built-ins.

## 11. Decisions register

| ID      | Decision              | Options                                                 | Recommendation                                                    | Status   |
|---------|-----------------------|---------------------------------------------------------|-------------------------------------------------------------------|----------|
| PERF-01 | Approach              | Optimise by intuition / measure first                   | Measure first; targets provisional until S3                       | Proposed |
| PERF-02 | Parallelism           | Threads / processes / async                             | Process pool, in-process at `--parallel 1`                        | Proposed |
| PERF-03 | Cache backend         | JSON shards / SQLite                                    | SQLite (stdlib), main-process writer                              | Decided  |
| PERF-04 | Rule scheduling       | One pass per rule / single dispatch pass                | Single pass with triggers and prefilters                          | Proposed |
| PERF-05 | Lexer implementation  | Hand-rolled scanner / master regex / compiled extension | Master regex first; compile only if budgets are missed            | Proposed |
| PERF-06 | `.gitignore` handling | Ignore / respect / split by rule scope                  | Respect for file-level rules; tracked-file list for project rules | Proposed |
| PERF-07 | Startup               | Eager / lazy imports with budget test                   | Lazy with CI budget                                               | Proposed |
| PERF-08 | CI cache trust        | Trust all / restrict sources                            | Restore only from protected branches; document risk               | Decided  |

## 12. Risks

| Risk                                              | Impact             | Mitigation                                                                          |
|---------------------------------------------------|--------------------|-------------------------------------------------------------------------------------|
| Python too slow for large repos                   | Poor CI times      | Cache + `--changed-only` + parallelism; compile hot paths as last resort            |
| Process pool overhead dominates on small projects | Slower than serial | Auto-select serial below a file-count/size threshold                                |
| Cache invalidation bugs                           | Wrong results      | Key includes every input; "doubt = miss"; differential test cached vs uncached runs |
| SQLite locking in shared CI cache                 | Failures           | Single writer; read-only open when path is read-only; corruption fallback           |
| Memory growth with many workers                   | OOM in containers  | Cap workers by memory estimate; batch sizing                                        |

## 13. Planning tasks and exit criteria

- [ ] Run spike S3; record measured numbers; revise section 2.
- [ ] Define corpora (small/medium/large) and how they are obtained.
- [ ] Specify the cache schema and key composition as a table with versioning.
- [ ] Decide the glob-matching approach (in-house vs library) via ADR.
- [ ] Specify worker batching and the serial-below-threshold heuristic.
- [ ] Define the benchmark CI job and its reporting.

**Exit criteria:** budgets confirmed by measurement; cache key table approved; parallel determinism strategy approved; benchmark harness design agreed.

## 14. Open questions

1. Is a `--watch` mode wanted soon after v1 (editor-less students, hook-less workflows)?
2. ~~Should the cache default location be per-project or user-level?~~ Decided (2026-12-04): per-project, `.JCCS/cache/`.
3. What worker memory ceiling should `--parallel auto` assume in constrained CI containers?
