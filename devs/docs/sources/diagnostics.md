# diagnostics

Code:    sources/diagnostics/
Plans:   devs/plans/06-diagnostic-system.md
Checked: 2026-12-12

The diagnostic model shared by the engine, the fixers and every output format, and the fingerprints that identify
a finding across edits.

## 1. Responsibility

`sources/diagnostics/` defines what a finding is (`Diagnostic`, `Location`), the order of severities, the internal
`jccs/*` codes, and how a stable fingerprint is computed.

- It MUST depend only on `sources/enums.py` and the standard library.
- It holds data and pure functions; it never reads files or prints.

Consumers: `sources/engine/runner.py` (creates diagnostics, assigns fingerprints), `sources/engine/outcome.py`
(counts them), `sources/engine/examples.py`, `sources/fixers/`, `sources/outputs/` (every renderer),
`sources/subcommands/check/fixing.py`.

## 2. Files

| File             | Holds                                                                                     |
|------------------|-------------------------------------------------------------------------------------------|
| `model.py`       | `Location`, `Diagnostic`, `SEVERITY_RANK`, internal codes, `NEVER_COUNTED_CODES`          |
| `fingerprint.py` | `normalize_line_text`, `compute_fingerprint`, `assign_fingerprints`, `FINGERPRINT_LENGTH` |

## 3. Model

`model.py:Location`: relative POSIX path, 1-based line and column (code points), optional end line and end column.
The end column is the column just after the span (exclusive), as in SARIF.

`model.py:Diagnostic` (frozen):

| Field                 | Meaning                                                                                           |
|-----------------------|---------------------------------------------------------------------------------------------------|
| `rule_id`             | Qualified rule ID (`jccs:epitech/<category>/<name>`, `project:...`), or a `jccs/*` code           |
| `check_id`            | Check of the rule that produced it, or `None`                                                     |
| `code`                | Display code (`C-L3`); `display_code` adds `:<check>`                                             |
| `severity`            | Effective `SeverityLevel`                                                                         |
| `message`, `location` | Rendered message and primary span                                                                 |
| `detection`, `review` | `automatic`/`heuristic`/`manual`; `review` marks items that need a human                          |
| `data`                | Read-only payload (`value`, `limit`, ...) for JSON and SARIF                                      |
| `fix`, `fix_kind`     | Fix applicability of the check and its fixer name (`sources/fixers/names.py:VANILLA_FIXER_NAMES`) |
| `tags`                | Tags of the rule                                                                                  |
| `fingerprint`         | Stable identity; `""` until assigned; excluded from equality                                      |

- `Diagnostic.sort_key` is the deterministic order of every report: path, line, column, rule, check, message.
- `Diagnostic.is_manual` is true for manual checks, which never count toward failure.
- `SEVERITY_RANK` orders `info < minor < major < fatal`.

Internal codes:

| Constant              | Code                  | Emitted by                                                                  |
|-----------------------|-----------------------|-----------------------------------------------------------------------------|
| `INTERNAL_ERROR_CODE` | `jccs/internal-error` | `sources/engine/runner.py` when a check crashes (exit `1`)                  |
| `ANALYSIS_ERROR_CODE` | `jccs/analysis-error` | `sources/engine/runner.py`, once per file whose frontend raised (exit `1`)  |
| `SYNTAX_ERROR_CODE`   | `jccs/syntax-error`   | `sources/engine/runner.py`, once per partially parsed file                  |
| `ENCODING_CODE`       | `jccs/encoding`       | `sources/engine/runner.py`, for invalid UTF-8                               |
| `FILE_SKIPPED_CODE`   | `jccs/file-skipped`   | `sources/engine/runner.py`, for files not loaded                            |
| `FIX_REJECTED_CODE`   | `jccs/fix-rejected`   | `sources/subcommands/check/fixing.py:_rejected`                             |

`NEVER_COUNTED_CODES` (`file-skipped`, `fix-rejected`) are excluded from the failure count whatever the threshold
(`sources/engine/outcome.py:counts_toward_failure`). `CRASH_CODES` (`internal-error`, `analysis-error`) make the run
exit `1` and keep its results out of the cache.

## 4. Fingerprints

`fingerprint.py:compute_fingerprint` hashes `rule_id`, path, the normalised text of the first line of the span and an
occurrence index, separated by NUL, with SHA-256 truncated to 32 hexadecimal characters (plan 06, DIAG-03).

- `normalize_line_text` trims the line and collapses inner whitespace.
- The occurrence index counts identical (rule, path, text) triples in report order, so two identical findings on
  identical lines get different fingerprints.
- Line numbers are not part of the hash: inserting lines above a finding keeps its fingerprint.

`fingerprint.py:assign_fingerprints` takes the diagnostics in their final sorted order and a `line_text(path, line)`
callback, and returns copies with `fingerprint` set, in one pass: each copy is built once, and each (path, line) text
is read and normalised once.

## 5. Data flow

```text
rules/primitives (Finding) -> engine/runner.py:_to_diagnostic -> Diagnostic
  -> engine/runner.py:run_plan              sort (Diagnostic.sort_key), de-duplicate
  -> fingerprint.py:assign_fingerprints     fingerprint set
  -> engine/outcome.py:describe_outcome     counted / exit code
  -> outputs/*                              text, JSON (fingerprint key), SARIF (partialFingerprints), ...
```

## 6. Extension points

- New internal code: a constant in `model.py`, its emitter, and, if it must never fail a run, an entry in
  `NEVER_COUNTED_CODES`. SARIF needs a description in `sources/outputs/sarif/renderer.py:INTERNAL_RULES`.
- New diagnostic field: add it with a default to `Diagnostic` (keeps every constructor valid), then to the JSON
  renderer and `sources/outputs/json/report.schema.json`.

## 7. Invariants and limits

INVARIANT: fingerprints are assigned after sorting; the occurrence index depends on report order
(`sources/engine/runner.py:run_plan`).
INVARIANT: `fingerprint` does not take part in `Diagnostic` equality, so de-duplication ignores it.
LIMIT:     the fingerprint changes when the offending line text changes, even by a fix of another rule on that line.
LIMIT:     `Diagnostic` has no `related` spans and no suppression state; JSON writes `suppressed: null`.
TODO:      plan 06 describes `fix` as a `Fix` object with edits; the model keeps applicability and `fix_kind`, and the
fix engine builds edits on demand (`sources/fixers/engine.py:collect_fixes`).
TODO:      inline suppressions and baselines (plan 06 §6) are not implemented.
