# diagnostics

Code:    sources/diagnostics/
Plans:   devs/plans/06-diagnostic-system.md, devs/plans/25-inline-suppression.md, devs/plans/32-team-adoption.md,
         devs/plans/36-speed-and-review.md, devs/plans/37-hardening.md
Checked: 2026-12-23

The diagnostic model shared by the engine, the fixers and every output format, the fingerprints that identify a
finding across edits, and the inline suppression directives (plan 25).

## 1. Responsibility

`sources/diagnostics/` defines what a finding is (`Diagnostic`, `Location`, `Suppression`), the order of severities,
the internal `jccs/*` codes, how a stable fingerprint is computed, and how the `jccs:` directives of a file are read
and applied.

- `model.py`, `fingerprint.py` and `directives.py` MUST depend only on `sources/enums.py`, `sources/analysis/source.py`
  and the standard library; they hold data and pure functions.
- `suppression.py` applies the directives to a run: it reads the project context (units, language registry), the
  constants and `ProjectConfigError`. It never prints and never reads files itself.

Consumers: `sources/engine/runner.py` (creates diagnostics, assigns fingerprints), `sources/engine/outcome.py`
(counts them), `sources/engine/examples.py`, `sources/fixers/`, `sources/outputs/` (every renderer),
`sources/subcommands/check/fixing.py`.

## 2. Files

| File             | Holds                                                                                                                   |
|------------------|-------------------------------------------------------------------------------------------------------------------------|
| `model.py`       | `Location`, `Diagnostic`, `Suppression`                                                                                 |
| `fingerprint.py` | `normalize_line_text`, `strip_directive_comments`, `compute_fingerprint`, `assign_fingerprints`, `file_level`           |
| `directives.py`  | `read_directives`, `read_native_comment`, `has_candidate`, `is_directive_comment`, `Directive`, `Selector`, ...         |
| `suppression.py` | `build_context`, `SuppressionContext`, `file_directives`, `apply_suppressions`, the unused-directive edits              |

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
| `suppressed`          | `Suppression` (kind, form, scope, line, column, reason) when a directive suppresses it, else None |

- `Diagnostic.sort_key` is the deterministic order of every report: path, line, column, rule, check, message.
- `Diagnostic.is_manual` is true for manual checks, which never count toward failure.
- `SEVERITY_RANK` orders `info < minor < major < fatal`.

Internal codes:

| Constant                   | Code                       | Emitted by                                                                           |
|----------------------------|----------------------------|--------------------------------------------------------------------------------------|
| `INTERNAL_ERROR_CODE`      | `jccs/internal-error`      | `sources/engine/runner.py` when a check crashes (exit `1`)                           |
| `ANALYSIS_ERROR_CODE`      | `jccs/analysis-error`      | `sources/engine/runner.py`, once per file whose frontend raised (exit `1`)           |
| `SYNTAX_ERROR_CODE`        | `jccs/syntax-error`        | `sources/engine/runner.py`, once per partially parsed file                           |
| `ENCODING_CODE`            | `jccs/encoding`            | `sources/engine/runner.py`, for invalid UTF-8                                        |
| `FILE_SKIPPED_CODE`        | `jccs/file-skipped`        | `sources/engine/runner.py`, for files not loaded                                     |
| `FIX_REJECTED_CODE`        | `jccs/fix-rejected`        | `sources/subcommands/check/fixing.py:_rejected`                                      |
| `TIMEOUT_CODE`             | `jccs/timeout`             | `sources/engine/budget.py:RunBudget.diagnostics`, per file a cut run left (exit `5`) |
| `INVALID_SUPPRESSION_CODE` | `jccs/invalid-suppression` | `suppression.py:apply_suppressions`, `minor`                                         |
| `UNUSED_SUPPRESSION_CODE`  | `jccs/unused-suppression`  | `suppression.py:apply_suppressions`, `[suppressions] unused`                         |
| `IGNORED_SUPPRESSION_CODE` | `jccs/ignored-suppression` | `suppression.py:apply_suppressions`, `info`                                          |

`NEVER_COUNTED_CODES` (`file-skipped`, `fix-rejected`, `ignored-suppression`, `timeout`) are excluded from the failure
count whatever the threshold (`sources/engine/outcome.py:counts_toward_failure`). `CRASH_CODES` (`internal-error`,
`analysis-error`) make the run exit `1` and keep its results out of the cache.

## 4. Fingerprints

`fingerprint.py:compute_fingerprint` hashes `rule_id`, path, the normalised text of the first line of the span and an
occurrence index, separated by NUL, with SHA-256 truncated to 32 hexadecimal characters (plan 06, DIAG-03).

- `normalize_line_text` trims the line and collapses inner whitespace.
- The occurrence index counts identical (rule, path, text) triples in report order, so two identical findings on
  identical lines get different fingerprints.
- Line numbers are not part of the hash: inserting lines above a finding keeps its fingerprint.
- `strip_directive_comments` removes the comments that hold a `jccs:` directive from the line before it is
  normalised (plan 25, SUP-18), so adding a trailing directive keeps the fingerprint. Native comments (`# noqa`) are
  not removed.
- A file-level diagnostic (`file_level`: line 1, column 1, no `end_line` nor `end_column`; `C-O3`, `C-G1`, file counts
  and names) hashes the constant `FILE_LEVEL_TEXT` (`<file>`) instead of the text of line 1 (plan 37, HARDEN-19), so
  it is matched by rule and file (and occurrence) in baselines, `--since` and the history: a comment added at the top
  of the file keeps its fingerprint (`JT_hardening_file_level_fingerprints`).

`fingerprint.py:assign_fingerprints` takes the diagnostics in their final sorted order and a `line_text(path, line)`
callback, and returns copies with `fingerprint` set, in one pass: each copy is built once, and each (path, line) text
is read and normalised once. The copies come from `Diagnostic.with_fingerprint`, which copies the fields
(`DIAGNOSTIC_SLOTS`) without `__post_init__`: the message and data of a diagnostic are already printable, and the
escaping walk of the data cost about 4 s on 134 000 findings (plan 36, POLISH-02).

## 5. Inline suppression

`directives.py:is_directive_comment(text)` tells whether a comment token holds a JCCS directive: its body, without
`/*`, `//` or `#` and the leading `*`, `!` and blanks, matches `DIRECTIVE_CLAIM` (plan 37, HARDEN-16). The comment
rules skip such comments (`rules.md` §5); native forms (`NOLINT`, `noqa`) are not directive comments for this test.

Directives are applied once per run, in `engine/runner.py:finish_diagnostics`, when the plan carries a
`SuppressionContext` (`ActivePlan.suppressions`, built by `engine/api.py:prepare_run` with `build_context`). A plan
built by hand (rule examples, `jccs test`) has none, so its runs honour no directive.

They are read earlier, while the analysis of each file is still in memory: `engine/runner.py:check_file` calls
`suppression.py:remember_directives(project, path)` before it releases the file when `FileLoop.directives` is set
(the loop gives the file diagnostics and the plan honours directives). `file_directives` keeps what it reads in
`ProjectContext._memo` under `DIRECTIVES_MEMO_KEY` and returns it on the next call, so `apply_suppressions` never
analyses a file again for its comments. A pool worker sends the directives of its batch back in
`BatchResult.directives`, and `run_pool` keeps them in the parent with `remember_directives(project, path, found)`.
Before 3.9.0 the finishing analysed again every file whose text holds a candidate, about 9 s on the JCCS repository
(plan 36, POLISH-02).

| Step     | Where                                        | Does                                                                                                                           |
|----------|----------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| Pre-scan | `directives.py:has_candidate`                | A file without a directive start (`DIRECTIVE_CANDIDATE`) nor a native marker is skipped                                        |
| Comments | `suppression.py:file_directives`             | Tokens of kind `comment` (`vocabulary.token_kinds_of`), else text lines with the markers of `LanguageRegistry.comment_markers` |
| Parse    | `directives.py:read_directives`              | Segments, grammar, selectors, scopes, block pairing, native forms                                                              |
| Resolve  | `suppression.py:_resolve`, `_resolve_native` | Selectors to rule IDs of the file's language (`SuppressionContext.names`)                                                      |
| Apply    | `suppression.py:apply_suppressions`          | Marks `Diagnostic.suppressed` (narrowest scope wins), adds hygiene codes                                                       |
| Split    | `engine/runner.py:RunResult.split`           | `RunResult.diagnostics` without the suppressed ones, `RunResult.suppressed`                                                    |

- The policy (`[suppressions] policy`), the honoured tools (`native`) and the unused severity come from
  `configs/project.py:SuppressionSettings`; `[rule:<id>] suppressible = false`, a `fatal` severity and the rule file
  key make `RuleTarget.suppressible` false.
- Native forms come from `jccs_api.NativeSuppression` declared by addons (`LanguageOrigin.native_suppressions`);
  their names go through the form's `names` table, then the codes and aliases of the language; unknown names are
  skipped. They are never reported unused.
- Native names are split with the form's `separator`, a regular expression (`_native_selectors`). On a line of a
  multi-line block comment (`_Segment.block_lines`), a form is also searched in the line joined with the next lines of
  the comment by one space (`_locator`), when the line holds a marker; the joined match is kept when its `names` group
  goes past the first line (`_wrapped`), each selector keeps its own line and column, and the lines it reads are not
  read again. A wrapped next-line form covers the line after the comment.
- `read_native_comment(comment, forms, own_line)` runs the same matching on one comment alone, for the example cases
  of `jccs addons --test` (`devs/docs/sources/addons.md` §3.7).
- An unused selector gets the edits of the unused-directive fixer in its `data["edits"]` (`_removal_edits`), on the
  first unused selector of each directive, with `fix = unsafe` and `fix_kind = remove_unused_suppression`.

## 6. Data flow

```text
rules/primitives (Finding) -> engine/runner.py:_to_diagnostic -> Diagnostic
  -> engine/runner.py:finish_diagnostics    de-duplicate, apply_suppressions, sort (Diagnostic.sort_key)
  -> fingerprint.py:assign_fingerprints     fingerprint set
  -> engine/runner.py:RunResult.split       suppressed diagnostics apart
  -> engine/outcome.py:describe_outcome     counted / exit code (suppressed never counted)
  -> outputs/*                              text, JSON (fingerprint key), SARIF (partialFingerprints, suppressions), ...
```

## 7. Extension points

- New internal code: a constant in `model.py`, its emitter, and, if it must never fail a run, an entry in
  `NEVER_COUNTED_CODES`. SARIF needs a description in `sources/outputs/sarif/renderer.py:INTERNAL_RULES`.
- New diagnostic field: add it with a default to `Diagnostic` (keeps every constructor valid), then to the JSON
  renderer and `sources/outputs/json/report.schema.json`.

## 8. Invariants and limits

INVARIANT: fingerprints are assigned after sorting; the occurrence index depends on report order
(`sources/engine/runner.py:run_plan`).
INVARIANT: `fingerprint` does not take part in `Diagnostic` equality, so de-duplication ignores it.
LIMIT:     the fingerprint changes when the offending line text changes, even by a fix of another rule on that line.
LIMIT:     a finding of line 1 that is not about the whole file but has no span (a check anchored at 1:1) is matched by
           rule and file too (`fingerprint.py:file_level`).
LIMIT:     `Diagnostic` has no `related` spans.
INVARIANT: text in a string or code token is never read as a directive
(`tests/JT/ANALYSIS/JT_ANALYSIS_JCCS_Directives.py`).
INVARIANT: a malformed directive suppresses nothing (`JT_ANALYSIS_JCCS_Directives`, `JT_ENGINE_JCCS_Suppressions`).
INVARIANT: `jccs/*` diagnostics and findings of `fatal` or non-suppressible rules are never suppressed
(`tests/JT/ENGINE/JT_ENGINE_JCCS_Suppressions.py`).
INVARIANT: a suppressed diagnostic never counts (`engine/outcome.py:counts_toward_failure`) and is never fixed
(`tests/JT/FIXERS/JT_FIXERS_JCCS_Suppressions.py`).
LIMIT:     the text fallback (Make, text-only addon languages) can read a directive inside a quoted value after a
space.
LIMIT:     adding a native comment (`# noqa`) changes the fingerprint of the line.
INVARIANT: the message and the data of a `Diagnostic` hold no lone surrogate: `Diagnostic.__post_init__` writes the
bytes of a non-UTF-8 file (`surrogateescape`) as `\xNN` (`printable_text`, `constants.py:ESCAPED_BYTE_PATTERN`), so
outputs, the cache and the history can encode them (`JT_diagnostic_printable_text`, `JT_check_non_utf8_file`).
LIMIT:     a path that is not UTF-8 keeps its surrogates: the process streams escape them
(`services.py:Services.from_process`), the JSON and SQLite writers do not.
LIMIT:     a name list wrapped over several line comments (`//` on each line) is read on its first line only: each line
comment is its own comment.
LIMIT:     without the cache, a file whose text may hold a directive is analysed twice: once by the checks, once for
its comments (its unit is dropped after its file). A cached run reads them from the cache (`engine.md` §3.9).
TODO:      plan 06 describes `fix` as a `Fix` object with edits; the model keeps applicability and `fix_kind`, and the
fix engine builds edits on demand (`sources/fixers/engine.py:collect_fixes`).
LIMIT:     baselines are not suppressions: `sources/insights/baseline.py:apply_baseline` removes the known findings
           from the report (`insights.md` §6.8), and the `Suppression` kind `baseline` of `model.py` stays unused.
