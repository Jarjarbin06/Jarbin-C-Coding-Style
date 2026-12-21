# 31: Fix quality and reach

Code:    scripts/bench.py, scripts/fuzz_fixers.py, tests/bench/, tests/JT/FIXERS/fuzz_cases/, Makefile,
         sources/fixers/session.py, sources/ui/backend/fixes.py, sources/ui/tabs/fixes/,
         addons/jccs-python/jccs_python/fixers/
Plans:   07-automatic-fixing.md, 23-python-addon.md, 26-check-speed.md, 28-fix-coverage.md, 30-fix-speed.md,
         ui/04-check-findings-fixes.md
Checked: 2026-12-21
Status:  done
Version: 3.7.0
Prefix:  FIXQ-

The four ideas of `devs/IDEAS.md` that complete the fix release 3.7.0: a benchmark harness with a committed
baseline (8.1), a fuzzer of the fixers (5.3), the unsafe fixes in the fix review of `jccs ui` (3.3), and the
callers of a renamed Python parameter rewritten in the other files (1.7).

## 1. Purpose and scope

In scope: what plan 30 left without a guard (speed and correctness of the fix engine), and two gaps of the fixes
users see. Out of scope: `jccs format` (IDEAS 5.1), the pool in `jccs ui`, the deferred proofs of the renames.

## 2. Benchmark harness (FIXQ-01, IDEAS 8.1)

- `scripts/bench.py` runs fixed workloads generated in a temporary directory: C (`bench_fix.generate_project`),
  Python, C++ and TypeScript (generators of the script; a workload of a missing addon is skipped). Each workload is a
  cold check or a `fix_project` run (safe, or `--unsafe-fixes`), run `--repeat` times (3); the median is kept.
- `tests/bench/baseline.json` (forced into git) keeps per workload the median, the digest (`bench_check.py`
  diagnostics digest, `bench_fix.py` outcome digest) and the counts. A workload MUST fail when its digest differs (the
  report or the fixes changed) or when its median is above the baseline times `--tolerance` (1.3).
- `make bench` compares, `make bench-update` writes the baseline. Times depend on the machine: the baseline is written
  on the machine that compares; the digests do not depend on it.

## 3. Fuzzer of the fixers (FIXQ-02, IDEAS 5.3)

- `scripts/fuzz_fixers.py` takes the bad examples of every rule with a fix (built-in rules and the rules of the
  installed official addons), applies seeded mutations (spaces and tabs, blank lines, trailing spaces, comments
  between tokens, brace placement for the C family), and runs `fix_project` on each variant, safe then
  `--unsafe-fixes`, with the plan of the rule alone and with the whole default ruleset of the language.
- Each variant MUST pass: no crash; a fixpoint; a second run on the fixed contents changes nothing (idempotence);
  with safe fixes only, `Verifier.same_program` holds between the variant and its fixed contents; no rule has more
  findings after the fix than before, except the findings a fix of the run can clear (`_unfixable` rule).
- A failing variant is saved under `tests/JT/FIXERS/fuzz_cases/<rule>-<seed>/` (its files and `case.json`: rule,
  ruleset, mode, seed, the check that failed); `JT_FIXERS_JCCS_Fuzz` replays every saved case with the same checks,
  so a fixed bug stays fixed. `make fuzz` runs the fuzzer (`--seed`, `--variants`, `--only`).

## 4. Unsafe fixes in the fix review of `jccs ui` (FIXQ-03, IDEAS 3.3)

- Fixes > Session gets an "Include unsafe fixes" check box, off at each start and at each project change (as "Keep a
  journal", never persisted). Turning it on rebuilds the session with `FixOptions(applicability={SAFE, UNSAFE})`.
- Every unsafe item is marked `unsafe` in the list and starts skipped: `FixDecisions.decision_for(fix, key)` gives an
  unsafe fix without an explicit decision `SKIPPED`, so `a` (file) and `A` (all) never accept an unsafe fix; `y` on
  the item does. `accept_everything` is false while an unsafe item is not explicitly accepted, so the write path
  always asks.
- The write path (`apply_body`, `run_fixes(..., ask=, unsafe=)`) gets the same switch as the build, so the written
  files equal the diff of the review. The equivalent command line of the session gets `--unsafe-fixes`. The overview
  `f` (fix all safe), the file preview and `D` stay safe.
- The control registry moves `check --unsafe-fixes` from console-only to `fixes.session.unsafe`.

## 5. Callers of a renamed Python parameter (FIXQ-04, IDEAS 1.7)

- PYPEP8-N803 (`python:rename_local`) on a parameter of a public module-level function is refused today, even
  without callers. It MUST rename the parameter and the keyword arguments of the calls that resolve to that function
  in every file of the project: `from m import f; f(old=...)`, `import m; m.f(old=...)`, aliases and re-exports
  (`symbols._exporters`, `_import_bindings`, `_module_uses`).
- The resolution happens in the fixer (`symbols.plan_argument_rename`), never in `link`, and needs no new project
  fact: every importer of the exporting modules (`SymbolIndex.importers`) is read, since a call with `**` or the
  function used as a value must be seen even in a file that never writes `old=`.
- Refused: a method or a decorated function; the function, or a module attribute that reaches it, referenced other
  than called (an alias, `partial`, a callback) in any file; a call of it with `**expr`; a star import of its module;
  `old` or the function name in a string of a touched file; `new` already a parameter. Since the function is only
  called by its names, the `old=` of a call of another callable is left alone (that callable's own rename handles it).
- Proof: the file of the diagnostic keeps `project_alpha_proof`; a caller gets the keyword proof (the syntax tree with
  each renamed keyword mapped back equals the tree before, and the keyword count is unchanged).

## 6. Order of work

| Step | Work                                      | State |
|------|-------------------------------------------|-------|
| 1    | FIXQ-01 benchmark harness                 | done  |
| 2    | FIXQ-02 fuzzer and saved cases            | done  |
| 3    | FIXQ-03 unsafe fixes in `jccs ui`         | done  |
| 4    | FIXQ-04 callers of a Python parameter     | done  |
| 5    | Baseline written after step 4; docs       | done  |

The first fuzz runs (seeds 1, 100 and 5000; 473 rules, about 50000 variant runs) found five bugs, each fixed and saved
as a case of `tests/JT/FIXERS/fuzz_cases/`:

| Case                                                           | Bug                                                                                 | Fix                                                                  |
|----------------------------------------------------------------|-------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| `python:pep8/indentation/closing_bracket`                      | `E127` reported on a comment line only; moving it left the next lines over-indented | `_continuation_edits` moves the lines aligned on the comment too     |
| `python:google/docstrings/section_format`                      | Every misindented section of a docstring conflicted: one fix per pass               | `DocstringSectionIndent` moves every misindented section at once     |
| `typescript:google/source_file_structure/order`                | A chain of 5 passes reached its fixpoint but was reported unconverged               | `fix_project` collects once more at the pass limit                   |
| `jccs:epitech/.../curly_brackets`, `line_break_at_end_of_file` | `C-L4` copied a tab into the lines it adds under a spaces ruleset                   | `PlaceBraces` refuses an owner indented with a tab                   |
| (FIXQ-04 tests)                                                | `symbols._exporters` looped on `import pkg.m` in a module of `pkg`                  | `_module_aliases` does not extend a path reached by the same binding |

## 7. Decisions

| ID        | Topic        | Decision                                                                                           | Status      |
|-----------|--------------|----------------------------------------------------------------------------------------------------|-------------|
| `FIXQ-01` | Benchmarks   | Generated workloads, median of 3, committed digests and medians, tolerance 1.3, `make bench`       | implemented |
| `FIXQ-02` | Fuzzer       | Seeded mutations of the rule examples; five checks; failing variants saved and replayed by JarTest | implemented |
| `FIXQ-03` | UI unsafe    | Check box off by default; unsafe items skipped until accepted one by one; same switch when written | implemented |
| `FIXQ-04` | Python calls | N803 renames the keyword arguments of resolved calls in every file; refusals of section 5          | implemented |

## 8. Invariants and limits

INVARIANT: a benchmark workload fails on a changed digest whatever its time (`scripts/bench.py:compare`).
INVARIANT: an unsafe fix of the review is written only when it was accepted on its own (`FixDecisions.decision_for`).
LIMIT:     the benchmark medians are those of one machine; another machine writes its own baseline first.
LIMIT:     the fuzzer mutates layout and comments only, never tokens: it tests the fixers, not the parsers.
LIMIT:     a parameter rename is refused in a caller that already uses the new name as an identifier
           (`project_alpha_proof`), even when the name is unrelated (a local variable).

## 9. Open questions

None.
