# 39: Incremental fix verification

Code:    sources/fixers/engine.py, sources/fixers/conflicts.py, sources/fixers/verify.py, sources/fixers/scope.py,
         sources/analysis/lexer.py, sources/analysis/parser.py, sources/analysis/unit.py, sources/analysis/project.py,
         sources/engine/runner.py, sources/rules/primitives/, sources/languages/c/frontend.py, scripts/bench.py,
         scripts/field.py
Plans:   37-hardening.md, 30-fix-speed.md, 38-memory.md, 07-automatic-fixing.md, 28-fix-coverage.md,
         26-check-speed.md
Checked: 2026-12-23
Status:  accepted
Version: 3.12.0
Prefix:  FIXINC-

`jccs check --fix` verifies each candidate content of a file at a cost that follows the lines the fixes changed, not
the size of the file, by re-using the lexing, parsing, facts and diagnostics of the unchanged part, with the same
verdict as a full re-analysis.

## 1. Purpose and scope

Plan 37 (HARDEN-44) cut the number of verifications of a fix pass (suspects set aside by the line of their new
finding, refusals remembered between passes, token proofs on the changed window) but each verification still
analyses the whole file. The targets of plan 37 that remain open are this plan's goal:

| Case                                       | 3.9.1 (develop, 2026-12-23) | Target           |
|--------------------------------------------|-----------------------------|------------------|
| redis `src/ziplist.c --fix` (100 KB)       | 50 s                        | under 15 s       |
| lua whole project `--fix` (40 C files)     | about 12 min                | bench budget     |
| kilo `--fix` (one 37 KB file)              | 10 s                        | under 5 s        |
| `--fix --unsafe-fixes`                     | -                           | at most 2 times the safe run |

In scope: the verification of one candidate content (`fixers/engine.py:_try`), its conflict resolution, its
analysis (lexer, parser, facts), its rule counts, its health and program proofs, and the rules of project scope
(`ScopedCounter`). Out of scope: the number of tries (plan 37 HARDEN-44), memory (plan 38: the reused parts MUST fit
its budget), the check without `--fix` (plan 26), the addon languages beyond the interface they need (section 9).

## 2. Measures

`cProfile` of `check src/ziplist.c --fix -p 1 --no-cache` on develop (2026-12-23, 88 s under the profiler, 50 s
without): 130 tries of `_try`, 0.68 s each under the profiler.

| Step of one try                                    | Share | Where                                                     |
|----------------------------------------------------|-------|-----------------------------------------------------------|
| Analysis of the candidate (`_single_file`)         | 42 %  | `build_project_context`: lexer 20 s, parser 14 s, facts 3 s |
| Conflict resolution of the batch                   | 28 %  | `conflicts.py:resolve_conflicts`, every fix against every accepted edit |
| Rule counts on the candidate (`_rule_counts`)      | 14 %  | `run_plan` of the whole plan on the whole file            |
| Health and program proofs (`_health`)              | 9 %   | `same_program`: two token streams of the whole file       |
| Rules of project scope (`ScopedCounter.compare`)   | 7 %   | the fixed file in a copy of the project                   |

Each try changes a few lines of a 2 500-line file: the batch of accepted fixes is the same from one try to the
next, only the suspects added on top of it change (`_one_each`, `_split`).

## 3. Conflict resolution once per batch

- FIXINC-01: `resolve_conflicts` MUST run in O(n log n) for n fixes: the accepted edits of each file are kept sorted
  by offset (`bisect`), and a candidate edit is compared with its neighbours only. Today it compares each fix with
  every accepted edit (6.6 million comparisons on ziplist).
- FIXINC-02: a try that adds fixes to a batch already resolved (`accepted + group`) MUST extend the resolution of the
  batch instead of resolving it again: `Resolution` gains `extend(fixes) -> Resolution`, which keeps the sorted edits
  and the applied text of the batch. Priority order is preserved: a fix of the group never displaces a fix of the
  batch, which is the order `priority` gives today when the batch was accepted first.

## 4. Analysis of the changed region

The candidate text equals the original outside one window (the lines between the first and the last edit, as
`verify.py:_changed_window` already computes for the token proofs).

- FIXINC-03, lexer: the tokens of the candidate MUST be the original tokens before the window, the tokens of the
  window lexed again, and the original tokens after it, relocated by the offset and line delta of the window. The
  window starts and ends at a clean lexer state (a line break that ends any directive, nothing left open), else the
  whole text is lexed (the rule of `_changed_window`).
- FIXINC-04, parser: the top-level items (`TRANSLATION_UNIT` children) that do not overlap the window MUST be reused,
  relocated; the items that overlap are parsed again from the tokens of the window, extended to the item boundaries.
  The reuse is refused (full parse) when the window changes the typedef names of the file
  (`collect_typedef_names`), a `#define`, an `#if` structure, or an `extern "C"` block boundary: they change how the
  other items parse.
- FIXINC-05, facts: the facts of the unit (`unit.py:_extract_facts`: functions, prototypes, variables, includes,
  macros) MUST be updated for the reused and re-parsed items only.
- FIXINC-06, relocation: `Token` and `Node` keep their absolute offsets and lines. The tokens and nodes after the
  window MUST be relocated copies (`dataclasses.replace` of `offset`, `line`, `end_line`, `index`, and of `column`
  and `end_column` on the last line of the window only), never mutated originals: the original analysis stays valid
  for the next try. A copy is O(n) per try but about ten times cheaper than lexing; positions relative to each
  top-level item would make untouched items free but change every reader of `Token.offset` and `Token.line` (rules,
  fixers, reports, addons), a risk the gain does not justify. The tokens before the window are shared, not copied.
- FIXINC-17, memory: a fix keeps the original analysis of its file and the analysis of one candidate at a time: the
  candidate of a try replaces the previous one, except the candidate of the accepted batch, kept as the base of the
  next tries (FIXINC-02). Under plan 38, the file being fixed keeps its full unit and the other files only their
  facts; the incremental analyses count against `[jccs] max_memory` like any unit, and a file whose two analyses do
  not fit falls back to the full verification of 3.9.1, which holds one analysis at a time.

## 5. Rule counts by locality

- FIXINC-07: every check MUST declare its locality, read from its primitive (`Primitive.locality`): `token` (its
  findings depend on one token and its neighbours on the same line), `line`, `item` (one top-level item: a function,
  a declaration), `file` (the whole file: headers, counts of functions, include order) or `project`. A primitive that
  declares nothing is `file`, so that an undeclared check always runs on the whole file. The rule files do not
  declare it: a custom rule built on a primitive inherits its locality, which a test proves (FIXINC-09), while a
  locality written by hand in a rule file could be wrong without any test to catch it. An addon primitive declares
  its own, under the same default.
- FIXINC-08: `_rule_counts` of a candidate MUST run the `token`, `line` and `item` checks on the changed items only,
  reuse the diagnostics of the original for the other items (relocated by the line delta), and run the `file` checks
  on the whole file. `_regression` then compares the same counts as today.
- FIXINC-09: the locality of each built-in primitive is set by a test that runs the check on a file, changes one
  item, and compares the incremental and the full diagnostics (section 7); a primitive whose test fails is `file`.

## 6. Proofs and project scope

- FIXINC-10: `same_program` and `_health` MUST compare the changed window only, as `stream_proof` does since 3.9.1,
  with the same clean-cut rule; a syntax region of the window is compared with the regions of the original window.
- FIXINC-11: `ScopedCounter.compare` MUST reuse the incremental unit of the candidate (FIXINC-03 to 05) for the fixed
  file, and run the rules of project scope only when the facts of the file changed (the digest of plan 26 SPEED-05
  already says which files are affected).

## 7. Verification oracle

- FIXINC-12: with `JCCS_FIX_VERIFY=1`, every incremental analysis and count MUST be checked against a full one, and a
  difference MUST raise `InternalError` naming the file, the window and the first differing token, node or
  diagnostic. The `FIXERS` test group sets it for every test (small files: the double cost is a few seconds), so
  `make tests` and the CI run it on every change; the fuzz (`make fuzz`) and the field gate (`make field`) set it
  too, by hand before a release (the corpus is not cloned in CI). A normal run never sets it.
- FIXINC-13: the output of `--fix` MUST be byte for byte the one of a full verification (the same files, applied and
  rejected fixes, reasons and reports); the bench digests of the fix workloads do not change when the plan ships.

## 8. Bench and gates

- FIXINC-14: the bench gains a fix workload on one large generated C file (2 500 lines, the fix mix of ziplist) and
  the whole lua project from the corpus clones (skipped when absent, like the corpus); their budgets are the targets
  of section 1.
- FIXINC-15: `scripts/field.py` reports the `--fix` time of each project, and fails past a per-project limit.

## 9. Addons

- FIXINC-16: the incremental path is C only at first. The addon languages keep the full verification; the language
  frontend (`sources/languages/`) gains an optional `incremental_unit(old, window, text)` hook that an addon may
  implement later, with the oracle of FIXINC-12 applying to it.

## 10. Delivery

- FIXINC-18: the plan ships in 3.12.0 (3.10.0 and 3.11.0 hold plan 34, format and language server), built in two
  steps, each a separate change that keeps the gates green. Step 1: sections 3
  and 6 with the oracle and the bench (FIXINC-01, 02, 10, 11 without the incremental unit, 12 to 15): no change to the
  analysis, a third of the time of a try. Step 2: sections 4 and 5 (FIXINC-03 to 09, 11 with the incremental unit,
  16, 17): the incremental analysis and counts, behind the oracle of step 1. Each step must keep the output of
  `--fix` identical (FIXINC-13).

## 11. Decisions

| ID          | Topic              | Decision                                                                   | Status   |
|-------------|--------------------|----------------------------------------------------------------------------|----------|
| `FIXINC-01` | Conflict sort      | `resolve_conflicts` in O(n log n) with sorted edits                        | accepted |
| `FIXINC-02` | Batch resolution   | `Resolution.extend` reuses the resolution of the accepted batch            | accepted |
| `FIXINC-03` | Lexer window       | Re-lex the changed window, reuse and relocate the other tokens             | accepted |
| `FIXINC-04` | Parser items       | Re-parse the top-level items of the window; full parse on typedef or directive change | accepted |
| `FIXINC-05` | Facts              | Update the facts of the changed items only                                 | accepted |
| `FIXINC-06` | Relocation         | Relocated copies of the tokens and nodes after the window; absolute positions kept | accepted |
| `FIXINC-07` | Check locality     | `Primitive.locality`: `token`, `line`, `item`, `file` or `project`; default `file`; not in rule files | accepted |
| `FIXINC-08` | Incremental counts | Local checks run on changed items; diagnostics of the others reused        | accepted |
| `FIXINC-09` | Locality tests     | A test per built-in primitive proves its locality                          | accepted |
| `FIXINC-10` | Window proofs      | `same_program` and `_health` compare the changed window only               | accepted |
| `FIXINC-11` | Project scope      | `ScopedCounter` reuses the incremental unit; project rules only on fact changes | accepted |
| `FIXINC-12` | Oracle             | `JCCS_FIX_VERIFY=1` checks every step against a full one; always on in FIXERS tests, by hand on fuzz and field | accepted |
| `FIXINC-13` | Same output        | `--fix` output identical to a full verification; fix digests unchanged     | accepted |
| `FIXINC-14` | Bench              | Large-file and whole-lua fix workloads with the targets of section 1       | accepted |
| `FIXINC-15` | Field gate         | `make field` reports and limits the fix time per project                   | accepted |
| `FIXINC-16` | Addons             | C first; optional `incremental_unit` frontend hook for addons              | accepted |
| `FIXINC-17` | Memory             | Original plus one candidate per file; full verification when they do not fit plan 38 | accepted |
| `FIXINC-18` | Delivery           | Two steps: conflicts, proofs, oracle, bench first; incremental analysis second | accepted |

## 12. Invariants and limits

INVARIANT: an incremental verification gives the same verdict, counts and reasons as a full one (FIXINC-12, 13).
INVARIANT: any doubt (no clean cut, a typedef, directive or `extern "C"` change, an undeclared locality) falls back
           to the full analysis of the file.
LIMIT:     a fix that touches every function (re-indentation of the whole file) gains nothing: its window is the file.
LIMIT:     the `file` checks still run on the whole file at each try.
TODO:      measure the share of `file` checks on ziplist and lua once FIXINC-07 is in place.

## 13. Open questions

None: the questions of the draft are decided in FIXINC-06, 07, 12, 17 and 18.
