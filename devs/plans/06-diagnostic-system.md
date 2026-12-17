# 06: Diagnostic system

Code:    sources/diagnostics/, sources/engine/outcome.py, sources/engine/runner.py:finish_diagnostics
Plans:   03-rule-system.md, 04-c-source-analysis.md, 05-configuration-system.md, 07-automatic-fixing.md,
         08-output-and-reporting.md, 13-insights.md, 18-addon-system.md, 20-language-frontends.md,
         21-extension-registries.md, 25-inline-suppression.md
Checked: 2026-12-17
Status:  partial
Version: 2.0.0 (fingerprint reuse: 2.2.0; inline suppression: 3.5.0)
Prefix:  DIAG-

The data model between rules and renderers: what a finding is, how it is located, identified, filtered, ordered,
counted and summarised, and how its fingerprint is reused across runs.

## 1. Purpose and scope

In scope: the `Diagnostic` and `Location` models, severities, codes and internal diagnostics, messages,
fingerprints and their reuse (baselines, `check --since-last`, history), suppression, ordering and limits, the run
summary model.

Out of scope: serialisation into formats (plan 08), rule metadata (plan 03), fix edits (plan 07), the global store
that keeps fingerprints between runs (plan 13).

## 2. The `Diagnostic` model

`sources/diagnostics/model.py:Diagnostic` is a frozen dataclass with `__slots__` (cheap to create in large numbers,
picklable for workers, plan 09).

| Field         | Type                | Notes                                                                                                          | State       |
|---------------|---------------------|----------------------------------------------------------------------------------------------------------------|-------------|
| `rule_id`     | str                 | `<category>/<name>`, or an internal `jccs/*` code; `<addon>:<category>/<name>` for addon rules (3.0.0, REG-02) | implemented |
| `check_id`    | str or None         | Check of the rule that produced it                                                                             | implemented |
| `code`        | str                 | Display code (`C-F4`); equals `rule_id` for `jccs/*`                                                           | implemented |
| `severity`    | `SeverityLevel`     | Effective severity after config (plan 03)                                                                      | implemented |
| `message`     | str                 | Rendered from the message template of the rule                                                                 | implemented |
| `location`    | `Location`          | Primary span                                                                                                   | implemented |
| `detection`   | `Detection`         | `automatic`, `heuristic` or `manual` (plan 03)                                                                 | implemented |
| `review`      | bool                | Item needing a human review; never counted unless heuristics count                                             | implemented |
| `data`        | mapping             | Structured payload, e.g. `{"actual": 25, "limit": 20}` (DIAG-09)                                               | implemented |
| `fix`         | `FixApplicability`  | `none`, `safe` or `unsafe`; edits are built on demand (plan 07)                                                | implemented |
| `fix_kind`    | str or None         | Fix primitive of the check (plan 07)                                                                           | implemented |
| `tags`        | tuple of str        | From rule metadata                                                                                             | implemented |
| `fingerprint` | str                 | Stable identity (section 6); `""` until the runner assigns it                                                  | implemented |
| `related`     | tuple of `Location` | Secondary spans (the opening brace of a block)                                                                 | proposed    |
| `suppressed`  | `Suppression`       | `inline` (plan 25, 3.5.0) or `baseline` (section 6.5): form, scope, directive, reason                          | partial     |
| `language`    | str or None         | Language of the file (`c`, `make`, an addon language); None for `other` files (3.0.0, DIAG-13)                 | accepted    |

The draft attached a `Fix` object to the diagnostic. The code keeps only the applicability and the kind; edits are
built on demand by `sources/fixers/engine.py:collect_fixes`, so diagnostics stay small and cacheable.

`sources/diagnostics/model.py:Location`: `path`, `line`, `column`, `end_line`, `end_column` (1-based, code points,
plan 04). `path` is relative to the project root with `/` separators (DIAG-07). A file outside the root is refused
with exit 4 (`sources/engine/api.py:_relative_file`); the draft fallback to a path relative to the working directory
is not built. The draft `byte_range` for fixers is not used: fixes work on character offsets (plan 07).

## 3. Severity

`info < minor < major < fatal` (`sources/constants.py:SEVERITY_RANK`, definitions in plan 03). Mapping used
by renderers:

| JCCS    | SARIF `level` | GitHub annotation | JUnit                                                 |
|---------|---------------|-------------------|-------------------------------------------------------|
| `info`  | `note`        | `notice`          | `failure` when counted, else the line in `system-out` |
| `minor` | `warning`     | `warning`         | `failure` when counted, else the line in `system-out` |
| `major` | `error`       | `error`           | `failure` when counted, else the line in `system-out` |
| `fatal` | `error`       | `error`           | `error` when counted, else the line in `system-out`   |
| review  | `none`        | `notice`          | the line in `system-out`                              |

Code: `sources/outputs/sarif/renderer.py:LEVEL_BY_SEVERITY`, `sources/outputs/github/renderer.py`,
`sources/outputs/junit/renderer.py:_case`.

Style score (DIAG-08): the draft required weights confirmed against the official Epitech grading and shipped as a
preset table, never hard-coded. 2.2.0 decides otherwise (plan 13, `jccs score`): fixed weights `10*fatal + 3*major +
1*minor` per thousand non-blank lines, not configurable, so that scores compare across projects. The score lives in
plan 13; the diagnostic model carries no score.

## 4. Codes and internal diagnostics

Rule findings carry the rule id as identity and the Epitech code as display code (DIAG-02). Findings about the
operation of JCCS use the reserved namespace `jccs/`, defined in code (`sources/constants.py`: `INTERNAL_ERROR_CODE`
to `TIMEOUT_CODE`), not in rule files:

| Code                       | Meaning                                                                                         | Severity | Counts toward exit 84        | State       |
|----------------------------|-------------------------------------------------------------------------------------------------|----------|------------------------------|-------------|
| `jccs/internal-error`      | A check or an analysis step crashed                                                             | `fatal`  | No: the run exits 1          | implemented |
| `jccs/analysis-error`      | A language frontend raised on a file (3.0.0, plan 20 §6.3); the file's other checks are skipped | `fatal`  | No: the run exits 1          | implemented |
| `jccs/syntax-error`        | File only partly parsed (error regions)                                                         | `info`   | By threshold                 | implemented |
| `jccs/encoding`            | File is not valid UTF-8                                                                         | `minor`  | By threshold                 | implemented |
| `jccs/file-skipped`        | File listed but not loaded (size cap)                                                           | `info`   | Never                        | implemented |
| `jccs/fix-rejected`        | Verification rejected a fix (plan 07)                                                           | `info`   | Never                        | implemented |
| `jccs/timeout`             | File not checked: the run reached its `--timeout` budget (3.6.0, IDEAS 1.2)                     | `info`   | Never: the run exits 5       | implemented |
| `jccs/rule-timeout`        | Rule exceeded its time budget on a file                                                         | `major`  | Yes                          | deferred    |
| `jccs/unreadable-file`     | Permission or I/O error on a file                                                               | `major`  | Exit 4 when nothing was read | proposed    |
| `jccs/unused-suppression`  | A selector of a JCCS directive matched no finding (plan 25 §9)                                  | `info`   | By threshold (configurable)  | implemented |
| `jccs/invalid-suppression` | Malformed directive, unknown or refused selector, unpaired block (plan 25 §9)                   | `minor`  | By threshold                 | implemented |
| `jccs/ignored-suppression` | A directive recognised but not honoured: policy `forbid`, blanket native form (plan 25)         | `info`   | Never                        | implemented |
| `jccs/truncated`           | Diagnostic cap reached (section 8)                                                              | `info`   | Never                        | proposed    |

- `NEVER_COUNTED_CODES` holds the codes that never count, whatever the threshold.
- `sources/engine/outcome.py` returns exit 1 as soon as one `jccs/internal-error` exists; it is never masked by
  `--exit-zero` or thresholds.
- `jccs/rule-timeout` stays deferred (plan 09): a per-rule budget needs an interruptible check. `--timeout` (3.6.0)
  is a whole-run budget; each file it leaves gets `jccs/timeout`.
- `jccs explain jccs/<code>` takes its text from a table in code (plan 15).
- 3.0.0 (DIAG-15): a `jccs/internal-error` raised by a primitive or fixer of an addon, and every
  `jccs/analysis-error`, names the addon and its version in the message (`jccs/analysis-error` also the language),
  followed by the `issues` URL of the addon manifest (`; report it at <url>`, plan 18 §9.3;
  `sources/engine/runner.py:_analysis_error`). `jccs/analysis-error` counts like `jccs/internal-error`: the run exits
  1, never masked.
- Errors of addons (exceptions, not diagnostics) reach the user as `jccs: error: [<addon>] <message>`
  (ADD-10); an unexpected exception in addon code outside a check is `jccs: internal error in addon jccs-<name>
  <version>: <type>: <message>` with the `issues` hint, exit 1.
- The `jccs/` namespace stays reserved to JCCS; addon error codes use `<addon>:<id>` (REG-02) and are never
  diagnostic codes.

## 5. Messages

- Messages MUST be declarative or imperative, specific, under about 100 characters, without a final full stop,
  in English.
- Messages SHOULD include the measured value and the limit: `function is 27 lines long (maximum 20)`.
- Rules write messages as templates in `[messages]` (plan 03); placeholders resolve from the location, the arguments
  and `data`.
- A message MUST make sense without its code and without the surrounding source.
- Review of the messages is part of the definition of done of a rule.

## 6. Fingerprints

### 6.1 Definition (DIAG-03)

```text
fingerprint = sha256( rule_id \0 path \0 normalized_line_text \0 occurrence_index )[:32 hex]
```

- `normalized_line_text`: the first line of the span, leading and trailing whitespace trimmed, internal whitespace
  collapsed to one space (`sources/diagnostics/fingerprint.py:normalize_line_text`). Since 3.5.0, a comment that
  holds a `jccs:` directive is removed first (`strip_directive_comments`, plan 25, SUP-18), so adding a trailing
  directive keeps the fingerprint.
- `occurrence_index`: rank of the diagnostic among identical `(rule_id, path, text)` triples, in final sorted order.
- Line numbers are excluded on purpose: a fingerprint survives edits elsewhere in the file.
- 3.0.0: addon rules use their qualified `rule_id`; vanilla rule ids stay bare, so vanilla fingerprints do not change
  (ADD-13). The language is not part of the fingerprint: the path already decides it.
- Code: `sources/diagnostics/fingerprint.py:compute_fingerprint`, `assign_fingerprints`, called by
  `sources/engine/runner.py:finish_diagnostics` after de-duplication and sorting, and by
  `sources/subcommands/check/fixing.py` for the diagnostics left after fixing.

### 6.2 Stability requirements

Every consumer in section 6.3 compares fingerprints across runs and across JCCS versions, so:

- The fingerprint MUST depend only on `rule_id`, the root-relative POSIX path, the normalised line text and the
  occurrence index. It MUST NOT depend on the line or column, the message, the severity, the `code`, the
  `check_id`, the configuration, the cache state, the order of workers or the JCCS version.
- The same source and the same active rules MUST give the same fingerprints with and without the cache, and with
  and without `--fix` (fingerprints after fixing are computed on the fixed text).
- Changing the formula, the normalisation, the truncation length (`FINGERPRINT_LENGTH`) or the rule id of a rule is a
  breaking change of the stored data: it MUST be listed in `CHANGELOG.md`, and plan 13 MUST treat older stored runs
  as incomparable (every finding new) rather than mismatch silently.
- Renaming a file changes every fingerprint of that file: the findings show as fixed under the old path and new
  under the new one.

### 6.3 Consumers

| Consumer                   | Stores                                                                                  | Plan | State       |
|----------------------------|-----------------------------------------------------------------------------------------|------|-------------|
| Baseline file              | `fingerprint`, `rule`, `path`, `line` (hint) per accepted finding                       | 06   | proposed    |
| `projects-3/<id>.json`     | `{fingerprint, rule_id, code, check, severity, path, line, counted, detection, review,` | 13   | implemented |
|                            | `fixable, language}` per diagnostic, `suppressed` when suppressed (plan 13 §4.4)        |      |             |
| `jccs stats`               | Reads `projects-3/<id>.json` of the last `full` run; never uses the fingerprints        | 13   | implemented |
| `check --since-last`       | Reads `projects-3/<id>.json` of the last `full` run (`sources/engine/api.py:SinceLast`) | 13   | implemented |
| History store              | Counts and the selection signature per run; no per-diagnostic fingerprint               | 13   | implemented |
| `watch` (New and Fixed)    | Fingerprints of the previous iteration, in memory (`sources/watch/session.py`)          | 14   | implemented |
| `ui` new-since-last toggle | Reads `projects-3/<id>.json` through `--since-last`                                     | 17   | implemented |

- `--since-last` keeps the diagnostics whose fingerprint is not in the reference run: "new"; "fixed" counts the
  reference fingerprints that no longer appear among the analysed files. With a partial run, "fixed" counts only
  fingerprints whose path is among the analysed files.
- Order of filtering: outcome, `--min-severity`, then `--since-last` (plan 08); the exit code is decided before and
  never depends on the reference run.
- With `--fix` (K26), the comparison uses the diagnostics left after the fixes.
- `projects-3/<id>.json` (`projects/` before 3.0.0) is rewritten only by recorded `full` runs, after baseline filtering
  (`sources/insights/snapshot.py:write_snapshot`); `code` is the rule code without check id, `check` the check id.

### 6.4 Privacy

Stored data MUST NOT contain source text: a fingerprint is a truncated hash of the normalised line, and only the
fields listed in section 6.3 are written. Messages, which may quote identifiers, are not stored either.

### 6.5 Baselines

Goal: a baseline of known violations survives unrelated edits (line numbers shift) yet never hides new violations.

```json
{
  "schema_version": 1,
  "generated_by": "jccs 2.0.0",
  "entries": [
    {"fingerprint": "9f2c...", "rule": "functions/number_of_lines", "path": "src/a.c", "line": 42}
  ]
}
```

- Entries MUST be sorted; the file is deterministic so review diffs are meaningful. `line` is a hint for humans.
- A diagnostic whose fingerprint is in the baseline is marked `suppressed = baseline` and excluded from counts; it
  still appears in reports that ask for suppressed items.
- Creation: `--baseline <path>` reads; a writer `--write-baseline <path>` is REQUIRED before the reader ships (plan
  02, section 9.2).
- Staleness: entries matching nothing are reported as a count (`baseline_stale`) so teams can lower the baseline; a
  `--prune-baseline` flag is a later candidate.
- The draft `preset` field is dropped: presets are copied into the project file (plan 05, CFG-07).

`--baseline` is refused today (`sources/constants.py:UNAVAILABLE_FLAGS`).

## 7. Suppression (DIAG-04, DIAG-05)

Superseded by 25-inline-suppression.md (shipped in 3.5.0): one JCCS directive form for every language
(`jccs: ignore[C-L3] -- <reason>`, verbs `ignore`, `ignore-next`, `ignore-begin`/`ignore-end`, `ignore-file`), tool
forms declared by addons, the `[suppressions]` section, the hygiene codes of section 4 and the reports. The draft
forms `jccs-disable-line`, `jccs-disable-next-line`, `jccs-disable`/`jccs-enable` and `jccs-disable-file` and the
draft keys of plan 05 §4.9 are not built.

Order of filtering (plan 25 §7.1): inline suppression after fingerprints, then baseline, then severity threshold
(plan 02, section 4.7). Parsed directives are cached with the file entry; the policy is applied after the cache.

## 8. Collection, ordering and limits

- Deterministic order (DIAG-06): `sources/diagnostics/model.py:Diagnostic.sort_key` sorts by `(path, line, column,
  rule_id, check_id, message)` after workers return, so output never depends on scheduling. The draft key also held
  `end_line` and `end_column`; the code uses `check_id` instead.
- De-duplication: identical `(rule_id, check_id, location, message)` collapse into one
  (`sources/engine/runner.py:finish_diagnostics`).
- Caps (proposed): `max_diagnostics_per_file` and `max_diagnostics_total` (defaults such as 1000 and 50000) stop
  flooding; a `jccs/truncated` diagnostic and a summary counter say so; summary counts MUST stay the true totals.
- Streaming collection (an incremental collector with `finalize()`) is proposed; `--parallel` (3.3.0, plan 26) ships
  without it.

## 9. Run summary model

The draft `RunResult` carried everything renderers need. The code splits it:

| Group                 | Contents                                                                                        | Code                                 | State       |
|-----------------------|-------------------------------------------------------------------------------------------------|--------------------------------------|-------------|
| Findings              | Diagnostics, files analysed, checks run, internal errors                                        | `sources/engine/runner.py:RunResult` | implemented |
| Outcome               | Exit code, counted findings, review items, reason (`3 findings >= minor ...`), limits verdict   | `sources/engine/outcome.py:Outcome`  | implemented |
| Report                | Root, config, plan, result, outcome, thresholds, fixes, hidden count, timings, cache statistics | `sources/engine/api.py:CheckReport`  | implemented |
| Fixed                 | Applied fixes per file (plan 07)                                                                | `sources/engine/api.py:FixRecord`    | implemented |
| Identity              | Tool version, root, config and rule-set hashes, sanitised arguments                             | plan 08                              | partial     |
| Errors                | Non-diagnostic errors (failed report write, unreadable baseline)                                | stderr and run log                   | partial     |
| Suppressed, truncated | Counts by suppression kind (plan 25 §8); truncated flag                                         | plan 08 (`summary.suppressed`)       | partial     |
| Since last            | `{reference_run, new, fixed}` (2.2.0)                                                           | `sources/engine/api.py:SinceLast`    | implemented |

Timings are omitted under `--ci` (plan 08).

Limits verdict (2.2.0, DIAG-12): when the project sets `[limits]` (plan 05 §4.6, CFG-20), the outcome carries a
`LimitsVerdict`: grader name, counted findings and tolerated count per limited severity, the severities over their
limit. Counting reuses `counts_toward_failure` with threshold `info`, so the exclusions of `fail_on` apply and every
severity counts. A rejected verdict makes the outcome `84` whatever `fail_on` and `max_errors`; the reason gains
`; <name> limits exceeded (fatal 0/0, major 5/0, minor 12/3)` or `... respected (...)`.

## 10. Risks

| Risk                                                       | Mitigation                                                                |
|------------------------------------------------------------|---------------------------------------------------------------------------|
| Fingerprint collisions or false matches hide real findings | Occurrence index; property tests; stale-entry reporting                   |
| Fingerprint formula changes break stored runs              | Section 6.2: breaking change, older runs treated as incomparable          |
| Inline suppression abused in the school context            | `epitech` preset `forbid`; `fatal` never suppressible; counts shown       |
| Large diagnostic volumes cost memory                       | Slots, caps, streaming collection                                         |
| Cache holds stale diagnostics                              | Cache key holds the engine fingerprint and the plan signature (plan 09)   |

## 11. Decisions

| ID        | Topic               | Decision                                                                                                                                | Status              |
|-----------|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------|---------------------|
| `DIAG-01` | Model shape         | Frozen dataclass with slots; applicability and kind instead of a `Fix` object                                                           | implemented         |
| `DIAG-02` | Diagnostic code     | Rule id as identity, Epitech code for display; reserved `jccs/*` namespace                                                              | implemented         |
| `DIAG-03` | Fingerprint         | Content-based, line-independent, 32 hex characters (section 6.1)                                                                        | implemented         |
| `DIAG-04` | Inline suppression  | Comments; off by default. Superseded by plan 25 (SUP-01 to SUP-11, SUP-19 to SUP-21)                                                    | superseded (SUP-01) |
| `DIAG-05` | Unused suppressions | Reported as `jccs/unused-suppression`. Superseded by plan 25 (SUP-12)                                                                   | superseded (SUP-12) |
| `DIAG-06` | Ordering and caps   | Sorted and de-duplicated (built); caps with true totals (not built)                                                                     | partial             |
| `DIAG-07` | Paths in reports    | Root-relative POSIX; files outside the root refused                                                                                     | implemented         |
| `DIAG-08` | Style score         | Preset weights after confirmation; superseded by the fixed formula of plan 13                                                           | superseded (INS-11) |
| `DIAG-09` | Structured data     | `data` payload                                                                                                                          | implemented         |
| `DIAG-10` | Fingerprint reuse   | `--since-last`, `projects-3/<id>.json`, `watch` and `ui` compare fingerprints                                                           | implemented         |
| `DIAG-11` | Stored data         | Fingerprints, ids, codes, severities, paths, lines only; never source text                                                              | implemented         |
| `DIAG-12` | Limits verdict      | Per-severity counts against `[limits]` in the outcome; rejected exits `84`                                                              | implemented         |
| `DIAG-13` | Language field      | `Diagnostic.language` (3.0.0); serialised by every format with a language field (plan 08)                                               | partial             |
| `DIAG-14` | Analysis errors     | `jccs/analysis-error` for a frontend crash on a file; exit 1 like an internal error (LANG-01)                                           | implemented         |
| `DIAG-15` | Addon attribution   | Internal and analysis errors of addon code name the addon, its version and its `issues` URL; addon errors prefixed `[<addon>]` (ADD-10) | partial             |

## 12. Invariants and limits

INVARIANT: diagnostics are sorted and de-duplicated, then fingerprinted (`sources/engine/runner.py:finish_diagnostics`).
INVARIANT: a fingerprint ignores line, column and message (`sources/diagnostics/fingerprint.py:compute_fingerprint`).
INVARIANT: one `jccs/internal-error` or `jccs/analysis-error` makes the run exit 1 (`sources/constants.py:CRASH_CODES`,
           `sources/engine/outcome.py`; DIAG-14).
INVARIANT: `jccs/file-skipped`, `jccs/fix-rejected`, `jccs/ignored-suppression` and `jccs/timeout` never count
           (`sources/constants.py:NEVER_COUNTED_CODES`).
INVARIANT: a change of the fingerprint formula fails a pinned vector
           (`JT_APPLICATION_JCCS_Formats:JT_formats_fingerprint_single_pass`).
INVARIANT: stored run data never contains source text or messages (DIAG-11, plan 13).
INVARIANT: the limits verdict counts with `counts_toward_failure` at threshold `info` and ignores `max_errors`
(`sources/engine/outcome.py:judge_limits`, `JT_ENGINE_JCCS_Project:JT_check_project_limits`).
LIMIT:     a renamed file or an edited offending line gives new fingerprints: the finding shows as fixed and new.
LIMIT:     two identical offending lines swap identity when one above them is removed (occurrence index).
LIMIT:     no `related` spans, no caps; `suppressed` is only ever `inline` (no baseline).
TODO:      baseline reader and `--write-baseline` (plan 02, section 9.2); `--baseline` is in `UNAVAILABLE_FLAGS`.
TODO:      caps `max_diagnostics_per_file`, `max_diagnostics_total` and `jccs/truncated` with true totals (DIAG-06).
TODO:      `Diagnostic.language`; reports derive the language from the rule or the file
           (`sources/outputs/report.py:ReportView.language_of`) (DIAG-13).
TODO:      `jccs: error: [<addon>] <message>` prefix of errors raised by addon code (DIAG-15, ADD-10).
TODO:      freeze the JSON names of `Diagnostic`, `Location` and the summary with plan 08.

## 13. Open questions

1. Should baselined findings count toward `--max-errors`? Assumed no.
2. Should `jccs/syntax-error` rise above `info` for files that parse so badly that every syntax rule is skipped?
3. Are `related` locations needed in the first release that has suppression, or only when a rule needs them?
4. Should the fingerprint include `check_id`, so that two checks of one rule on one line stay apart? It would change
   every stored fingerprint (section 6.2).
