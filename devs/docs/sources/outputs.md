# outputs

Code:    sources/outputs/
Plans:   devs/plans/08-output-and-reporting.md, devs/plans/06-diagnostic-system.md, devs/plans/09-performance.md,
         devs/plans/15-explanations.md, devs/plans/05-configuration-system.md, devs/plans/13-insights.md,
         devs/plans/22-rulesets.md, devs/plans/18-addon-system.md, devs/plans/25-inline-suppression.md,
         devs/plans/32-team-adoption.md, devs/plans/36-speed-and-review.md, devs/plans/37-hardening.md,
         devs/plans/38-memory.md
Checked: 2026-12-23

Rendering of a check report into text, JSON, JUnit, SARIF, GitHub annotations, HTML, Code Climate, Checkstyle, JSON
Lines, Markdown and review suggestions.

## 1. Responsibility

`sources/outputs/` turns a `CheckReport` into a string. Renderers are pure: no I/O, no clock, no environment. The
only writer is `report.py:write_atomically`. Deciding where a report goes (stdout, `--output`, `--report`) and
writing GitHub job files is done by `sources/subcommands/check/handler.py`; GitHub job files are written by
`sources/integrations/ci/github.py`.

Renderers receive the report after `sources/engine/api.py:hide_below`: diagnostics below `--min-severity` are
already removed, and `CheckReport.min_severity` and `CheckReport.hidden` say what was removed. No renderer filters by
severity itself.

Renderers never load rule files: under `check --explain` the handler builds the short explanations and passes them
in the view (section 4.1).

`terminal/layout.py` holds terminal helpers shared by subcommands that print tables and charts (`history`, `stats`):
`text_table`, `terminal_width`, `ascii_only`. They are not renderers of a check report; `terminal_width` reads
`COLUMNS` from `Services.env` and the terminal size.

Dependency rules (plan 01): outputs MAY import `diagnostics`, `utils`, `errors` and `sources/explain/model.py`; they
MUST NOT import `engine` or `rules`. See section 9 for the current exceptions.

## 2. Files

| File                       | Holds                                                                                                                  |
|----------------------------|------------------------------------------------------------------------------------------------------------------------|
| `report.py`                | `ReportView` (shared read-only view), `SEVERITY_ORDER`, `write_atomically`, `write_atomically_stream`, `new_file_mode` |
| `registry.py`              | `RENDERERS`, `render_report`, `STREAMERS`, `stream_report`, `RenderOptions`, `ReportTarget`, `parse_report_target`     |
| `stream.py`                | `stream_document`, `collect`, `STREAM_MARKER`, `JSON_INDENT`: streamed JSON documents (plan 38)                        |
| `terminal/renderer.py`     | `render_text`, `TextOptions`, console levels `LEVEL_*`, `suppression_line`                                             |
| `terminal/renderer.py`     | `baseline_line`, `changed_lines_line` (plan 32 summary lines)                                                          |
| `terminal/style.py`        | `Style`: adapter over `jarbin_toolkit_console` for colours and text styles                                             |
| `terminal/progress.py`     | `ProgressLine`, `render_bar`: progress line of `check` and `--fix` on stderr                                           |
| `terminal/layout.py`       | `text_table`, `terminal_width`, `ascii_only` (shared by `history` and `stats`)                                         |
| `json/renderer.py`         | `render_json`, `write_json`, `json_document`, `diagnostic_object`, `json_data`, `shown_diagnostics`                    |
| `json/report.schema.json`  | JSON Schema (draft 2020-12) of the JSON report, contract v4                                                            |
| `json/doctor.schema.json`  | JSON Schema of `jccs doctor --json` (contract v3; plan 36 POLISH-14)                                                   |
| `json/explain.schema.json` | JSON Schema of `jccs explain --json` and `--list --json` (`oneOf`, contract v3)                                        |
| `junit/renderer.py`        | `render_junit`                                                                                                         |
| `sarif/renderer.py`        | `render_sarif`, `write_sarif` (SARIF 2.1.0), `SUPPRESSION_KIND`, `SUPPRESSION_STATUS`                                  |
| `sarif/renderer.py`        | `BASELINE_SUPPRESSION_KIND`, `BASELINE_STATE_KNOWN`, `BASELINE_STATE_NEW`                                              |
| `github/renderer.py`       | `render_github`, `escape_data`, `escape_property`                                                                      |
| `html/renderer.py`         | `render_html`, `write_html` (one self-contained page)                                                                  |
| `codeclimate/renderer.py`  | `render_codeclimate`, `issue`, `SEVERITY_BY_LEVEL`, `CATEGORY` (GitLab Code Quality)                                   |
| `checkstyle/renderer.py`   | `render_checkstyle`, `SEVERITY_BY_LEVEL`, `CHECKSTYLE_VERSION` (Checkstyle XML)                                        |
| `jsonl/renderer.py`        | `render_jsonl`, `write_jsonl` (JSON Lines, plan 36 POLISH-16)                                                          |
| `markdown/renderer.py`     | `render_markdown`, `cell`, `VERDICTS` (Markdown summary and table, POLISH-16)                                          |
| `review/renderer.py`       | `render_review`, `review_document` (`--report review:` only, plan 36 POLISH-06)                                        |

## 3. Data flow

```text
CheckReport
  |
  v
engine.api.hide_below                    --min-severity: min_severity, hidden (subcommands.check.handler)
  |
  v
outputs.report.ReportView.build          findings / review items split, multi-check rules,
  |                                      explanations (explain.build.short_explanations, --explain),
  |                                      show_suppressed (--show-suppressed)
  |
  +-- --format text --------------> outputs.terminal.renderer.render_text (TextOptions, Style)
  |
  +-- --format json|junit|sarif|github|codeclimate|checkstyle|jsonl|markdown, --report <format>:<path>
        |
        v
      outputs.registry.stream_report(view, ReportFormat, RenderOptions, write)
        |
        v
      STREAMERS[format](view, write, options)    json, sarif, jsonl, html: piece by piece
      else write(RENDERERS[format](view, options))
  |
  v
subcommands.check.handler: write = stdout.write, or the stream of
  outputs.report.write_atomically_stream(--output / --report path, writer)
```

## 4. Shared view

`sources/outputs/report.py:ReportView` is built once per render and gives every renderer the same answers:

| Member               | Gives                                                                                                                               |
|----------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| `findings`           | Non-review diagnostics, in report order                                                                                             |
| `review_items`       | Heuristic, manual and uncertain diagnostics                                                                                         |
| `code`               | Display code: rule code, plus `:<check>` when the rule has several checks                                                           |
| `message`            | Message without the leading `<code>: ` of rule templates                                                                            |
| `counted`            | Whether a diagnostic counts toward failure with the run's thresholds                                                                |
| `line_text`          | Source line for excerpts, or None when the file was not loaded                                                                      |
| `fixed_line`         | `Fixed: N fix(es) in M file(s)[, K unsafe]` after `--fix` (M: every file changed), else None                                        |
| `severity_totals`    | Counts per severity, most severe first (`SEVERITY_ORDER`)                                                                           |
| `rule_totals`        | Per rule: code, title, worst severity, count, most findings first                                                                   |
| `explanations`       | `ShortExplanation` by rule ID under `--explain`, else an empty mapping                                                              |
| `rulesets`           | `{language: qualified set}` of `CheckReport.plan.rulesets` for the checked languages (`CheckReport.languages.checked`), by language |
| `rulesets_header`    | `Rulesets: c=linux` when a language uses a non-default set, else None                                                               |
| `ruleset_of`         | Qualified set of a diagnostic's rule, `project` for a custom rule, `""`                                                             |
| `has_addons`         | Whether `CheckReport.addons` holds at least one loaded addon                                                                        |
| `addons_disabled`    | Whether the project enables addons that the run does not load (`AddonSet.disabled` and `AddonSet.skipped`)                          |
| `addon_entries`      | `AddonEntry` (name, version, `<major>.<revision>` API, homepage) per loaded addon, load order                                       |
| `addons_header`      | `Addons: fake 1.2.0`, `Addons: disabled (--no-addons)`, or None                                                                     |
| `skipped_header`     | `Not checked: <languages> (addons are disabled: <reason>)`, or None                                                                 |
| `languages_shown`    | Whether JSON carries `run.languages` and `diagnostics[].language`                                                                   |
| `languages_payload`  | `{checked, skipped, reason}` of `CheckReport.languages`                                                                             |
| `language_of`        | `""` for a file of kind `other` (HARDEN-20), else the language of the rule, else of its file (internal codes)                       |
| `addon_of`           | Addon name of a rule whose origin is `addon:<name>`, else None                                                                      |
| `show_suppressed`    | `--show-suppressed`: the renderers also list the suppressed diagnostics                                                             |
| `suppressed`         | `CheckReport.result.suppressed`: diagnostics an inline directive suppresses                                                         |
| `suppression_counts` | `{total, by_form, unused, invalid, ignored}` (section 4.2)                                                                          |
| `suppression_run`    | `{policy, native, honoured}` of `CheckReport.plan.suppressions`                                                                     |

`ruleset_of` returns `""` for an internal `jccs/*` code (no catalog entry). Every addon addition of section 6 is
guarded by `has_addons`, `addons_disabled` or `languages_shown`, so a vanilla run gives the same bytes as before
plan 18 (ADD-13). Rule IDs in every format are the
qualified IDs of `Diagnostic.rule_id` (`jccs:epitech/<category>/<name>`, `project:<category>/<name>`); the renderers
never build or shorten them.

### 4.1 Explanations

`ReportView.build(report, explanations)` takes an optional mapping of rule ID (internal codes are their own rule
ID) to `sources/explain/model.py:ShortExplanation` (`lead`, `rationale`, `advice`, `doc`). The check handler builds
it with `sources/explain/build.py:short_explanations` when `check --explain` or `[jccs] explain = true` is set
(`devs/docs/sources/subcommands.md` §4.4); `ReportView.explanations` stores it read-only (`MappingProxyType`). A
rule without an entry gets no decoration.

| Format          | Decoration when the rule has an entry                                                           |
|-----------------|-------------------------------------------------------------------------------------------------|
| text (terminal) | `terminal/renderer.py:_explanation_lines`: `why: <lead>` and `see: jccs explain <code>`, dim    |
| text (registry) | Same two lines, no styling (`--report text:<path>`, `--output`)                                 |
| `json`          | `json/renderer.py:_diagnostic` adds `explanation = {rationale, advice, doc}`                    |
| `sarif`         | Rule descriptor: `help.text` and `help.markdown`, `helpUri` fallback (section 6.4)              |
| `html`          | `html/renderer.py:_explanation`: a collapsed "Why this matters" panel per diagnostic (6.6)      |
| other formats   | Nothing: `junit` and `github` ignore the mapping                                                |

The two text lines are indented by `sources/constants.py:EXPLAIN_INDENT` (4 spaces), under each diagnostic in the
grouped layout (after its excerpt) and in the flat layout. `<code>` is `ReportView.code`, so a diagnostic of a
multi-check rule points to its check selector.

### 4.2 Suppressions

`CheckReport.result.diagnostics` never holds a suppressed diagnostic: the engine moves them to
`CheckReport.result.suppressed` (diagnostics.md, plan 25). `ReportView.suppressed` reads that tuple; every count of
the view (`findings`, `review_items`, `severity_totals`, `rule_totals`, `counted`) ignores it. The check handler
passes `--show-suppressed` to `ReportView.build(report, explanations, show_suppressed)`.

- `suppression_counts()`: `total` is `len(suppressed)`, `by_form` counts `Suppression.form` (`jccs`, or the native
  tool), sorted; `unused`, `invalid` and `ignored` count the diagnostics of `result.diagnostics` whose rule is a code
  of `SUPPRESSION_COUNT_CODES` (`UNUSED_SUPPRESSION_CODE`, `INVALID_SUPPRESSION_CODE`, `IGNORED_SUPPRESSION_CODE`).
- `suppression_run()`: `policy` (`SuppressionPolicy` value), `native` (sorted tool names, or `all` when
  `SuppressionContext.native` is None) and `honoured` (false under `--no-suppressions`). A plan without a context
  gives `{"policy": "allow", "native": "all", "honoured": false}`.

| Format | Default                                                       | `--show-suppressed`                                 |
|--------|---------------------------------------------------------------|-----------------------------------------------------|
| text   | `terminal/renderer.py:suppression_line` after the totals line | `_suppressed_part` after the findings (section 6.1) |
| json   | `run.suppressions`, `summary.suppressed`                      | `shown_diagnostics` adds them to `diagnostics`      |
| junit  | Left out                                                      | Skipped test cases, `_skipped_message`              |
| sarif  | Always in `results`, `_suppressions` on every result          | Same                                                |
| github | Never annotated; `jccs: <suppression_line>` after the summary | Same                                                |
| html   | `suppression_line` paragraph, `_suppressed_section`           | Same                                                |

`json/renderer.py:shown_diagnostics(view)` gives the diagnostics a machine report lists: `result.diagnostics`, or,
with `show_suppressed` and suppressed diagnostics, both tuples merged and sorted by `Diagnostic.sort_key`. JSON and
JUnit use it; SARIF merges both tuples itself, whatever `show_suppressed` says.

## 5. Registry

`sources/outputs/registry.py:RENDERERS` maps each `sources/enums.py:ReportFormat` to a function
`(ReportView, RenderOptions) -> str`. `RenderOptions` carries `include_timing` (false under `--ci`), `summary_only`,
`max_annotations`, `group_by` and `top`. Text through the registry is always flat and uncoloured
(`--report text:<path>`); it follows `RenderOptions.group_by`, else `CheckReport.config.group_by` (`[jccs] group_by`),
and `RenderOptions.top`, so a text report file has the console layout.

`parse_report_target` reads `--report [FORMAT:]PATH`: a prefix that names a format is the format; a prefix that
matches `REPORT_PREFIX_PATTERN` (a letter, then letters, digits and `-`) and names none is a `UsageError`
`Unknown report format '<prefix>' in --report '<raw>' (formats: ...)` with the hint `--report <format>:<raw>` (plan 37,
HARDEN-13); any other value is a path, and the format comes from `FORMAT_BY_EXTENSION` (`.txt`, `.json`, `.xml`,
`.sarif`, `.html`, `.htm`, `.jsonl`, `.md`). Errors are `UsageError` (exit `2`). `codeclimate` and `checkstyle` have
no extension entry (`.json` and `.xml` stay `json` and `junit`): they need their name, as in
`--report codeclimate:gl-code-quality.json` (plan 32, TEAM-03).

`review` (plan 36, POLISH-06) is a `ReportFormat` but no `OutputFormat`: only `--report review:<path>` writes it.
`check/handler.py:read_settings` refuses it without `--changed-lines` (`UsageError`) and with `--fix`
(`ConflictingFlagsError`). The renderer serialises `CheckReport.review`, the suggestions the handler computes with
`sources/integrations/review/suggest.py` right after `changed_lines_report` (`devs/docs/sources/integrations.md`,
review). With `--changed-lines`, without `--fix`, and a `sarif` or `review` target, the handler computes
`fix_suggestions(<report after hide_below>, changes=report.changed_lines)` once, for the shown findings only (plan
37, HARDEN-17): `CheckReport.suggestions` (project paths, for SARIF `fixes`, POLISH-11) and, for a review target,
`CheckReport.review` (`review_suggestions(report, suggestions)`, the same suggestions with paths from the work tree
root).

Streaming (3.9.2, plan 38 MEM-04): `STREAMERS` maps `JSON`, `SARIF`, `JSONL` and `HTML` to their `write_*`
function `(ReportView, write, RenderOptions)`, which calls `write` with each piece of the text, one diagnostic at a
time, so neither the whole document nor its string is in memory. `stream_report` uses it, or writes the string of
`RENDERERS` for the other formats. `render_json`, `render_sarif`, `render_jsonl` and `render_html` stay, as
`stream.py:collect` over their `write_*`, so both forms give the same text. The check handler writes every machine
format through `check/handler.py:write_check_report` (`--format`, stdout or `--output`) and `write_report_files`
(`--report`).

`stream.py:stream_document(document, items, write, indent)` writes `json.dumps(document, indent=indent,
ensure_ascii=False)` with `items` in place of the one value equal to `STREAM_MARKER` (a string no report holds):
it dumps the document with the marker, splits the text at the marker, writes the prefix, then each item dumped with
the indentation of the marker line plus `JSON_INDENT`, then the suffix. `indent=None` gives the compact one-line
form, with `, ` between items, that the HTML report embeds. A document without the marker, or with two, raises
`ValueError`. `json_document(streamed=True)` puts the marker in `diagnostics`; `write_sarif` in `results`;
`write_jsonl` needs no marker (one line per object); `write_html` writes the page parts, then the embedded JSON report
through `stream_document(indent=None)` with each piece escaped by `_html_json`.

## 6. Formats

### 6.1 Text

`sources/outputs/terminal/renderer.py:render_text`, driven by `TextOptions`:

| Level                  | Prints                                                            |
|------------------------|-------------------------------------------------------------------|
| `LEVEL_NORMAL`         | Findings, review items, rule summary, totals line, result, limits |
| `LEVEL_SILENT`         | Rule summary, totals line, result, limits                         |
| `LEVEL_SUPER_SILENT`   | Result line, limits line                                          |
| `LEVEL_EXTREME_SILENT` | Nothing                                                           |

The totals line is `Files analysed: N  |  Findings: N (<per severity>)  |  To review: N`, followed by
`  |  Hidden: N below <level>` when `CheckReport.hidden` is not `0`. `N` of `Files analysed:` leaves out
`CheckReport.other_files_analysed`, the analysed files of kind `other`, given after it as
`(<M> other file(s) in the context)` when there are some (plan 37, HARDEN-31).

At `LEVEL_NORMAL` and `LEVEL_SILENT`, the header lines come first, followed by one blank line, each only when it is
not None, in this order: `ReportView.addons_header` (plan 18 §10.6), `ReportView.skipped_header` and
`ReportView.rulesets_header` (plan 22 §7.1: `Rulesets: <language>=<set>, ...`, the set without its package).

When `CheckReport.outcome.limits` is not None, a line follows the result:
`Limits (<name>): ACCEPTED|REJECTED - <LimitsVerdict.summary()> (findings/tolerated). <limits_sentence>`, the word
coloured by `Style.success` or `Style.failure` (engine.md §3.6).

`grouped` (terminal, no `--ci`) groups by file with source excerpts and carets; otherwise every finding is one
stable line `<path>:<line>:<column>: <severity> [<code>] <message>`. Colours come only from
`terminal/style.py:Style`; a disabled `Style` returns text unchanged.

`TextOptions.group_by` (`sources/enums.py:GroupBy`, plan 08 §4.4) and `TextOptions.top` (§4.5) shape the diagnostics
part of `LEVEL_NORMAL`, built by `_findings_part`:

| `group_by` | Blocks (`_blocks`, `_block_line`)                             | Order without `top` (`_natural_order`)  |
|------------|---------------------------------------------------------------|-----------------------------------------|
| `FILE`     | 2.1.0 layout: by file on a terminal, flat lines otherwise     | Path                                    |
| `RULE`     | `<code> <rule id> (<count>)`, lines `<path>:<l>:<c> <msg>`    | Count (findings and review items), code |
| `SEVERITY` | `<severity> (<count>)`, lines `<path>:<l>:<c> [<code>] <msg>` | `SEVERITY_ORDER`: fatal to info         |

- Review items keep their own `To review (n):` part, laid out like the findings, with the same group order.
- `_selected_groups` returns the groups shown and the number hidden. With `top`, `_ranked` orders the groups by
  counted findings, then review items, then name, and keeps the first `top`; the part ends with
  `... K more <GROUP_WORDS> hidden (--top N)`.
- The rule summary, the totals line and the result line always count every diagnostic of the report.

Suppressions (section 4.2): at `LEVEL_NORMAL` without `summary_only`, `_suppressed_part` follows the diagnostics
part when `show_suppressed` is set and `ReportView.suppressed` is not empty: `Suppressed findings (N):` (styled by
`Style.notice`), then one flat line per suppressed diagnostic (`_flat_line`) followed by
`  [<form> <scope>, line <directive line>: <reason>]`, the scope with `_` replaced by a space and `: <reason>` left
out without a reason, then a blank line. At `LEVEL_NORMAL` and `LEVEL_SILENT`, `suppression_line(view)` follows the
totals line: `Suppressed: <total> inline`, plus ` (unused directives: N, invalid: N, ignored: N)` with the non-zero
counts only; None, and no line, when every count of `suppression_counts` is `0`. The GitHub and HTML renderers reuse
`suppression_line`.

With `CheckReport.since_last` set (`--since-last`, engine.md, plan 13 §5), a line `New: N  Fixed: M` follows the
fixed line, before the result; it ends with `  (no previous run)` when `SinceLast.reference` is None, or with
`  (the previous run had other addons)` when the reference holds `addons_changed` (insights.md). The report already
holds the new diagnostics only. `  Suppressed: N` comes before that ending when `SinceLast.suppressed` is not `0`:
findings of the reference run that a directive now suppresses, not counted as fixed (insights.md, plan 25).

Plan 32 lines, at `LEVEL_NORMAL` and `LEVEL_SILENT`, after the `New/Fixed` line and before the result, each only when
its summary is set (`insights.md` §6.8, §6.9):

| Line                     | Text                                                                                        |
|--------------------------|---------------------------------------------------------------------------------------------|
| `baseline_line`          | `Baseline: <hidden> known finding(s) hidden, <fixed> fixed`, plus                           |
|                          | ` (run --baseline-write to prune them)` when `BaselineSummary.fixed` is not `0`             |
| `changed_lines_line`     | `Changed lines: <files> file(s), <lines> line(s) since <ref>` (`staged` for `:staged`),     |
|                          | plus `  (<hidden> finding(s) outside them)` when `ChangedLinesSummary.hidden` is not `0`    |

### 6.2 JSON

`sources/outputs/json/renderer.py:json_document` builds the contract v4 object (`schema_version`, `tool`, `run`,
`summary`, `diagnostics`, `fixes`, `errors`); `render_json` serialises it with fixed key order. `JSON_SCHEMA_VERSION`
is `4` since 3.8.0 (plan 32), after `3` from 3.5.0 to 3.7.x (plan 25 §8) and `2` from 3.0.0 to 3.4.x (plan 22
§7.1). Since version 2, `diagnostics[].rule`, `summary.by_rule` and `fixes[].rule` hold qualified rule IDs, and `run.rulesets` (`ReportView.rulesets`, between
`run.limits` and `run.cache`) is required by the schema. Each
diagnostic gains an `explanation` object (`rationale`, `advice`, `doc`) only when `ReportView.explanations` has its
rule (section 4.1); `advice` is `""` when the rule has none. The schema declares `explanation` as an optional
property whose three keys are required. `run.timing` is
omitted when `include_timing` is false. `run.min_severity` is `CheckReport.min_severity` and `summary.hidden` is
`CheckReport.hidden`; both are required by the schema. `summary.diagnostics` and `summary.review` count the
diagnostics that remain after hiding. `run.cache` is `{"enabled": CacheStatistics.enabled, "directory": <cache
directory or null>}` and `summary.files.cache_hits` is `CacheStatistics.hits` (`CheckReport.cache`); both are
required by the schema. `run.limits` is `sources/engine/outcome.py:limits_payload(outcome.limits)`: `null` without
limits, else `{name, status, exceeded, severities}`; the schema declares it as an optional `object|null` property.
With `CheckReport.since_last` set, `summary.since_last` is `{reference_run: SinceLast.reference | null, new, fixed}`;
the schema declares it as an optional property (its three keys required). `json_data` makes diagnostic payloads
JSON-safe (non-scalars become text). `jccs info` lists the written contract versions in `report_schema_versions`
(`[4]`, `sources/setup/info.py:REPORT_SCHEMA_VERSIONS`).
Version 4 keys (plan 32), optional in the schema, last in `summary`: `summary.baseline` (`{path, hidden, fixed}`,
`hidden` the number of hidden findings) when `CheckReport.baseline` is set, and `summary.changed_lines`
(`{ref, files, lines, hidden}`) when `CheckReport.changed_lines` is set; each object has every key required. The
hidden findings are not in `diagnostics` and not in any `summary` count.
Version 3 keys (section 4.2), all required by the schema: `run.suppressions` (`ReportView.suppression_run`, after
`run.languages`, before `run.cache`), `summary.suppressed` (`ReportView.suppression_counts`, after `by_rule`) and
`diagnostics[].suppressed`, `Suppression.to_dict()` (`kind`, `form`, `scope`, `line`, `column`, `reason`) or `null`.
`diagnostics` is `shown_diagnostics(view)`, so suppressed diagnostics appear only with `show_suppressed`; `summary`
counts never include them.
Addon keys are additive optional keys, absent from a vanilla report (plan 18 §10.6): `tool.addons` (`[{name,
version, api}]`, with `has_addons`), `run.addons` (`"disabled"`, with `addons_disabled`), `run.languages`
(`languages_payload`, after `run.rulesets`) and `diagnostics[].language` (right after `path`), both with
`languages_shown`. `_with_key_after` keeps the fixed key order. They do not change `schema_version`.
The schema file is printed by `jccs info --schema` and checked against real reports by `JT_APPLICATION_JCCS_Info`
and the self-test (`selftest/golden/report_formats`).

### 6.3 JUnit

`render_junit`: one `testsuite` per analysed file, one `testcase` per diagnostic; counted diagnostics are `failure`
(`error` for `fatal`), others are recorded in `system-out` and pass; a file without diagnostics gets one passing
`clean` case. Text is cleaned of characters XML 1.0 forbids (`INVALID_XML_CHARACTERS`). Each `testsuite` starts with
a `<properties>` element holding one `<property name="ruleset.<language>" value="<qualified set>"/>` per entry of
`ReportView.rulesets` (`RULESET_PROPERTY_PREFIX`), then one `addon.<name>` property per loaded addon valued with its
version (`ADDON_PROPERTY_PREFIX`), or `addons` = `disabled` (`ADDONS_PROPERTY`) with `addons_disabled`; the element
is left out when there is nothing to list.

The cases come from `shown_diagnostics(view)` (section 4.2). `_case` gives a suppressed diagnostic a
`<skipped message="..."/>` element and its line in `system-out`, and returns `(failures, errors, skipped)`; the
message is `_skipped_message(item)`: `suppressed (<form> <scope>): <reason>`, without `: <reason>` when the
directive has none. Each `testsuite` has a `skipped` count; `testsuites` gets a `skipped` attribute only when the
total is not `0`. Under `summary_only`, suppressed diagnostics are dropped before the `summary` case is decided.

### 6.4 SARIF

`render_sarif`: one run, `tool.driver.rules` sorted by rule ID (active rules plus rules with results; internal
`jccs/*` codes from `INTERNAL_RULES`, `jccs/timeout` included), one result per diagnostic with
`partialFingerprints["jccs/v1"]`. `invocations[].executionSuccessful` is false for exit `1` and for exit `5` (a run
the `--timeout` budget cut). Review items
are `kind: review` with `level: none`, as SARIF requires. No timestamp: the output is deterministic. The run
`properties` hold `findings`, `review`, `counted`, `fixed`, `severities`, `limits` (`limits_payload`, the object of
`run.limits`) and `rulesets` (`ReportView.rulesets`). A rule descriptor's `id` is the qualified rule ID, and its
`properties` hold `tags`, `category`, `detection` and `ruleset`: `RuleDefinition.qualified_set`, or
`PROJECT_PACKAGE` (`project`) for a custom rule.

With addons, `tool.extensions` holds one component per loaded addon (`name`, `version`, `informationUri` = the
manifest `homepage` when set, `rules`): the descriptors of the rules whose origin is `addon:<name>` move there, the
driver keeps built-in, custom and internal rules. A result of an addon rule has `rule: {id, index, toolComponent:
{index}}` instead of `ruleIndex`. `run.properties.addons` is `"disabled"` with `addons_disabled`.

`results` holds `result.diagnostics` and `ReportView.suppressed`, merged and sorted by `Diagnostic.sort_key`,
whatever `show_suppressed` says: SARIF consumers filter suppressed results themselves (plan 25 §8, SUP-15). Every
result has `suppressions`, after `partialFingerprints`, as SARIF 2.1.0 §3.27.23 asks for all results or none.
`_suppressions(item)` returns `[]` without `Diagnostic.suppressed`, else one object: `kind` = `SUPPRESSION_KIND`
(`inSource`), `status` = `SUPPRESSION_STATUS` (`accepted`), `justification` = the reason (left out when empty), and
`location.physicalLocation` on the directive (`_physical_location`, `startLine` and `startColumn` only). The run
`properties` counts come from `ReportView` and leave suppressed results out; a suppressed result has
`properties.counted` false.

With `CheckReport.baseline` set (plan 32, TEAM-01), `results` also holds the known findings the baseline hid
(`BaselineSummary.hidden`), merged in the same order. Each of them gets `suppressions` = one object with `kind` =
`BASELINE_SUPPRESSION_KIND` (`external`), `status` = `accepted` and `justification` = `baseline <path>`
(`_baseline_suppression`), and every result of the run gets `baselineState`: `BASELINE_STATE_KNOWN` (`unchanged`)
for a hidden finding, `BASELINE_STATE_NEW` (`new`) for the others. Without a baseline, no result has `baselineState`.
The run `properties` counts leave the hidden findings out.

Descriptors come from `_rule_descriptor(rule, short)` and `_internal_descriptor(code, short)`. Without `--explain`
(`short` is `None`) a rule descriptor has `help.text` (the rationale, when the rule has one) and `helpUri` (the
rule's `docs_url`, when set); an internal code has neither. Under `--explain`, for a rule or code with an entry in
`ReportView.explanations`:

- `help` becomes `{"text": <rationale>, "markdown": _help_markdown(code, short)}`: the rationale, `**How to fix:**`
  and the advice (when not empty), then ``See `jccs explain <code>` `` and `[the reference](<doc>)` when a link
  exists, separated by blank lines;
- `helpUri` stays `docs_url` when the rule has one, else falls back to `short.doc` (the reference page of the rule,
  or the troubleshooting page for an internal code).

The handler gives explanations for the rules of the active plan too (`devs/docs/sources/subcommands.md` §4.4), so
every rule descriptor carries its help, with or without a finding.

### 6.5 GitHub

`render_github`: one workflow command per diagnostic, most severe first (`::error`, `::warning`, `::notice`; review
items are notices), then one plain summary line, ending with `outcome.reason` (so with the limits verdict). With
limits, one more command follows: `::error` (rejected) or `::notice` (accepted), `title=<name> limits`, message
`limits_sentence` plus ` Findings/tolerated: <summary>.` Messages and properties are escaped (`DATA_ESCAPES`,
`PROPERTY_ESCAPES`). Past `max_annotations`, or past `GITHUB_ANNOTATIONS_PER_JOB` (50) emitted, a `::notice` says
what GitHub does not show. The annotations never change with addons; the job summary
(`sources/integrations/ci/github.py:step_summary`, integrations.md) adds an `Addons:` line read from the JSON
report. Annotations come from `result.diagnostics` only, so a suppressed diagnostic is never annotated; when
`suppression_line(view)` is not None, `jccs: <line>` follows the summary line, before the limits command.

### 6.6 HTML

`render_html`: one page with inline `STYLE` and `SCRIPT` (no network): outcome badge, summary cards and severity bar,
sortable per-rule table (`_rules_section`), fixes of a `--fix` run (`_fixes_section`), and one `<article class="item">`
per diagnostic (`_item`) inside one open `<details class="group">` per file (`_file_groups`). Each item has a
"Source and rule" dropdown: `_excerpt` (`CONTEXT_LINES` around the line, caret under the column, tabs expanded to
`TAB_SIZE`) and `_about` (rule title, summary, rationale, Epitech reference). Under `--explain`, `_explanation` adds
after the dropdown a `<details class="more explain">`, collapsed, whose summary is `Why this matters: <lead>` and
whose body (`.explain-body`) gives the rationale, `How to fix:` and the advice, the `jccs explain <code>` command
with a copy button (`.js-only`), and the reference link; `_about` then drops its `Why` entry. The JSON document is
embedded in `<script type="application/json" id="jccs-report">` (`<`, `>`, `&` escaped). The thresholds line under
the outcome gives `fail_on`, `max_errors`, `--strict`, the lowest severity shown (`min_severity`) and, when not `0`,
the hidden count. With limits, a `<p class="outcome passed|failed limits">` paragraph after the result line holds the
text of the terminal `Limits` line (escaped). With `CheckReport.since_last` set, a `<p class="since-last">` paragraph
follows it: `New: N  Fixed: M`, plus ` (no previous run)` without a reference run. The header meta line ends with
`<span class="rulesets">rulesets <language>: <qualified set>, ...</span>` when `ReportView.rulesets` is not empty.
Each item carries `data-ruleset` (`ReportView.ruleset_of`); a `Ruleset` select is added ("Every ruleset", then
one option per set, sorted) to the toolbar (`_toolbar`) only when the items come from more than one set. With
addons, the meta line also ends with `<span class="addons">addons <name> <version>, ...</span>` (`addons disabled`
with `addons_disabled`), each item carries `data-language` (`ReportView.language_of`), a `Language` select follows
the severity chips when the items belong to more than one language, and `page_script` applies
`LANGUAGE_SCRIPT_PATCHES` to `SCRIPT` (the filter reads `select[name=language]`); a vanilla page keeps `SCRIPT`
unchanged.

Suppressions (section 4.2): a `<p class="suppressed-line">` paragraph holding `suppression_line(view)` follows the
thresholds line when it is not None. Without `summary_only`, `_suppressed_section(view)` follows the items section when
`ReportView.suppressed` is not empty, whatever `show_suppressed` says (the page is the complete artefact): a
`<section aria-labelledby="suppressed-title">` with a closed `<details class="group" id="suppressed">` whose summary
is `Suppressed findings` and `<n> suppressed`, and a table with one row per suppressed diagnostic (location, code,
message, form, scope, directive line, reason). The cards, the rule table, the toolbar and `SCRIPT` ignore it.

- Every project text goes through `html.escape`; the page has exactly two `<script>` elements, both generated.
- `SCRIPT` reads only `data-*` attributes: filters (search, severity, kind, ruleset), regrouping (file, rule, none)
  by moving the existing articles, expand and collapse, card and rule-code shortcuts, table sorting, copy, theme
  (kept in `localStorage`, guarded by `try`), JSON download, and opening every dropdown before printing.
- Without JavaScript, the `no-js` class on `<html>` hides the controls (`.js-only`) and the file groups stay open.
- The output is deterministic: no date, and timing only in the embedded JSON with `include_timing`. The History
  section shows the dates of the recorded runs, which come from the history, not from the clock.
- History (plan 36, POLISH-07): `_history_section` draws, when `ReportView.history` holds at least two runs, two
  `_line_chart` SVGs (a polyline per severity, the score from 0 to 100; a `<circle>` per run with a `<title>`) and
  `_rule_trend_chart` (POLISH-10): a polyline per rule (`RULE_LINE_CLASSES`, with a legend) for the
  `HISTORY_TOP_RULES` rules with the most findings of the newest run, over the runs whose `RunRecord.rule_map()` is
  not None (recorded by 3.9.0 or later), labelled with the code of a finding of this run, else the last part of the
  rule ID. With fewer than two such runs, `_top_rules_chart` instead: a bar per rule of this run. Sizes come from the `CHART_*` constants; colours from the CSS variables of the theme.
  `check/handler.py:html_history` fills `ReportView.history` only for an `html` target: the last `HTML_HISTORY_RUNS`
  full runs of `HistoryStore.runs` (read-only, `immutable`), oldest first, none with `--no-history`, `[history]`
  off, or `--ci` without `JCCS_GLOBAL_DIR`; an unreadable store gives none.

### 6.7 Code Climate

`sources/outputs/codeclimate/renderer.py:render_codeclimate` (plan 32, TEAM-03) writes the JSON array GitLab Code
Quality reads: one issue per shown finding and review item (`view.findings` and `view.review_items`, so review items
only when `--min-severity info` keeps them), sorted by `Diagnostic.sort_key`; `[]` under `summary_only`. `issue` gives:

| Key           | Value                                                                                   |
|---------------|-----------------------------------------------------------------------------------------|
| `type`        | `issue`                                                                                 |
| `check_name`  | Qualified rule ID                                                                       |
| `description` | `<code>: <message>` (`ReportView.code`, `ReportView.message`)                           |
| `categories`  | `[CATEGORY]` (`Style`)                                                                  |
| `severity`    | `SEVERITY_BY_LEVEL`: fatal `blocker`, major `major`, minor `minor`, info `info`         |
| `fingerprint` | `Diagnostic.fingerprint`                                                                |
| `location`    | `path`, `lines.begin` (at least 1), `lines.end` when `end_line` is after `line`         |

Suppressed diagnostics and the findings a baseline or `--changed-lines` hid are not in the array.

### 6.8 Checkstyle

`sources/outputs/checkstyle/renderer.py:render_checkstyle` (plan 32, TEAM-03) writes Checkstyle XML
(`<checkstyle version="4.3">`, `CHECKSTYLE_VERSION`) with the XML declaration: one `<file name>` per path, sorted, and
one `<error line column severity message source>` per shown finding and review item, sorted by `Diagnostic.sort_key`.
`line` and `column` are at least 1; `severity` is `SEVERITY_BY_LEVEL` (fatal and major `error`, minor `warning`, info
`info`); `message` is `<code>: <message>`; `source` is the qualified rule ID. Text goes through `_text`
(`INVALID_XML_CHARACTERS` become U+FFFD). Under `summary_only` the root element is empty.

### 6.9 JSON Lines

`sources/outputs/jsonl/renderer.py:render_jsonl` (plan 36, POLISH-16): compact JSON objects, one per line, each with
`kind`. The `run` line has `schema_version` (`JSONL_SCHEMA_VERSION`), `tool` and `run` of `json_document` (built with
`summary_only=True`, so no diagnostic list is built twice); one `diagnostic` line per `shown_diagnostics` item, with
the keys of `diagnostic_object`; the `summary` line holds the keys of `summary`. `include_timing` reaches `run.timing`
as in JSON; under `summary_only` there is no diagnostic line.

### 6.10 Markdown

`sources/outputs/markdown/renderer.py:render_markdown` (plan 36, POLISH-16): `## JCCS report`, the result line
(`VERDICTS` by exit code, the outcome reason, the version), a severity table (fatal to info and the total), the
counted, review and file counts, the baseline and changed-lines lines when set, then `### Findings (<n>)` and one row
per shown finding and review item, sorted by `Diagnostic.sort_key`, at most `MARKDOWN_MAX_ROWS` (200, a GitHub
comment holds 65 536 characters) followed by a count of the others. `cell` escapes `\`, `|`, `<`, `>` and joins lines.
No table under `summary_only`; no date, so the output is deterministic.

## 7. Writing

`sources/outputs/report.py:write_atomically_stream(path, writer)` calls `writer` with the `write` method of a temporary
file (3.9.2, plan 38 MEM-04); `write_atomically(path, content)` is `write_atomically_stream` with one piece. It writes
to a temporary file in the target directory, creates the
parent directories, then replaces the target; any `OSError` becomes `ProjectEnvironmentError` (exit `4`)
`Cannot write '<path>': <strerror>.` (the error itself when it has no `strerror`). Also used by `jccs rule` and
`jccs test` for their `--output` files.

Modes (plan 37, HARDEN-30): the temporary file gets the mode of the file it replaces, or `new_file_mode()` for a new
file: `NEW_FILE_MODE` (`0666`) without the bits of the umask, read from the `Umask:` line of `/proc/self/status`, else
by setting and restoring `os.umask`. A target that exists and is not a regular file (`/dev/stdout`, `/dev/full`, a
FIFO) is opened and written in place, so its own error (`No space left on device`) is reported (HARDEN-34).

`ReportView.language_of` gives `""` to every diagnostic of a file of kind `OTHER_KIND` (`.md`, `.png`, a file of an
unchecked language), before the language of the rule (HARDEN-20): the JSON `diagnostics[].language` and the HTML
`data-language` of a repository finding on such a file are empty.

## 8. Extension points

| Change         | Where                                                                                                                                                                           |
|----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| New format     | `sources/enums.py:ReportFormat` (and `OutputFormat` for `--format`), `<format>/renderer.py`, `RENDERERS`, extension in `FORMAT_BY_EXTENSION` (see `howto/add-output-format.md`) |
| New JSON field | `json_document` and `report.schema.json` in the same change; every change raises `JSON_SCHEMA_VERSION` once per release (`devs/docs/schemas.md`; `4` since 3.8.0)               |
| New colour     | A method of `terminal/style.py:Style`                                                                                                                                           |

## 9. Invariants and limits

INVARIANT: renderers do no I/O; `write_atomically_stream` (and `write_atomically` over it) is the only writer of the
package; a `write_*` renderer only calls the `write` it receives.
INVARIANT: `write_json`, `write_sarif`, `write_jsonl` and `write_html` give the bytes of the string renderers before
plan 38, for an empty array and any depth (`JT_APPLICATION_JCCS_Formats:JT_formats_streamed_documents`).
LIMIT:     a streamed report still holds the `ReportView` and its diagnostics in memory; only the document and its
string are not built (plan 38 §9: compact diagnostics are a later plan).
INVARIANT: a report file replaced by `write_atomically` keeps its mode; a new one gets `0666 & ~umask`, never a
           private mode (`report.py:write_atomically`, `JT_APPLICATION_JCCS_Hardening:JT_hardening_written_files`).
LIMIT:     a non-regular target is written in place, not atomically (`report.py:write_atomically`).
INVARIANT: no renderer reads the clock; with `include_timing` false, two runs on the same input give the same
report (SARIF checked byte for byte by `JT_APPLICATION_JCCS_Formats`).
INVARIANT: real JSON reports validate against `json/report.schema.json` (`JT_APPLICATION_JCCS_Info`).
LIMIT:     JUnit, SARIF, GitHub annotations and the GitHub job summary carry no hidden count (only text, JSON, HTML).
LIMIT:     the JSON report of a cold and of a warm cached run differ in `summary.files.cache_hits`; only JSON (and the
HTML page that embeds it) carries cache data (`json/renderer.py:json_document`).
INVARIANT: `jarbin_toolkit_console` is imported only by `terminal/style.py`, which first sets
`JARBIN_CONSOLE_NO_BANNER=1`.
LIMIT:     `report.py` imports `sources/engine/api.py:CheckReport` and `sources/engine/outcome.py`, and
`sarif/renderer.py` imports `sources/rules/definition.py:RuleDefinition`, against the plan 01 dependency rules.
INVARIANT: every format except `github` names the set of each language of the run from `CheckReport.plan.rulesets`
only, through `ReportView.rulesets` (plan 22 §7.1; `JT_APPLICATION_JCCS_Formats:JT_formats_rulesets`).
LIMIT:     the text `Rulesets` line shows only non-default sets, while JSON, SARIF, JUnit and HTML always list every
language; `github` and the GitHub job summary carry no set.
INVARIANT: without an enabled addon and without disabled addons of the project, every format gives the bytes of a
           run before plan 18 (`JT_APPLICATION_JCCS_AddonReports:JT_reports_vanilla_identical`).
LIMIT:     the HTML language filter is a text patch of `SCRIPT` (`LANGUAGE_SCRIPT_PATCHES`); a change of the patched
           lines of `SCRIPT` must update the anchors (`page_script` replaces nothing when an anchor is missing).
LIMIT:     `ReportView.rulesets` is empty for a plan built without a ruleset selection (tests, self-test fixtures):
JUnit then has no `<properties>` and the HTML header no `rulesets` span.
INVARIANT: `outputs` imports `sources/explain/model.py` only (`ShortExplanation` in `report.py` and
`sarif/renderer.py`), never the rest of `sources/explain/`.
INVARIANT: without `--explain`, SARIF rule descriptors have no `help.markdown` and the html page has no "Why this
matters" panel (`JT_APPLICATION_JCCS_Explain:JT_check_explain_sarif_html`).
LIMIT:     `terminal/layout.py` imports `sources/services.py:Services` for `terminal_width`, outside the dependency
list of section 1.
INVARIANT: `--explain` changes neither the exit code, the counts nor the order of diagnostics: it only fills
`ReportView.explanations` (`JT_APPLICATION_JCCS_Explain:JT_check_explain`).
LIMIT:     HTML and SARIF reports of large projects are built in memory as one string.
INVARIANT: text, JSON, SARIF and GitHub outputs carry the `[limits]` verdict, read from `Outcome.limits` only
(`JT_APPLICATION_JCCS_Check:JT_check_limits_outputs`).
LIMIT:     JUnit carries no `[limits]` verdict; the HTML paragraph is not covered by a JarTest.
INVARIANT: `--group-by` and `--top` change the diagnostics part of the text format only; the rule summary, the totals
and the other formats are unchanged (`JT_APPLICATION_JCCS_Display`).
LIMIT:     `group_by` and `top` reach only the text renderer; JSON, JUnit, SARIF, GitHub and HTML ignore them.
LIMIT:     the HTML since-last paragraph appends " (no previous run)" with one space; the text line uses two.
INVARIANT: every SARIF result has a `suppressions` array, `[]` when not suppressed, and suppressed results are in
           `results` with or without `--show-suppressed`
           (`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Suppressions.py:JT_suppressions_sarif`).
INVARIANT: `--show-suppressed` changes the listed diagnostics only: JSON `summary.diagnostics`, `counted` and
           `by_rule` stay those of the unsuppressed findings, JUnit failures do not change
           (`JT_APPLICATION_JCCS_Suppressions:JT_suppressions_json`, `JT_suppressions_junit`).
INVARIANT: under `--no-suppressions`, `run.suppressions.honoured` is false and every SARIF `suppressions` array is
           empty (`JT_APPLICATION_JCCS_Suppressions:JT_suppressions_no_suppressions`).
LIMIT:     `ReportView.suppressed` is not filtered by `--min-severity`: the text `Suppressed findings` part, the HTML
           section and `summary.suppressed.total` include suppressed diagnostics below `CheckReport.min_severity`.
LIMIT:     only the text `New` line carries `SinceLast.suppressed`; JSON `summary.since_last` and the HTML since-last
           paragraph do not.
TODO:      the Epitech-compatible log of plan 08 OUT-06; `codeclimate` and `checkstyle` exist since 3.8.0 (sections 6.7,
           6.8), `jsonl` and `markdown` since 3.9.0 (sections 6.9, 6.10).
INVARIANT: without a baseline, no SARIF result has `baselineState`; with one, every result has it
           (`sarif/renderer.py:_result`; `JT_APPLICATION_JCCS_Baseline:JT_baseline_reports`).
INVARIANT: the `codeclimate` output is a JSON array and the `checkstyle` output well-formed XML, one entry per shown
           finding (`JT_APPLICATION_JCCS_Formats:JT_formats_codeclimate`, `JT_formats_checkstyle`).
LIMIT:     JUnit, GitHub annotations, HTML (outside its embedded JSON), Code Climate and Checkstyle carry no baseline
           or changed-lines summary; only text, JSON and SARIF do.
LIMIT:     SARIF `fixes` exist only with `--changed-lines` (section 6.4): each fix is proved alone.
INVARIANT: every `jsonl` line is one JSON object with `kind`; the diagnostic lines equal `diagnostics` of the JSON
           report (`JT_APPLICATION_JCCS_Formats:JT_formats_jsonl`).
