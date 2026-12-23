# 30: Fix speed

Code:    sources/fixers/engine.py, sources/fixers/scope.py, sources/fixers/conflicts.py, sources/fixers/verify.py,
         sources/fixers/tokens.py, sources/fixers/interactive.py, sources/fixers/session.py, sources/engine/pool.py,
         sources/analysis/project.py, sources/subcommands/check/fixing.py, scripts/
Plans:   07-automatic-fixing.md, 09-performance.md, 26-check-speed.md, 28-fix-coverage.md, 39-incremental-fix.md
Checked: 2026-12-21
Status:  done
Version: 3.7.0
Prefix:  FIXSPEED-

How `jccs check --fix` goes from a time that grows with the square of the project to a time that grows with its
size: multi-file fixes applied together, proofs computed only for the fixes applied, the state before a fix taken from
the pass instead of analysed again, a project view with one file replaced instead of a copy, and the files of a pass
fixed in the process pool. It ships in 3.7.0, a minor release named "fix optimization".

## 1. Purpose and scope

In scope: `sources/fixers/engine.py:fix_project` and what it calls (collection, proofs, conflicts, verification,
passes), for `check --fix`, `check --fix --unsafe-fixes` and `check --fix --diff`, and the parts that
`--interactive` and the Fixes tab of `jccs ui` share with it. Out of scope: the check run itself (plan 26), the
fixers' own edits (plan 28), and what a fix changes in a file: every decision here MUST keep the fixed contents and
the report identical whenever the current engine converges (section 8).

## 2. Measurements

Generated C projects (2026-12-21, harness in `/tmp/jccs-fixbench`, to be committed as `scripts/bench_fix.py`,
FIXSPEED-01): `src/file_<i>.c` and a header `include/common.h` that declares one function per file and is included
by every file. Each file has 5 safe findings (trailing spaces, indentation, spacing), the review items C-A3
`add_const` (unsafe, multi-file: it also edits the declaration in the header) and C-A4 `add_static` (unsafe), and two
C-F2 findings (camelCase function names) whose `rename_identifier` is proposed, then refused. Engine time of
`fix_project`, one process, Python 3.15, no profiler:

| Files | `check` | `--fix` (safe) | Passes | Ratio fix / check | Time per file |
|------:|--------:|---------------:|-------:|------------------:|--------------:|
|   100 |  0.32 s |         1.56 s |      1 |             4.9 x |         16 ms |
|   200 |  0.60 s |         3.42 s |      1 |             5.7 x |         17 ms |
|   400 |  1.23 s |         7.35 s |      1 |             6.0 x |         18 ms |
|   800 |  2.78 s |        14.86 s |      1 |             5.3 x |         19 ms |
|  1600 |  4.46 s |        33.19 s |      1 |             7.4 x |         21 ms |

| Files | `--fix --unsafe-fixes` | Factor per doubling | Passes          | Fixes left |
|------:|-----------------------:|--------------------:|-----------------|-----------:|
|    25 |                  8.4 s |                   - | 20, no fixpoint |         56 |
|    50 |                 30.4 s |               3.6 x | 20, no fixpoint |        131 |
|   100 |                106.7 s |               3.5 x | 20, no fixpoint |        281 |

Safe fixes are linear with a slope (16 to 21 ms per file) and cost 5 to 7 times a check. Unsafe fixes on a shared
header are quadratic and never reach a fixpoint: `MAX_MULTI_FILE_PASSES` (20) stops them and leaves fixes unapplied.

Profile, `--unsafe-fixes`, 50 files (`cProfile`, cumulative seconds of 55.9 s):

| Hot spot                                                     | Calls | Cumulative | Share |
|--------------------------------------------------------------|------:|-----------:|------:|
| `engine.collect_fixes` (20 passes)                           |    20 |     43.1 s |  77 % |
| `engine._proven` -> `tokens.AddConst.proof`                  |  1658 |     36.3 s |  65 % |
| `verify.reparse` (lex and parse of a whole file)             |  3416 |     24.9 s |  45 % |
| `verify.inserted_tokens_only` (both texts tokenised)         |  1708 |     10.8 s |  19 % |
| `rename.RenameIdentifier.propose` (`project_rename_targets`) |  2000 |      5.5 s |  10 % |
| `engine.fix_multi`                                           |    19 |      5.2 s |   9 % |

Profile, safe fixes, 800 files (cumulative seconds of 30.8 s):

| Hot spot                                                        | Calls | Cumulative | Share |
|-----------------------------------------------------------------|------:|-----------:|------:|
| `engine.fix_file`                                               |   801 |     17.1 s |  56 % |
| `engine._rule_counts` (one-file project, whole plan, run twice) |  1602 |      6.3 s |  20 % |
| `scope.ScopedCounter.compare` (rules of project scope)          |   801 |      4.8 s |  16 % |
| `scope.ScopedCounter._patched` (copies of the project tables)   |   801 |      3.1 s |  10 % |
| `engine.build_project_context` (2 whole, 1602 one-file)         |  1604 |      8.5 s |  28 % |
| `engine.collect_fixes`                                          |     2 |      2.4 s |   8 % |

Shares are cumulative: a nested call counts in its callers too, so a column does not add up to 100 %.

## 3. Causes

1. Serialised multi-file fixes. `fix_project` skips a multi-file fix when one of its files already changed in the
   pass (plan 28 C6, `fixers.md` section 6.4). Every `add_const` of a function declared in a shared header (and every
   rename of such a function) touches that header, so one of them is applied per pass: a project of N such fixes needs
   N passes, and `MAX_MULTI_FILE_PASSES` cuts it at 20 with fixes left.
2. Eager proofs. Each pass collects every fix and runs its proof (`collect_fixes` -> `_proven`), including the fixes
   that the pass will skip, and the proposals that their fixer then refuses (`rename_identifier` computes the
   rename targets of the whole project first). A proof reparses each file the fix edits (`verify.reparse`) and
   tokenises both texts (`inserted_tokens_only`); the shared header grows with the project. One pass is N proofs of a
   file of size N.
3. The state before a fix analysed again. `fix_file` builds a one-file project of the content of the start of the
   pass and runs the whole plan on it (`_single_file`, `_rule_counts`), although the run of the pass already holds
   the diagnostics of that file and its unit.
4. Copies of the project. `ScopedCounter._patched` copies `files`, the C sources and `facts` for each substitution,
   and `_regrouped` copies the cross-file index tables: O(N) per fixed file, O(N^2) per pass.
5. One process. The files of a pass are independent (each reads the project of the start of the pass), but
   `fix_file` runs them one after the other; the process pool of plan 26 serves the check only.
6. A whole re-analysis per pass. `fix_project` rebuilds the project and runs the plan on every file after each pass
   (`fixers.md` section 6.4); with several passes, every untouched file is analysed again each time.

## 4. Multi-file fixes applied together (FIXSPEED-02)

A pass applies every multi-file fix whose edits do not conflict with the fixes kept before it, in priority order,
instead of one per shared file (`sources/fixers/engine.py:fix_project`):

- Order. The fixes of one file go first, as before plan 30 (`fix_file` per file); a multi-file fix that edits a file
  they changed waits for the next pass, so the order of the fixes, and the fixed contents, stay those of the engine
  before plan 30 whenever it converged.
- Conflicts and copies. The other multi-file fixes, by `priority`, go through `conflicts.resolve_conflicts` (a fix is
  kept when none of its edits conflicts in any of its files); `_distinct` drops the copies (two diagnostics of one
  name, its declaration and its definition, give the same edits).
- Fix groups. `_multi_groups` groups the kept fixes by the files they share (union-find over `Fix.paths`).
- Verification. `fix_multi_group` applies the fixes of a group to every file of the group and verifies each changed
  file as before (`_verify_multi`: structure, rule counts), the rules of project scope once on the set of changed
  files (`ScopedCounter.compare_files`). A failure retries by halves, a multi-file fix counting as one unit across its
  files; a fix that fails alone is rejected with the reason `fix_multi` gives, one that fails only with others waits.
- Passes. `MAX_PASSES` and `MAX_MULTI_FILE_PASSES` stay as safety limits; the projects of section 2 reach a fixpoint
  in 2 passes (`JT_FIXERS_JCCS_Speed:JT_multi_file_group_one_pass`, `JT_multi_file_group_beyond_old_limit`).

A fix whose edits do conflict (two renames of the same name, a rename and an `add_const` on the same parameter list)
still waits for the next pass.

## 5. Proofs only for the fixes applied (FIXSPEED-03)

- Deferred proofs. A multi-file fix of a fixer of `engine.py:BATCH_PROOF_KINDS` (`add_const`, whose proof reads only
  the text and the unit of the file) is proved at collection in the file of its diagnostic only (`_collect`); its
  other files are proved when its group is about to be applied (`_prove_group`), once per (file, fixer) on the text
  with the edits of every fix of the group. When that proof fails, each fix is proved alone; a fix that fails alone is
  left out of the pass and its diagnostic is proved in full from the next pass on (`eager`), so its fallback is found
  as before. A fix that the pass does not apply is not proved.
- Memo of the text before. `verify.py:reparse` and the token items of `inserted_tokens_only` keep the last texts
  (`lru_cache`): the proofs of the fixes of one file share the parse and the tokens of the text before.
- Rename tables. `rename.py:project_rename_targets` read every C file and every declared name of a file for each
  rename; the C files that mention each word (`_mentioning`) and the declared names and identifier tokens of each file
  by name (`_declared_in`, `_uses_in`) are now built once per project memo.
- The other callers keep proved fixes: `collect_fixes` (and `_unfixable`, the interactive session, the Fixes tab of
  `jccs ui`) proves every file of every fix as before.

## 6. Smaller costs per file (FIXSPEED-04, FIXSPEED-05)

- FIXSPEED-04, state before: built in another form. Taking the counts of the start of the pass from the run of the
  pass was rejected: the verification counts the content after on a one-file project (`_single_file`), and a rule
  that reads project data without being of project scope (an include resolution, the `[files]` entries) may count
  differently there, so before and after would no longer be counted alike. Instead, `_single_file` keeps the last
  `SINGLE_FILES_KEPT` (64) one-file projects by path, content and settings, and `_rule_counts` keeps the counts in the
  memo of the one-file project by the rules and settings of the plan: the content after the fixes of a file in one
  pass is its content before in the next pass, and every retry of a file starts from the same content. The counts are
  those of the same function on the same inputs, so nothing changes; on the Python corpus, 62 one-file runs become 40.
- FIXSPEED-05, project view: built. `scope.Overlay` is a mapping with a few entries changed or removed over a base
  that stays untouched; `ScopedCounter._patched` replaces the file, its source for `LazyUnits`, its facts and its
  includes with overlays, and `_regrouped` keeps only the changed entries of the cross-file indexes over the original
  tables: a substitution costs the size of the file, not the size of the project.
- Units kept during a fix run: `ProjectContext.release` keeps the most recent units of a project whose memo holds
  `KEPT_UNITS_MEMO_KEY` (cap `FIX_KEPT_UNITS`, 512); the fix engine sets it on every project it builds, since its
  proofs, renames and counters read the units of the pass again after their checks ran.
- `fix_project(..., start=(project, result))`, FIXSPEED-09: `check --fix` gives the project and the run of its check,
  so the first pass does not analyse the project a second time.

## 7. Process pool and incremental passes (FIXSPEED-06, FIXSPEED-07)

- FIXSPEED-06, pool: built for the fixes of one file. `engine.py:_fix_files` runs `fix_file` per file in a process
  pool when `FixOptions.parallel` allows it: `run_fixes` passes the `--parallel` of the check (`CheckReport.parallel`,
  None for auto) and `pool.resolve_workers` decides with `FIX_SECONDS_PER_FILE` per file, as the check does with its
  forecast. The workers start by `fork` from the main thread only and inherit the plan, the project and the fixes
  (`_FIX_STATE`); they return positions in the fix list of each file, so no diagnostic crosses the process boundary.
  Results are merged in path order, so the output does not depend on the worker count; a dead worker makes the pass
  run serially. `jccs ui` (its fix session runs in a job thread, with `forkserver`) fixes serially, and the fix
  groups of section 4 run in the parent.
- FIXSPEED-07, incremental passes: built. `engine.py:_Passes` keeps the result cache of the check in memory for the
  run (`CacheStore` without a database): the first pass is stored (`remember_project`, `store_results`), and each later
  pass is `load_project` plus `run_with_cache` on that store, so a file whose cache key did not change keeps its facts
  and diagnostics and is not parsed. The equality comes from the contract of the result cache (a warm check gives the
  diagnostics of a cold one). The first pass of a project with safe findings everywhere changes nearly every file, so
  the gain is in the later passes.
- `FixProject.analyse` gives the unit of the project for the text of a project file and keeps the units of the last
  32 other texts (`ANALYSED_MEMO_KEY`): the Python fixers analysed each file again for each fix.

## 8. Identical results (FIXSPEED-01)

- `scripts/bench_fix.py` (from `/tmp/jccs-fixbench`): generates the projects of section 2 (`--files N`, `--unsafe`),
  times `fix_project`, prints passes, applied, rejected and left fixes, and a digest of the fixed contents.
- Equality harness: on the rule examples of every built-in rule and of the official addons, on the C test corpora
  and on the generated projects where the current engine converges, the new engine MUST give the same fixed contents,
  the same applied and rejected fixes and the same report. Where the current engine stops at the pass limit, the new
  engine MUST apply at least the same fixes and reach a fixpoint.
- Tests (JarTest, group `FIXERS`): a project of N functions declared in one header, each with an `add_const` and a
  rename, converges in at most 3 passes with no fix left; the kept counts of FIXSPEED-04 are those of the same plan; the
  output of `-p 1` equals the output of the pool. A scaling test compares two sizes of the generated project (ratio,
  not absolute time, so that machine load does not decide it); existing time budgets are never relaxed.

## 9. Order of work and results

| Step | Work                                                         | State                                   |
|------|--------------------------------------------------------------|-----------------------------------------|
| 1    | FIXSPEED-01: `scripts/bench_fix.py`, equality harness, tests | done                                    |
| 2    | FIXSPEED-02 and FIXSPEED-03 (unsafe)                         | done                                    |
| 3    | FIXSPEED-04, FIXSPEED-05, FIXSPEED-09 (safe)                 | done (FIXSPEED-04 changed, section 6)   |
| 4    | FIXSPEED-06 (pool)                                           | done for the fixes of one file          |
| 5    | FIXSPEED-07 (incremental passes)                             | done                                    |
| 6    | Documentation (section 12), CHANGELOG 3.7.0                  | done                                    |

Results (2026-12-21, `scripts/bench_fix.py`, Python 3.12, 12 CPUs, a machine loaded by other runs, so the times are
upper bounds):

| Project (section 2) | Before plan 30                 | Plan 30, one process | Plan 30, 8 workers |
|---------------------|--------------------------------|----------------------|--------------------|
| 100 files, unsafe   | 106.7 s, 20 passes, fixes left | 5.1 s, 2 passes      | -                  |
| 200 files, unsafe   | about 6 min (not measured)     | 11.5 s, 2 passes     | -                  |
| 400 files, unsafe   | about 25 min (not measured)    | 27.4 s, 2 passes     | 23.0 s             |
| 800 files, safe     | 14.9 s                         | 16.0 s               | 9.2 s              |

C++ addon (`--unsafe-fixes`, C++ files with layout findings, renames and a shared header; digests unchanged at each
step): 40 files 9.1 s before, 4.3 s now; 80 files 37.3 s before, 11.3 s now. The steps: units of the check reused by
the C++ rename fixers (`_unit_of`, then `common.analysed`), dependency digests and per-file hints of the original
project kept in its memo (`DIGESTS_MEMO_KEY`, `FILE_HINTS_MEMO_KEY`), and units kept after their checks during a fix
run (`KEPT_UNITS_MEMO_KEY`, `FIX_KEPT_UNITS`). Sharing the units of the original project with each substituted project
and comparing the hints of the whole project when those of the fixed file changed gave no measurable gain and were
removed.

With the incremental passes (FIXSPEED-07) and the shared units of `FixProject.analyse`, on the test corpora (engine
time; the times after were measured on a loaded machine):

| Corpus (`.bench`)        | Before plan 30 | Plan 30, one process |
|--------------------------|----------------|----------------------|
| C, safe, 3 passes        | 8.3 s          | 4.9 s                |
| C, unsafe, 3 passes      | 35.8 s         | 20.5 s               |
| Python, safe, 5 passes   | 60.7 s         | 20.9 s               |
| Python, unsafe, 5 passes | 78.1 s         | 36.4 s               |
| C++, safe, 1 pass        | 61.2 s         | 39.1 s               |
| C++, unsafe, 2 passes    | over 25 min    | 251.4 s              |

Equality (`/tmp/jccs-fixbench/eq`, fixed contents, applied and rejected fixes and final diagnostics, against the code
before plan 30):

| Case                          | Result                                                                                  |
|-------------------------------|-----------------------------------------------------------------------------------------|
| 200 files, safe               | same                                                                                    |
| 10 files, unsafe              | same                                                                                    |
| C corpus, safe                | same                                                                                    |
| C corpus, unsafe              | same contents, fixes and diagnostics; 18 rejection records instead of 30 (fewer passes) |
| Python corpus, safe, unsafe   | same                                                                                    |
| C++ corpus, safe              | same                                                                                    |
| 30 files, unsafe              | differs as expected: before, 20 passes and fixes left; now 211 fixes and a fixpoint     |
| C++ corpus, unsafe            | not compared: over 25 min before; now 251 s, 2 passes, a fixpoint                       |

## 10. Decisions

| ID            | Topic             | Decision                                                                                             | Status      |
|---------------|-------------------|------------------------------------------------------------------------------------------------------|-------------|
| `FIXSPEED-01` | Measure and guard | `scripts/bench_fix.py`, equality harness, convergence and ratio tests; budgets never relaxed         | implemented |
| `FIXSPEED-02` | Multi-file fixes  | Fix groups by union-find; non-conflicting multi-file fixes applied together in one pass              | implemented |
| `FIXSPEED-03` | Proofs            | Deferred group proofs (`BATCH_PROOF_KINDS`), memo of the text before, rename tables per project      | implemented |
| `FIXSPEED-04` | State before      | One-file projects and their counts kept by content and plan (not taken from the run of the pass)     | implemented |
| `FIXSPEED-05` | Project view      | One file replaced in an overlay over the project tables; changed index entries only                  | implemented |
| `FIXSPEED-06` | Pool              | Fixes of one file in a forked pool; `-p` shared with the check; merge in path order; UI serial       | partial     |
| `FIXSPEED-07` | Passes            | After a pass, only changed files and files whose dependency digest changed are analysed again        | implemented |
| `FIXSPEED-08` | Release           | 3.7.0, "fix optimization" (minor: `-p` applies to `--fix`, unsafe multi-file fixes reach a fixpoint) | accepted    |
| `FIXSPEED-09` | First pass        | `check --fix` starts from the project and the run of its check (`fix_project(start=)`)               | implemented |

## 11. Invariants and limits

INVARIANT: when the engine before plan 30 converged, the new engine gives the same fixed contents, applied and
           rejected fixes and report (FIXSPEED-01, `scripts/bench_fix.py` digests, section 9).
INVARIANT: the output of `fix_project` does not depend on `FixOptions.parallel`
           (`JT_FIXERS_JCCS_Speed:JT_fix_pool_same_output`).
INVARIANT: every applied fix is proved (`Fixer.proof` or `Fixer.fallback_proof`) in every file it edits; the deferred
           files of a group are proved on the text with the edits of the group (`_prove_group`).
INVARIANT: a project twice as large takes at most 3 times as long to fix (`JT_fix_time_grows_with_size`).
LIMIT:     a fix group linked by a header included everywhere covers the whole project; it is verified in the parent,
           so a project made of one such group gains nothing from the pool.
LIMIT:     two fixes whose edits conflict still need one pass each; `MAX_MULTI_FILE_PASSES` stays the safety limit.
LIMIT:     only `BATCH_PROOF_KINDS` (`add_const`) defers its proofs; the renames and the multi-file fixers of the
           addons prove every file of every fix at collection.
LIMIT:     the pool of a fix pass needs `fork` from the main thread: `jccs ui` fixes serially.
LIMIT:     a fix that changes the hints of an addon language over its file (a renamed C++ type) makes its counter
           analyse every file of that language again.
INVARIANT: the run after a pass equals a full analysis of the new contents (`JT_later_pass_analyses_changed_files`).
INVARIANT: a kept one-file project or count is reused only for the same path, content, typedef names and settings,
           and the same rules of the same plan (`JT_one_file_counts_kept`).

## 12. Documentation to update

Written when the code lands (project rule: code, tests, documentation), in the same change:

| Page                                                      | Change                                                                                 |
|-----------------------------------------------------------|----------------------------------------------------------------------------------------|
| `devs/docs/sources/fixers.md`                             | Sections 3, 6.1 to 6.4: fix groups, proofs when kept, state before, project view, pool |
| `devs/docs/sources/engine.md`                             | `pool.py` also runs fix groups                                                         |
| `devs/docs/scripts.md`                                    | New section `bench_fix.py`                                                             |
| `devs/docs/tests.md`                                      | New `FIXERS` tests (convergence, counts, pool, ratio)                                  |
| `devs/docs/glossary.md`                                   | Entry "fix group"                                                                      |
| `docs/guides/fixing.md`                                   | Multi-file fixes applied together; `-p` applies to `--fix`; time of a large `--fix`    |
| `docs/reference/cli/check.md`, `flags.md`                 | Regenerated by `make docs` when the `parallel` description names `--fix`               |
| `docs/troubleshooting.md`                                 | Remove or update any entry about fixes left after `--unsafe-fixes`                     |
| `devs/plans/07-automatic-fixing.md`, `28-fix-coverage.md` | Passes and multi-file fixes point to this plan                                         |
| `CHANGELOG.md`                                            | 3.7.0: Changed: faster `--fix`, multi-file fixes in one pass, `-p` for `--fix`         |

## 13. Open questions

1. Interactive fixing (`-i`) and the Fixes tab ask about one fix at a time: do they keep one multi-file fix per pass,
   or offer the fixes of a group together? 3.7.0 keeps their order of questions and gains FIXSPEED-03 to 05 only.
2. A fix group that covers most of the project (a shared header): split it by the header's declarations so that the
   pool helps, or accept the LIMIT of section 11?
3. Settled (2026-12-21): `--fix` uses the `--parallel` of the check, `auto` by default, serial for a small pass.
