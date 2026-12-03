# 11 — Testing and Quality Assurance

|                     |                                                                                          |
|---------------------|------------------------------------------------------------------------------------------|
| **Status**          | Draft v0.1 — proposal for review                                                         |
| **Date**            | 2026-11-30                                                                               |
| **Depends on**      | all previous plans (it tests their contracts)                                            |
| **Feeds**           | 12                                                                                       |
| **Decision prefix** | `QA-`                                                                                    |
| **Start early**     | The golden-file and fixture infrastructure should exist before the first rule is written |

> **Implementation note (2026-12-03).** The suite uses JarTest (`tests/`, see `devs/docs/tests.md`), not pytest or
> unittest; tree-sitter is not used (plan 04 note), so its fuzzing and version-matrix rows do not apply.

## 1. Purpose and scope

Roadmap definition: *define unit, integration, regression, performance and compatibility testing.*

JCCS is a tool whose output people **trust to gate merges and grades**. False negatives hide problems, false positives erode trust, and non-determinism breaks CI. The test strategy therefore concentrates on: rule correctness on real C, contract stability (CLI, schemas, exit codes), determinism, robustness against hostile input, and safe fixing.

## 2. Test pyramid and layout

```
tests/
  unit/            pure logic: lexer, ini, config merge, args, fingerprints, suppression, edits
  rules/           data-driven rule tests (fixtures with expectation markers)
  integration/     pipeline + renderers on fixture projects, golden outputs
  end_to_end/      CLI as a subprocess: flags, exit codes, stdout/stderr contract
  fixtures/        C sources, projects, configs, baselines (+ licences)
  perf/            benchmark harness hooks (see plan 09)
  parity/          differential tests against the official checker (nightly)
sources/selftest/  packaged subset executed by `jccs test` (see section 8)
```

| Level                | Scope                                                 | Speed target       |
|----------------------|-------------------------------------------------------|--------------------|
| Unit                 | one module, no I/O (fakes via `Services`, plan 01)    | whole suite < 30 s |
| Rule                 | one rule on annotated fixtures                        | with unit          |
| Integration          | engine + config + rules + renderers on small projects | < 2 min            |
| End-to-end           | real process, real files                              | < 3 min            |
| Parity / perf / fuzz | scheduled, not per commit                             | nightly            |

## 3. Unit tests

Priority modules and what must be pinned down:

| Module             | Key tests                                                                                                                                     |
|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| `analysis/lexer`   | Losslessness (concatenated tokens == source), never raises, line splices, unterminated strings/comments, EOL variants, BOM, multibyte columns |
| `configs/ini`      | Dialect violations, `file:line` provenance, byte-exact round trip, single-line edits, append (`key+`) semantics                               |
| `configs/resolver` | Precedence matrix, list merge, `extends` cycles and depth, unknown keys                                                                       |
| `rules` loader     | Metadata validation, argument coercion/ranges, selector resolution, aliases                                                                   |
| `diagnostics`      | Ordering, de-duplication, caps, fingerprints (test vectors), suppression grammar, baseline matching                                           |
| `fixers`           | Overlap resolution, edit application, whitespace-only invariant, journal and rollback                                                         |
| `engine/outcome`   | Threshold/budget/`--exit-zero` truth table (plan 02 section 4.3)                                                                              |
| `cli`              | Every conflict row K1-K15, env mapping, "did you mean", help golden output                                                                    |

## 4. Rule tests (QA-02)

Rules are tested by **annotated fixtures**, in the spirit of compiler UI tests: the expected diagnostics are written next to the code.

```c
int f(int a,int b)   //~ formatting/space-after-comma
{
    return a+b;      //~ formatting/operator-spacing
}
//~^ is not used here; `//~^` refers to the previous line when the marker cannot share the line
```

| Marker                 | Meaning                                                               |
|------------------------|-----------------------------------------------------------------------|
| `//~ <rule-id>`        | A diagnostic of that rule is expected on this line                    |
| `//~^ <rule-id>`       | ...on the previous line                                               |
| `//~ <rule-id> @<col>` | ...at that column                                                     |
| (no marker)            | No diagnostic expected on the line (any extra finding fails the test) |

- One directory per rule: `tests/fixtures/rules/<category>/<rule>/{pass,fail}/*.c`; `pass` files carry no markers.
- `[example:*]` sections inside rule `.ini` files (plan 03) are executed by the same runner, so documentation cannot rot.
- A **meta-test** fails the build if any rule lacks at least one passing and one failing fixture, or its metadata is incomplete.
- Severity, message text and `data` payload are asserted on a golden basis, not by markers alone.

## 5. Integration and end-to-end tests

**Integration** (in-process, fixtures under `tests/fixtures/projects/`): discovery with include/exclude and git lists, config discovery and `extends`, cache hit/miss correctness, baseline and suppression flow, fix pipeline, every renderer against golden files (plan 08).

**End-to-end** (subprocess `python -m jccs ...`): table-driven cases `(args, files, env) -> (exit code, stdout, stderr)`.

| Suite       | Examples                                                                         |
|-------------|----------------------------------------------------------------------------------|
| Exit codes  | One case per code in plan 02 section 8                                           |
| Conflicts   | One case per K1-K15 row, asserting exit 2 and message                            |
| Streams     | `check --format json` prints **only** JSON on stdout; warnings only on stderr    |
| Determinism | `--ci` run twice, and with `--parallel 1` vs `4`, produce byte-identical reports |
| Environment | `NO_COLOR`, `FORCE_COLOR`, `CI`, `GITHUB_ACTIONS` behaviours                     |
| Git         | `--changed-only` with renames, shallow clone, detached HEAD, `:staged`           |
| Fix         | `--fix`, `--fix --diff`, rollback, interrupted write                             |
| Update      | Offline behaviour, unsupported install method (mocked network)                   |

Golden files are updated with an explicit script (`scripts/update_golden.py` / `pytest --update-golden`) and **every golden diff is reviewed in the pull request** (QA-03).

## 6. Regression testing

- **Bug policy:** every bug fix adds a failing-first fixture or test.
- **Corpus snapshots:** run JCCS on pinned real-world C projects (fetched by script; not committed) and snapshot diagnostic **counts per rule per project**. A rule behaviour change must update the snapshot deliberately, which makes behavioural drift visible in review.
- **False-positive review:** each new or changed rule is run on the clean and real-world corpora; findings are triaged before merge (feeds the rule definition of done, plan 03).
- **Schema compatibility:** previously released golden reports must still validate against the current schema for the same `schema_version`.

## 7. Property-based, fuzz and differential testing

| Technique                            | Targets                                                        | Properties                                                                                                                                              |
|--------------------------------------|----------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| Property-based (`hypothesis`, QA-07) | Lexer, INI, edits, fingerprints, column mapping                | Losslessness; no exceptions on arbitrary text/bytes; INI round trip; fix idempotence; edit application inverse; fingerprint stability under line shifts |
| Fuzzing (optional, nightly)          | Lexer, tree-sitter integration, suppression and config parsers | No crash, no hang beyond budget, bounded memory                                                                                                         |
| Differential (QA-06)                 | JCCS vs the official Epitech checker (plan 10, S4)             | Per-rule agreement, false positive/negative lists; parity percentage tracked over time; **never gating**, informs the coverage matrix                   |
| Metamorphic                          | Fixers, formatters                                             | Applying `safe` fixes never changes the non-whitespace token stream; running twice changes nothing                                                      |

## 8. Self-test shipped with the program (`jccs test`)

`tests/` lives outside the installed wheel, so `jccs test` cannot depend on it. Proposal (plan 01 amendment 10): a packaged `sources/selftest/` containing

- the `[example:*]` checks from rule definitions,
- a small curated set of golden fixtures (lexer, config, one project run),
- an environment check (tree-sitter available, encoding round trips).

| Aspect | Decision                                                                                                                                                                                                                                           |
|--------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Runner | Standard-library `unittest` machinery so no dev dependencies are required (QA-01); JUnit XML via a tiny in-house writer; the legacy custom runner (`tests.JT_main.JTT`, run with `n=2`) is retired unless it is wanted as an independent framework |
| Flags  | `--filter` (glob on test ids), `--list`, `--seed` (shuffle order reproducibly), `--timeout` (per test), `-f` text/json/junit, `-o` file (plan 02)                                                                                                  |
| Exit   | 0 pass, 84 failures, 4 environment problem                                                                                                                                                                                                         |
| Scope  | Fast (< 10 s); proves *the installed tool works*, not full development coverage                                                                                                                                                                    |

The full suite (pytest, development only) remains the source of truth for CI of the repository itself.

> **Implemented (2026-12-02).** `jccs test` runs two suites with IDs `selftest/...` and `jartest/...`:
> - `selftest/` (`sources/selftest/cases.py`, shipped): environment checks (Python, pinned dependencies, built-in rules), every `[example:*]` of every rule (findings and fixes), and golden runs (lossless lexer, config template, sample project findings and exit code, every report format with the JSON report validated against the shipped schema, fix round trip).
> - `jartest/`: the development JarTest suite of `tests/` (the source of truth for the repository CI, instead of pytest), run when this installation has `tests/` and `jarbin-toolkit-jartest`; otherwise it is skipped with a notice (exit 4 when `--filter` targets it).
>
> Both run through one JCCS runner built on the JarTest objects (no output parsing): `--filter` is a glob on IDs or a group prefix (`jartest/CLI`), `--seed` shuffles reproducibly, `--timeout` is enforced per test with `SIGALRM` (POSIX only, exit 2 elsewhere), output is captured per test, `-f text|json|junit`, `-o` file. `--list` conflicts with `--seed` and `--timeout`, and cannot be JUnit. Exit 0 pass, 84 any failure or error, 2 empty selection.

## 9. Performance tests

Owned by plan 09; integrated here as CI jobs: benchmark harness on fixed corpora with trend recording, startup import-time budget test, peak-memory check. Initially warn-only at ±15%, gating after baselines stabilise.

## 10. Compatibility matrix (QA-05)

| Dimension       | Values                                                                                       |
|-----------------|----------------------------------------------------------------------------------------------|
| Python          | All supported non-EOL versions, from the minimum in plan 01 up to the latest                 |
| OS              | Linux x86_64 (required), Linux arm64, macOS arm64; Windows only if supported by plan 01      |
| Install method  | wheel via pip/pipx, editable dev install, Docker image, standalone build (if any)            |
| Locale/encoding | UTF-8 and `C`/POSIX locale; piped vs tty stdout                                              |
| Git             | Minimum supported 2.x, newest stable; shallow and full clones                                |
| Line endings    | Fixtures checked out with LF and CRLF (`autocrlf`)                                           |
| Dependencies    | Lowest and latest allowed versions of tree-sitter and in-house libraries (resolution matrix) |
| Terminals       | tty, dumb, CI log                                                                            |

PR runs: latest and oldest Python on Linux. Nightly/release: the full matrix.

## 11. Quality gates (QA-04)

| Gate                        | Tool                                                                        | Threshold                                                                                                                                                 |
|-----------------------------|-----------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| Lint/format                 | `ruff`                                                                      | clean                                                                                                                                                     |
| Types                       | `mypy --strict` on `sources/`                                               | clean                                                                                                                                                     |
| Architecture                | `import-linter` contracts (plan 01)                                         | clean                                                                                                                                                     |
| Coverage                    | `coverage.py`                                                               | >= 90% lines and >= 80% branches on `analysis`, `configs`, `diagnostics`, `fixers`, `engine`; >= 85% overall; every rule fixture-covered by the meta-test |
| Generated docs              | regenerate `resources/flags.md`, `resources/rules.md`, schemas, completions | no diff                                                                                                                                                   |
| Help                        | golden `--help` output                                                      | no unreviewed diff                                                                                                                                        |
| Security                    | `bandit`, `pip-audit`                                                       | no high findings                                                                                                                                          |
| Licences                    | licence checker over dependencies                                           | allowed list                                                                                                                                              |
| Mutation testing (optional) | `mutmut` on `diagnostics`, `fixers`, `engine/outcome`                       | tracked, not gating                                                                                                                                       |

## 12. Test data and hygiene

- Fixtures are small, named by behaviour, and licence-clean; real-world corpora are downloaded by pinned commit via script and cached outside the repository.
- No sleeps; time and randomness are injected; temporary directories via fixtures; tests run in parallel safely.
- Flaky tests are quarantined within one week or deleted.
- Fixtures for hostile inputs (huge lines, deep nesting) are generated programmatically rather than committed.

## 13. Pipeline stages

| Stage   | Trigger      | Contents                                                                                                          | Budget      |
|---------|--------------|-------------------------------------------------------------------------------------------------------------------|-------------|
| Fast    | every push   | lint, types, import contracts, unit, rule tests                                                                   | < 5 min     |
| PR      | pull request | Fast + integration + e2e on oldest/latest Python, generated-docs diff, coverage                                   | < 10 min    |
| Nightly | schedule     | full matrix, corpus regression, parity, fuzz, benchmarks                                                          | < 60 min    |
| Release | tag          | full matrix, build artifacts, install-from-wheel smoke tests, Docker image test, `jccs test` on installed package | see plan 12 |

## 14. Definition of done

- **Feature:** behaviour documented; tests at the right level; spec table (plans 02/08) updated; golden files reviewed; no gate regression.
- **Rule:** plan 03 section 13 plus fixtures with markers, corpus snapshot update, performance measured.
- **Fix:** idempotence and token-stream invariant tests; journal/rollback test.
- **Bug fix:** regression test first.

## 15. Decisions register

| ID    | Decision                | Options                                                                 | Recommendation                                            | Status   |
|-------|-------------------------|-------------------------------------------------------------------------|-----------------------------------------------------------|----------|
| QA-01 | Test runners            | one runner / pytest for development + `unittest` for packaged self-test | pytest (dev) + stdlib `unittest` (shipped)                | Proposed |
| QA-02 | Rule fixtures           | Sidecar expectation files / inline markers                              | Inline `//~` markers, plus golden assertions for messages | Proposed |
| QA-03 | Golden files            | Ad hoc / scripted update with reviewed diffs                            | Scripted update, reviewed in PRs                          | Proposed |
| QA-04 | Gates                   | Minimal / defined thresholds                                            | Section 11                                                | Proposed |
| QA-05 | Supported matrix        | Linux only / wider                                                      | Section 10; Windows pending plan 01                       | Proposed |
| QA-06 | Official-checker parity | None / nightly differential                                             | Nightly, non-gating                                       | Proposed |
| QA-07 | Property-based testing  | None / `hypothesis` on core invariants                                  | `hypothesis` (dev dependency)                             | Proposed |

## 16. Risks

| Risk                                   | Mitigation                                                                               |
|----------------------------------------|------------------------------------------------------------------------------------------|
| Golden files rubber-stamped            | Required review, small focused fixtures                                                  |
| Flaky filesystem/git/parallel tests    | Injected seams, deterministic ordering, quarantine policy                                |
| Corpus licence or availability issues  | Download scripts with pinned commits; keep only licence-clean fixtures in the repository |
| Parity job unstable (network, Docker)  | Non-gating, cached image, clear failure labelling                                        |
| Self-test diverges from real behaviour | Shares `[example:*]` fixtures and the same runner core as the full suite                 |

## 17. Planning tasks and exit criteria

- [ ] Define the marker grammar precisely and build the rule-test runner first.
- [ ] Choose corpora and write the fetch scripts.
- [ ] Specify the self-test package contents and runner interface.
- [ ] Draft CI pipeline files for the four stages.
- [ ] Define coverage and mutation targets per package.
- [ ] Write the golden-file update and review workflow.

**Exit criteria:** runner and fixtures infrastructure specified; CI stages and gates agreed; every plan's testable contract mapped to a suite.

## 18. Open questions

1. Is the old custom runner (`JTT`) worth keeping as part of the Jarbin toolkit story, or retire it for stdlib `unittest`?
2. How much real-world corpus can be redistributed vs fetched?
3. Should gating on benchmark regressions start at 1.0 or earlier?
