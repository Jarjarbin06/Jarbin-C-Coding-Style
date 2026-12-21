# 30: Fix speed

Code:    sources/fixers/engine.py, sources/fixers/scope.py, sources/fixers/conflicts.py, sources/fixers/verify.py,
         sources/fixers/tokens.py, sources/fixers/interactive.py, sources/fixers/session.py, sources/engine/pool.py,
         sources/analysis/project.py, sources/subcommands/check/fixing.py, scripts/
Plans:   07-automatic-fixing.md, 09-performance.md, 26-check-speed.md, 28-fix-coverage.md
Checked: 2026-12-21
Status:  accepted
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

A pass MUST apply every multi-file fix whose edits do not conflict with the fixes kept before it, in priority order,
instead of one per shared file:

- Fix groups. The files of a pass are grouped by the multi-file fixes that link them (union-find over `Fix.paths`).
  A file that no multi-file fix touches is a group of one, verified as `fix_file` does today.
- Conflicts. Inside a group, `conflicts.resolve_conflicts` runs over the single-file and multi-file fixes together,
  by `priority`; a multi-file fix is kept when none of its edits conflicts in any of its files (its edits leave or
  stay together). Every edit is against the content of the start of the pass, so offsets stay valid.
- Verification. The kept fixes of a group are applied to every file of the group; each changed file is verified as
  today (structure, rule counts), and the rules of project scope are compared once on the set of changed files
  (`ScopedCounter.compare_files`). A failure retries by halves over the fixes of the group (`_one_by_one`), a
  multi-file fix counting as one unit across its files.
- Passes. `MAX_PASSES` and `MAX_MULTI_FILE_PASSES` stay as safety limits; the reference projects of section 2 MUST
  reach a fixpoint in at most 3 passes.

A fix whose edits do conflict (two renames of the same name, a rename and an `add_const` on the same parameter list)
still waits for the next pass, as today.

## 5. Proofs only for the fixes applied (FIXSPEED-03)

- Collection proposes the edits; the proof (`Fixer.proof`, `Fixer.fallback_proof`, per file of a multi-file fix)
  runs when the fix is kept in its group, before it is applied. The fixes skipped by conflicts are not proved in that
  pass. A fix whose proof fails falls back or is dropped exactly as today (same `RejectedFix`, same fallback).
- Memo per file state. The proofs of one pass share one reparse per file content (`verify.reparse` keyed by the
  content digest) and the token stream of the content before comes from the unit of the project instead of a new
  tokenisation (`inserted_tokens_only`).
- The other callers keep proved fixes: `_unfixable` (which counts the fixes a rule may still get), the interactive
  session (a fix is proved before it is offered) and the Fixes tab of `jccs ui` (a listed fix is a proved fix).

## 6. Smaller costs per file (FIXSPEED-04, FIXSPEED-05)

- FIXSPEED-04, state before from the pass. The counts of the start of the pass (`baseline`) come from the
  diagnostics of the run of the pass for that file, restricted to the rules of the one-file count (`_local_plan`),
  and the unit before is `project.unit(path)`: one plan run per candidate content instead of two per file. A test
  MUST show that these counts equal the one-file counts on the rule examples and the corpora (C typedef names come
  from `project.type_names` in both).
- FIXSPEED-05, project view. `_patched` returns a view of the project with one file (its source, unit and facts)
  replaced, built over the tables of the project (an overlay mapping), and `_regrouped` keeps the changed index
  entries over the original tables: a substitution costs the size of the file, not the size of the project.

## 7. Process pool and incremental passes (FIXSPEED-06, FIXSPEED-07)

- FIXSPEED-06, pool. The fix groups of a pass run in the process pool of plan 26 (`sources/engine/pool.py`: `fork`
  for the CLI, `forkserver` for `jccs ui`, serial below the threshold of a small run). `check --fix -p <n>` uses the
  same worker count as the check; `-p 1` is serial. Results are merged in path order, so the output does not depend
  on the worker count. A group larger than a worker's share (a header-wide group) runs in one worker.
- FIXSPEED-07, incremental passes. After a pass, only the changed files and the files whose dependency digest changed
  (`ProjectContext.dependency_digest`, `LanguageFrontend.dependency_digest`, as the result cache does) are analysed
  and run again; the other files keep their source, unit and diagnostics of the previous pass.

## 8. Identical results (FIXSPEED-01)

- `scripts/bench_fix.py` (from `/tmp/jccs-fixbench`): generates the projects of section 2 (`--files N`, `--unsafe`),
  times `fix_project`, prints passes, applied, rejected and left fixes, and a digest of the fixed contents.
- Equality harness: on the rule examples of every built-in rule and of the official addons, on the C test corpora
  and on the generated projects where the current engine converges, the new engine MUST give the same fixed contents,
  the same applied and rejected fixes and the same report. Where the current engine stops at the pass limit, the new
  engine MUST apply at least the same fixes and reach a fixpoint.
- Tests (JarTest, group `FIXERS`): a project of N functions declared in one header, each with an `add_const` and a
  rename, converges in at most 3 passes with no fix left; the counts of FIXSPEED-04 equal the one-file counts; the
  output of `-p 1` equals the output of the pool. A scaling test compares two sizes of the generated project (ratio,
  not absolute time, so that machine load does not decide it); existing time budgets are never relaxed.

## 9. Order of work and targets

All steps ship together in 3.7.0.

| Step | Work                                                         | Target (section 2 projects, one process)      |
|------|--------------------------------------------------------------|-----------------------------------------------|
| 1    | FIXSPEED-01: `scripts/bench_fix.py`, equality harness, tests | baseline digests recorded                     |
| 2    | FIXSPEED-02 and FIXSPEED-03 (unsafe)                         | 100 files unsafe: 106.7 s to a few seconds    |
| 3    | FIXSPEED-04 and FIXSPEED-05 (safe)                           | 1600 files safe: 33.2 s to about 15 s         |
| 4    | FIXSPEED-06 (pool)                                           | about the number of cores faster again        |
| 5    | FIXSPEED-07 (incremental passes)                             | passes after the first cost the changed files |
| 6    | Documentation (section 12), CHANGELOG 3.7.0                  | -                                             |

Each step MUST keep the equality harness green before the next starts.

## 10. Decisions

| ID            | Topic             | Decision                                                                                             | Status   |
|---------------|-------------------|------------------------------------------------------------------------------------------------------|----------|
| `FIXSPEED-01` | Measure and guard | `scripts/bench_fix.py`, equality harness, convergence and ratio tests; budgets never relaxed         | accepted |
| `FIXSPEED-02` | Multi-file fixes  | Fix groups by union-find; non-conflicting multi-file fixes applied together in one pass              | accepted |
| `FIXSPEED-03` | Proofs            | Proof when a fix is kept, not when collected; one reparse per file content; tokens from the unit     | accepted |
| `FIXSPEED-04` | State before      | Counts and unit of the start of the pass taken from the run of the pass                              | accepted |
| `FIXSPEED-05` | Project view      | One file replaced in an overlay over the project tables; changed index entries only                  | accepted |
| `FIXSPEED-06` | Pool              | Fix groups in the process pool of plan 26; `-p` shared with the check; merge in path order           | accepted |
| `FIXSPEED-07` | Passes            | After a pass, only changed files and files whose dependency digest changed are analysed again        | accepted |
| `FIXSPEED-08` | Release           | 3.7.0, "fix optimization" (minor: `-p` applies to `--fix`, unsafe multi-file fixes reach a fixpoint) | accepted |

## 11. Invariants and limits

INVARIANT: when the current engine converges, the new engine gives the same fixed contents, applied and rejected
           fixes and report (FIXSPEED-01 equality harness).
INVARIANT: the output of `check --fix -p 1` equals the output of the pool (FIXSPEED-06).
INVARIANT: every applied fix is proved (`Fixer.proof` or `Fixer.fallback_proof`) on the content it is applied to.
LIMIT:     a fix group linked by a header included everywhere covers the whole project; it is verified in one worker,
           so a project made of one such group gains nothing from the pool.
LIMIT:     two fixes whose edits conflict still need one pass each; `MAX_MULTI_FILE_PASSES` stays the safety limit.
TODO:      every decision of this plan (status accepted); the reference numbers of section 2 are measured again after
           each step of section 9.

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
3. Does `--fix` default to `-p auto` like `check`, or to `-p 1` until the equality harness has run on more corpora?
