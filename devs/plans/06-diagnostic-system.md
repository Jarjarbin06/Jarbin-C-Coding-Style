# 06 — Diagnostic System

|                     |                                      |
|---------------------|--------------------------------------|
| **Status**          | Draft v0.1 — proposal for review     |
| **Date**            | 2026-11-30                           |
| **Depends on**      | 03 Rule system, 04 C source analysis |
| **Feeds**           | 07, 08, 09, 10, 11                   |
| **Decision prefix** | `DIAG-`                              |

> **Implementation note (2026-12-03).** `Diagnostic` (`sources/diagnostics/model.py`) keeps the fix applicability and
> `fix_kind` instead of a `Fix` object (edits are built on demand by `sources/fixers/engine.py:collect_fixes`), and has
> no `related` spans and no suppression state yet; inline suppressions and baselines are not implemented.
> Fingerprints (DIAG-03) are implemented. See `devs/docs/sources/diagnostics.md`.

## 1. Purpose and scope

Roadmap definition: *define findings, source locations, messages, severity, codes, suppression and reporting.*

The diagnostic system is the **data model and post-processing** between rules and renderers: what a finding is, how it is located, identified, filtered (suppression, baseline), ordered, counted and summarised. Serialization into formats belongs to plan 08.

## 2. The `Diagnostic` model

Frozen dataclass with `__slots__` (cheap to create by the million, safe to pickle across workers, plan 09).

| Field         | Type                   | Notes                                                                                     |
|---------------|------------------------|-------------------------------------------------------------------------------------------|
| `rule_id`     | str                    | `category/name` or an internal `jccs/*` code; **this is the diagnostic code** (DIAG-02)   |
| `severity`    | `Severity`             | Effective severity after config (plan 03)                                                 |
| `message`     | str                    | Rendered from the rule's message template                                                 |
| `location`    | `Location`             | Primary span                                                                              |
| `related`     | tuple[`Location`, ...] | Optional secondary spans (e.g. the opening brace)                                         |
| `data`        | mapping                | Structured payload, e.g. `{"actual": 25, "limit": 20}` (DIAG-09) for JSON/SARIF consumers |
| `fix`         | `Fix \| None`          | Edits and applicability (plan 07)                                                         |
| `fingerprint` | str                    | Stable identity for baselines (section 6)                                                 |
| `suppressed`  | `SuppressionState`     | `none`, `inline`, `baseline`, with reason text when given                                 |
| `tags`        | tuple[str, ...]        | From rule metadata                                                                        |

`Location`: `path` (relative to the analysis root, POSIX separators — DIAG-07), `line`, `column`, `end_line`, `end_column` (1-based, code points; plan 04) and an optional `byte_range` for fixers. For files outside the root (e.g. `--stdin-filelist`), the path is relative to the working directory, or absolute when no relative form exists.

## 3. Severity

`info < minor < major < fatal` (definitions in plan 03). Severity mapping used by renderers:

| JCCS  | SARIF `level` | GitHub annotation | JUnit                                                       |
|-------|---------------|-------------------|-------------------------------------------------------------|
| info  | `note`        | `notice`          | `failure` only if counted, otherwise recorded as system-out |
| minor | `warning`     | `warning`         | `failure`                                                   |
| major | `error`       | `error`           | `failure`                                                   |
| fatal | `error`       | `error`           | `error`                                                     |

**Optional style score (DIAG-08).** Epitech grading is understood to weight findings (major heavier than minor, info free); a derived `summary.score` could help students. Weights must be **confirmed against the official specification** before implementation and shipped as a preset-defined table, never hard-coded.

## 4. Codes and internal diagnostics

Rule findings use the rule ID as code. Findings about JCCS's own operation use the reserved namespace `jccs/`:

| Code                       | Meaning                                            | Default severity | Counts toward exit 84?              |
|----------------------------|----------------------------------------------------|------------------|-------------------------------------|
| `jccs/internal-error`      | A rule or analysis step crashed                    | fatal            | No — run exits **1** (never masked) |
| `jccs/rule-timeout`        | Rule exceeded its time budget on a file            | major            | Yes                                 |
| `jccs/syntax-error`        | File only partially parsed (error regions)         | info             | By threshold                        |
| `jccs/encoding`            | Invalid UTF-8 / BOM / mixed EOL notes              | minor            | By threshold                        |
| `jccs/unreadable-file`     | Permission or I/O error on a file                  | major            | Run exits 4 if no result at all     |
| `jccs/file-skipped`        | Oversize, binary, generated                        | info             | No                                  |
| `jccs/unused-suppression`  | A suppression comment matched nothing              | minor            | By threshold                        |
| `jccs/invalid-suppression` | Malformed or unknown rule in a suppression comment | minor            | By threshold                        |

Internal codes are documented in `resources/rules.md` like rules, but live in code, not `.ini`.

## 5. Messages

- Imperative or declarative, specific, under ~100 characters, no trailing period, English only in v1.
- Include the measured value and the limit when relevant: `function is 27 lines long (maximum 20)`.
- Rules author messages as templates in `[messages]` (plan 03); placeholders resolve from location, arguments and `data`.
- A message must make sense without its code and without surrounding source.
- Style review of messages is part of the rule definition of done.

## 6. Fingerprints and baselines

**Goal:** a baseline of known violations must survive unrelated edits (line numbers shift) yet not hide new violations.

**Fingerprint (DIAG-03):** `sha256( rule_id \0 normalized_path \0 normalized_line_text \0 occurrence_index )`, truncated to 32 hex characters, where `normalized_line_text` is the offending line with leading/trailing whitespace trimmed and internal whitespace collapsed, and `occurrence_index` counts identical `(rule, path, text)` triples in file order. Line numbers are excluded on purpose. Multi-line spans use the first line.

**Baseline file** (`.jccs/baseline.json`):

```json
{
  "schema_version": 1,
  "generated_by": "jccs 1.0.0",
  "preset": "epitech",
  "entries": [
    {"fingerprint": "9f2c...", "rule": "functions/max-lines", "path": "src/a.c", "line": 42}
  ]
}
```

- Entries are sorted; the file is deterministic so diffs in review are meaningful. `line` is a hint for humans only.
- A diagnostic whose fingerprint is in the baseline is marked `suppressed = baseline` and excluded from counts; it still appears in reports when `--report` asks for suppressed items.
- **Creation:** the inventory has `--baseline <path>` (read) but no writer. Candidate `--write-baseline <path>` is **required** (plan 02, section 9.2).
- **Staleness:** baseline entries that no longer match anything are reported as a count (`baseline_stale`) so teams can ratchet the baseline down; an optional `--prune-baseline` is a later candidate.

## 7. Suppression

**Inline syntax (DIAG-04)**, in line or block comments:

```c
foo(a,b); // jccs-disable-line formatting/space-after-comma -- legacy macro style
// jccs-disable-next-line functions/max-lines, functions/max-args -- generated glue
/* jccs-disable naming/snake-case */
...
/* jccs-enable naming/snake-case */
// jccs-disable-file headers/include-guard -- vendored header
```

| Aspect              | Rule                                                                                                                                                                                                           |
|---------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Targets             | Rule IDs, aliases, `category/*`; comma-separated                                                                                                                                                               |
| Reason              | After `--`; mandatory when config `require_suppression_reason = true`                                                                                                                                          |
| Scope               | `-line`, `-next-line`, block `disable`/`enable` pairs (unterminated = until end of file, reported), `-file`                                                                                                    |
| `fatal`             | Never inline-suppressible; the attempt yields `jccs/invalid-suppression`                                                                                                                                       |
| Project-scope rules | Not suppressible inline (no meaningful location); use config exclusion                                                                                                                                         |
| **Policy**          | The `epitech` preset sets `allow_inline_suppression = false`: the official grader has no such escape hatch, and students could otherwise silence findings the grader will still count. Other presets enable it |
| Unused              | `report_unused_suppressions` yields `jccs/unused-suppression`                                                                                                                                                  |

Order of filtering: inline suppression (before caching, it depends only on file content) -> baseline -> severity threshold (plan 02 section 4.3).

## 8. Collection, ordering and limits

- **Deterministic order (DIAG-06):** sort by `(path, line, column, end_line, end_column, rule_id, message)`; the sort happens after workers return, so output is independent of scheduling.
- **De-duplication:** identical `(rule_id, location, message)` collapse into one.
- **Caps:** `max_diagnostics_per_file` and `max_diagnostics_total` (config; defaults generous, e.g. 1,000 / 50,000) prevent flooding; when hit, a `jccs/truncated` info diagnostic and a summary counter say so. Counts in the summary always reflect the **true** totals, not the truncated list.
- Collector API accepts diagnostics incrementally (streaming from workers) and exposes `finalize() -> RunResult`.

## 9. Run summary model

`RunResult` carries everything renderers need:

| Group    | Contents                                                                                                |
|----------|---------------------------------------------------------------------------------------------------------|
| Identity | tool name/version, root, config hash, preset, rule-set hash, arguments (sanitised)                      |
| Files    | scanned / skipped / failed / cache-hit counts, per-file status                                          |
| Findings | totals by severity, by rule, by category; suppressed (inline/baseline); fixed (plan 07); truncated flag |
| Outcome  | exit code, reason string (e.g. `3 findings >= minor exceeded max_errors 0`)                             |
| Timing   | durations by phase and per rule (omitted under `--ci`, plan 08)                                         |
| Errors   | non-diagnostic errors (unreadable baseline, failed report write)                                        |

## 10. Decisions register

| ID      | Decision            | Options                                   | Recommendation                                     | Status   |
|---------|---------------------|-------------------------------------------|----------------------------------------------------|----------|
| DIAG-01 | Model shape         | Free-form dict / frozen dataclass         | Frozen dataclass with slots (section 2)            | Proposed |
| DIAG-02 | Diagnostic code     | Separate numeric codes / rule ID          | Rule ID; reserved `jccs/*` namespace for internals | Proposed |
| DIAG-03 | Fingerprint         | Line-based / content-based                | Content-based, line-independent (section 6)        | Proposed |
| DIAG-04 | Inline suppression  | None / comments                           | Comments; disabled by default in `epitech` preset  | Proposed |
| DIAG-05 | Unused suppressions | Ignore / report                           | Report (`jccs/unused-suppression`)                 | Proposed |
| DIAG-06 | Ordering and caps   | Arrival order / sorted + deduped + capped | Sorted, deduped, capped; true totals preserved     | Proposed |
| DIAG-07 | Paths in reports    | Absolute / root-relative POSIX            | Root-relative POSIX                                | Proposed |
| DIAG-08 | Style score         | None / derived from preset weights        | Optional, only after weights are confirmed         | Proposed |
| DIAG-09 | Structured data     | Message only / `data` payload             | `data` payload                                     | Proposed |

## 11. Risks

| Risk                                                         | Mitigation                                                       |
|--------------------------------------------------------------|------------------------------------------------------------------|
| Fingerprint collisions or false matches hide real violations | Include occurrence index; property tests; stale-entry reporting  |
| Inline suppression abused in the school context              | Preset policy; `fatal` unsuppressible; visible counts in summary |
| Large diagnostic volumes cost memory                         | Slots, caps, streaming collection                                |
| Cache holds stale diagnostics                                | Cache key includes rule-set and config hashes (plan 09)          |

## 12. Planning tasks and exit criteria

- [ ] Freeze `Diagnostic`, `Location`, `Severity`, `RunResult` field lists and their JSON names (feeds plan 08 schema).
- [ ] Specify the suppression comment grammar precisely (tokenization inside comments, escaping, unknown targets).
- [ ] Write the fingerprint normalization spec with test vectors.
- [ ] Define default caps and the truncation behaviour.
- [ ] Confirm Epitech severity weights if the style score is wanted.
- [ ] Specify `--write-baseline` behaviour (merge vs overwrite, preset recorded).

**Exit criteria:** model and codes table frozen; golden test vectors for fingerprints and suppression parsing exist; plan 08 can derive its schema from this model.

## 13. Open questions

1. Should baselined findings count toward `--max-errors`? (Assumed no.)
2. Should `jccs/syntax-error` be raised above `info` for files that parse badly enough to skip every syntax rule?
3. Do we want `related` locations in v1, or add them when the first rule needs them?
