# 08: Output and reporting

Code:    sources/outputs/, sources/subcommands/check/handler.py, sources/engine/api.py,
         sources/integrations/ci/github.py
Plans:   02-cli-specification.md, 05-configuration-system.md, 06-diagnostic-system.md, 09-performance.md,
         10-integrations.md, 13-insights.md, 15-explanations.md, 16-project-setup.md, 18-addon-system.md,
         20-language-frontends.md, 25-inline-suppression.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  OUT-

Decides what JCCS prints and writes: console levels, the text layouts, the display pipeline of `check`, every report
format, the JSON contracts of every command and the rules for writing reports.

## 1. Purpose and scope

Roadmap definition: define terminal output, JSON, SARIF, summaries, statistics and machine-readable interfaces.

Two audiences share one data model. Developers read coloured, grouped feedback in a terminal; CI reads stable,
parseable, reproducible artifacts. Both are rendered from the same `CheckReport` (`sources/engine/api.py:CheckReport`)
through `sources/outputs/report.py:ReportView`, by interchangeable renderers.

In scope: console levels, text layouts, the display pipeline (`--min-severity`, `--since-last`, `--group-by`, `--top`,
`--explain`), the formats `text`, `json`, `junit`, `sarif`, `github`, `html`, the JSON outputs of the 2.2.0
subcommands, report writing. Out of scope: what a diagnostic is (plan 06), the content of history and scores (plan 13),
the text of explanations (plan 15), the checks of `doctor` (plan 16).

Three channels, never mixed:

| Channel         | Purpose                                         | Where                              | Stability                      |
|-----------------|-------------------------------------------------|------------------------------------|--------------------------------|
| Report          | Findings and summary                            | stdout (or `--output`, `--report`) | Public contract, versioned     |
| Console chatter | Progress, warnings, verbose trace, errors       | stderr                             | Human-oriented, not parsed     |
| Log file        | Execution trace (JAR-LOG, or JSON `--json-log`) | `.JCCS/logs/`                      | Diagnostic aid, not a contract |

## 2. Console verbosity

The levels map the legacy semantics (`sources/constants.py:LEVEL_NORMAL` to `LEVEL_EXTREME_SILENT`).

| Flag               | Console level | What is printed                                           |
|--------------------|---------------|-----------------------------------------------------------|
| (default)          | normal        | Per-file findings, review items, per-rule summary, result |
| `-s`               | silent 1      | Per-rule summary, totals and result                       |
| `--super-silent`   | silent 2      | Result line only                                          |
| `--extreme-silent` | silent 3      | Nothing (exit code only)                                  |
| `-V`               | verbose 1     | Adds config, rule and file trace on stderr                |
| `--super-verbose`  | verbose 2     | Adds per-phase timings and per-rule counts on stderr      |

- Silent levels govern the console view only; `--summary-only` governs report content (plan 02, CLI-14).
- Non-text formats written to stdout MUST NOT be suppressed by silent levels 1 and 2: they are the payload. Level 3
  requires `--output` (plan 02, K3).

## 3. Text format

### 3.1 Layouts

The text renderer is `sources/outputs/terminal/renderer.py:render_text`. It has two layouts:

- Grouped (stdout is a terminal, no `--ci`, no `--output`): one bold header per file, one entry per diagnostic
  (`<line>:<col>`, coloured severity, code, message), the source line and a caret under the span; review items follow
  under `To review (<n>):` in the same layout without excerpts.
- Flat (no terminal, `--ci`, `--output`, `--report text:`): one stable line per diagnostic, no colour, sorted by the
  diagnostic order of plan 06. Review items end with ` (to review)`.

Stable flat line, regex-friendly for editors and problem matchers (`renderer.py:_flat_line`):

```text
<path>:<line>:<column>: <severity> [<code>] <message>
```

`<code>` is the rule code, followed by `:<check>` when the rule has several checks
(`sources/outputs/report.py:ReportView.code`).

### 3.2 Summary lines

After the findings, at levels normal and silent 1:

```text
Findings by rule:
  C-G7     1  Trailing spaces
  C-L3     1  Spaces

Files analysed: 2  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 7  |  Hidden: 3 below minor
Fixed: 4 fix(es) in 2 file(s)
New: 1  Fixed: 3
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

- `Hidden: <n> below <level>` appears only when `--min-severity` hides diagnostics (section 4.2); since 3.3.0 it ends
  with ` (<k> counted)` when hidden diagnostics count toward failure.
- `Suppressed: <n> inline` appears when inline directives suppress findings or are unused, invalid or ignored (plan 25,
  3.5.0, `terminal/renderer.py:suppression_line`).
- `Fixed:` appears only after `--fix` (`ReportView.fixed_line`).
- `New: <n>  Fixed: <m>` appears only with `--since-last` (section 4.3).
- The result line is `PASSED`, `FAILED` or `ERROR`, with the outcome reason; it is the only line at silent level 2.

### 3.3 Colour and glyphs (OUT-04)

- Colour is on only for a terminal; `--no-color`, `NO_COLOR`, `JCCS_NO_COLOR` and `TERM=dumb` force it off;
  `FORCE_COLOR` forces it on (`sources/services.py:Services`).
- The styling of severities, headers and verdicts lives in one place: `sources/outputs/terminal/style.py:Style`.
- Box-drawing and bullet glyphs (`━ ─ ═ •`) MUST have an ASCII fallback (`- = *`) when the stream encoding is not
  UTF-8 or `TERM=dumb`.
- The styling library (`jarbin_toolkit_console`) is used only behind the terminal adapter (plan 01).
- Progress (spinner or counter) goes to stderr, only on a terminal, never under `--ci`.

## 4. Display pipeline of check

### 4.1 Order

The exit code is decided on every diagnostic before the pipeline. The pipeline changes what is shown, never the
verdict. Its order is normative:

```text
engine.outcome.describe_outcome -> --min-severity -> --since-last -> --group-by -> --top -> --explain -> render
       (exit code fixed)            (every format)    (every format)   (text only)  (text only) (decoration)
```

- `--min-severity` and `--since-last` filter the diagnostics of every format.
- `--group-by` and `--top` change the text layout only (stdout text and `--report text:`).
- `--explain` decorates the text, json, sarif and html formats; junit and github ignore it.
- A `--report` file receives the same filtered diagnostics as stdout.

### 4.2 Minimum severity (2.1.0, changed in 3.3.0)

`--min-severity <level>` (default `minor`) is a display filter after the outcome
(`sources/engine/api.py:hide_below`, plan 02 CLI-15).

- Since 3.3.0 the effective level is the requested one (`api.py:effective_min_severity`): a diagnostic below it is
  hidden even when it counts toward failure. Until 3.2.0 the level was lowered to `fail_on`, so a counted diagnostic
  was never hidden. The verdict and the exit code do not change.
- Internal `jccs/*` diagnostics are never hidden.
- The number of hidden diagnostics is `CheckReport.hidden`, and of the hidden ones that count
  `CheckReport.hidden_counted`; they are shown by the text totals line (`Hidden: 26 below major (19 counted)`), the
  JSON fields `run.min_severity` and `summary.hidden`, and the HTML thresholds line (`Shows minor and above, 7
  hidden.`).
- Every format, including junit, sarif and github, leaves out the hidden diagnostics.

### 4.3 Since last run (2.2.0)

`--since-last` keeps only the diagnostics whose fingerprint (plan 06) is not in the last `full` run of the project
(`~/.JCCS-global/projects-3/<id>.json`, plan 13).

- Applied after `--min-severity`: `New` and `Fixed` count only shown severities (K25).
- Fixed: fingerprints of the reference run that no longer appear among the files analysed now. With a partial run
  (PATHs, `--changed-only`), only fingerprints whose path is among the analysed files count.
- Text: the summary adds the line `New: <n>  Fixed: <m>` before the result line, at levels normal and silent 1. The
  totals and the per-rule summary count the shown (new) diagnostics, as they do after `--min-severity`; the result line
  keeps the outcome of every diagnostic.
- JSON: `summary.since_last = {reference_run, new, fixed}`, where `reference_run` is the object `{id, started_at,
  version, selection_changed}` of the reference run (plan 13 §5.4), or `null` when none exists; the `diagnostics`
  array holds only the new ones and the `summary` totals count only them.
- junit, sarif, github, html: only the new diagnostics are written; html adds `New: <n>  Fixed: <m>` to its summary.
- No previous full run: notice `no previous run: every finding is new` on stderr, every diagnostic is new,
  `reference_run` is `null`, `fixed` is 0.
- Refused with `--stdin`, `--diff`, `--rollback` (K22); allowed with `--no-history`, `--baseline`, `--fix` (K23, K24,
  K26).
- A reference whose selection signature differs gives a second notice on stderr: `the previous run used a different
  rule selection; new and fixed may include rule changes`.

Built in 2.2.0 (OUT-12): `sources/insights/since_last.py:compare_since_last`, `CheckReport.since_last`
(`sources/engine/api.py:SinceLast`), the text line, `summary.since_last` (optional in `report.schema.json`) and the
html paragraph `<p class="since-last">`.

### 4.4 Group by (2.2.0)

`--group-by <file|rule|severity>` (default `file`; config `[jccs] group_by`) selects the blocks of the text layout.
Each block header shows its count. Review items keep their own `To review (<n>):` part, grouped the same way.

`file` is the layout of section 3.1, unchanged.

`rule`: one block per rule, ordered like the per-rule summary (most findings first, then code); header
`<code> <rule id> (<count>)`, lines `<path>:<line>:<col> <message>`:

```text
C-F4 functions/number_of_lines (2)
  src/main.c:12:1 function 'main' has 27 lines (maximum 20)
  src/parse.c:40:1 function 'parse_line' has 31 lines (maximum 20)

C-G7 global_scope/trailing_spaces (1)
  src/main.c:14:16 trailing space(s)
```

`severity`: blocks `fatal`, `major`, `minor`, `info`, in that order, empty blocks left out; header
`<severity> (<count>)`, lines `<path>:<line>:<col> [<code>] <message>`:

```text
major (2)
  src/main.c:12:1 [C-F4] function 'main' has 27 lines (maximum 20)
  src/parse.c:40:1 [C-F4] function 'parse_line' has 31 lines (maximum 20)

minor (1)
  src/main.c:14:16 [C-G7] trailing space(s)
```

- On a terminal, headers are bold and severities coloured; in the flat layout the same lines are written without
  colour. Source excerpts are shown only by the `file` layout.
- The default `file` flat layout keeps the stable line of section 3.1, so problem matchers keep working.
- Other formats have fixed structures and ignore the config key. `--group-by` given on the command line with a non-text
  `-f` and no text `--report` is a usage error (exit 2, `--group-by only changes the text format`, K20).
- At silent level 1 no block is printed, so `--group-by` has no visible effect there.

Built in 2.2.0 (OUT-13): `sources/outputs/terminal/renderer.py:_findings_part`, `_blocks`, `_natural_order`;
`RenderOptions.group_by` carries the layout to `--report text:`. The `rule` order counts findings and review items
together, so it can differ from the per-rule summary, which counts findings only.

### 4.5 Top (2.2.0)

`--top <n>` (integer, at least 1, K30) keeps the `n` largest groups of the current `--group-by`.

- Groups are ranked by counted findings, then review items, then name; the kept blocks are printed in rank order.
- After the kept blocks, one line names what is left out: `... <k> more <files|rules|severities> hidden (--top <n>)`.
- The summary lines still count every shown diagnostic, hidden groups included.
- Same refusal as `--group-by` for non-text formats (K20). Independent of `--max-annotations` (K27).
- Built in 2.2.0 (OUT-14): `_selected_groups`, `_ranked`, `GROUP_WORDS`.

```text
C-F4 functions/number_of_lines (12)
  ...

C-L3 layout_inside_a_function_scope/spaces (7)
  ...

... 9 more rules hidden (--top 2)
```

### 4.6 Explain (2.2.0)

`--explain` (config `[jccs] explain`) decorates each shown diagnostic with the reason of its rule. The text comes from
the rule rationale, or the rule summary when the rationale is empty; internal `jccs/*` codes use the table of plan 15.

| Format | Decoration                                                                                     |
|--------|------------------------------------------------------------------------------------------------|
| text   | Under each diagnostic, dim lines `why: <lead>` and `see: jccs explain <code>`                  |
| json   | `diagnostics[].explanation = {rationale, advice, doc}`; `doc` is the documentation URL or null |
| sarif  | `tool.driver.rules[].help.markdown`: rationale, advice, `jccs explain` hint, reference link    |
| html   | A collapsed "Why this matters" panel per diagnostic: rationale, advice, command, link          |
| junit  | Ignored (no place for it)                                                                      |
| github | Ignored (annotation size and line breaks)                                                      |

- The rationale is written on one line: runs of whitespace become one space.
- `--explain` with `--summary-only`, `--super-silent` or `--extreme-silent` is a usage error (K21); with `--fix --diff`
  the explanations follow the remaining diagnostics (K28).
- SARIF `help.text` and the HTML rule dropdown already carry the rationale without `--explain` (2.1.0); without
  `--explain` both outputs stay as before. Details of the SARIF Markdown and the html panel: plan 15 §9.2.
- `<lead>` is the first sentence of the rationale (plan 15 §4.1); JSON carries the full rationale.
- Built: text (stdout, `--output`, `--report text`), json, sarif and html, through `ReportView.explanations`
  (`sources/outputs/report.py`), filled by `sources/subcommands/check/handler.py:check_report_view` with
  `sources/explain/build.py:short_explanations` for the rules of the shown diagnostics and of the active plan;
  `report.schema.json` declares `diagnostics[].explanation` as optional, with `rationale` (string), `advice`
  (string, empty when the rule has none) and `doc` (string or `null`) required inside it.

## 5. JSON report

### 5.1 Contract v3

`--format json` writes one document per run, UTF-8, keys in a fixed order, arrays in the diagnostic order of plan 06
(`sources/outputs/json/renderer.py:json_document`). The schema is `sources/outputs/json/report.schema.json`
(draft 2020-12), printed by `jccs info --schema`. Output of 3.6.0 on one C file, root shortened:

```json
{
  "schema_version": 3,
  "tool": {"name": "jccs", "version": "3.6.0"},
  "run": {
    "root": "/home/user/project",
    "config": "/home/user/project/.JCCS/jccs.ini",
    "status": "findings",
    "exit_code": 84,
    "exit_reason": "2 finding(s) >= minor exceeded max_errors 0",
    "fail_on": "minor",
    "max_errors": 0,
    "min_severity": "minor",
    "limits": null,
    "rulesets": {"c": "jccs:epitech", "make": "jccs:make"},
    "suppressions": {"policy": "allow", "native": "all", "honoured": true},
    "cache": {"enabled": true, "directory": "/home/user/project/.JCCS/cache"},
    "timing": {"total_ms": 419.105, "phases_ms": {"configure": 209.935, "discover": 8.477, "analyze": 177.256, "rules": 23.437}}
  },
  "summary": {
    "files": {"scanned": 1, "skipped": 0, "failed": 0, "cache_hits": 1},
    "diagnostics": {"total": 2, "fatal": 0, "major": 0, "minor": 2, "info": 0},
    "review": 0,
    "hidden": 4,
    "counted": 2,
    "fixed": 0,
    "fixed_unsafe": 0,
    "by_rule": {"jccs:epitech/global_scope/file_header": 1, "jccs:epitech/global_scope/trailing_spaces": 1},
    "suppressed": {"total": 0, "by_form": {}, "unused": 0, "invalid": 0, "ignored": 0}
  },
  "diagnostics": [
    {
      "rule": "jccs:epitech/global_scope/file_header", "check": "c_header", "code": "C-G1:c_header",
      "severity": "minor", "detection": "automatic", "review": false,
      "message": "missing or invalid standard header", "path": "src/main.c",
      "line": 1, "column": 1, "end_line": null, "end_column": null,
      "fingerprint": "19f09758bc2a3e573c2bd90d87b4f361",
      "data": {}, "suppressed": null,
      "fix": {"applicability": "unsafe", "kind": "insert_epitech_header"}
    },
    {
      "rule": "jccs:epitech/global_scope/trailing_spaces", "check": "trailing", "code": "C-G7",
      "severity": "minor", "detection": "automatic", "review": false,
      "message": "trailing space(s)", "path": "src/main.c",
      "line": 3, "column": 14, "end_line": 3, "end_column": 17,
      "fingerprint": "15095ddd9f55402da72c1f54e9a700dd",
      "data": {"value": "   "}, "suppressed": null,
      "fix": {"applicability": "safe", "kind": "strip_trailing_whitespace"}
    }
  ],
  "fixes": [],
  "errors": []
}
```

- Flat `diagnostics` array (no per-file nesting); per-file data stays under `summary` (OUT-02).
- `run.status` is one of `ok`, `findings`, `error`, `timeout`, `interrupted`
  (`json/renderer.py:STATUS_BY_EXIT_CODE`; any other exit code gives `error`).
- `run.exit_code` ignores `--exit-zero`.
- `run.limits` (2.2.0, OUT-17) is `null` without `[limits]`, else `{name, status, exceeded, severities}` with
  `status` `accepted` or `rejected` and, per limited severity, `findings` and `tolerated`. It was added as an optional
  property of the schema without a `schema_version` change (OUT-08).
- Every non-deterministic value lives under `run.timing`; `--ci` omits it so two runs on identical input are
  byte-identical (OUT-03). `summary.files.cache_hits` varies with the cache, which `--ci` turns off by default.
- `summary.diagnostics` and `by_rule` count shown findings; `summary.counted` is the outcome count of every
  diagnostic.
- `fixes` lists the fixes of a `--fix` run; `summary.fixed_unsafe` counts those applied by `--unsafe-fixes`; `errors`
  is reserved and always empty.
- Inline suppression (plan 25, 3.5.0, schema 3): `run.suppressions` (`policy`, `native`, `honoured`),
  `summary.suppressed` (`total`, `by_form`, `unused`, `invalid`, `ignored`; suppressed diagnostics are in no other
  count), and `diagnostics[].suppressed` (`kind`, `form`, `scope`, `line`, `column`, `reason`) on the suppressed
  diagnostics listed with `--show-suppressed`, `null` on the others. `kind` `baseline` is reserved for baselines
  (plan 06).

### 5.2 Versioning (OUT-08)

- Additive changes keep `schema_version`; renames, removals and changes of meaning increase it. Consumers MUST ignore
  unknown keys.
- The 2.2.0 additions are additive and optional: `summary.since_last` (with `--since-last`) and
  `diagnostics[].explanation` (with `--explain`). They kept `schema_version` 1; the schema file declares both keys as
  optional properties.
- History of `schema_version`: 1 (2.0.0); 2 (3.0.0: qualified rule IDs in `diagnostics[].rule`, `summary.by_rule`
  and `fixes[].rule`, required `run.rulesets`, plan 22); 3 (3.5.0: required `run.suppressions`,
  `summary.suppressed` and `diagnostics[].suppressed` object, plan 25). `info --json` lists the versions in
  `report_schema_versions`.

### 5.3 Addons and languages (3.0.0)

18-addon-system.md §10.6 lists the additions; in every format they appear only when at least one addon is enabled
for the run, or when `--no-addons` skipped languages, so that a vanilla report stays byte-identical (ADD-13, OUT-18):

| Format | Addition                                                                                                                                                                                                          |
|--------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| text   | Header line `Addons: python 1.0.0, cpp 1.2.0`; with `--no-addons`, one line per skipped language                                                                                                                  |
| JSON   | `tool.addons: [{name, version, api}]`, `run.languages` (`checked`, `skipped`, `reason`), `diagnostics[].language` (`""` when neither the rule nor the file has one); with `--no-addons`, `run.addons: "disabled"` |
| SARIF  | `runs[0].tool.extensions[]`: one per addon (`name`, `version`, `informationUri`, the `rules[]` of that addon); results of addon rules point to it through `rule.toolComponent`                                    |
| JUnit  | `<properties>` with one `addon.<name>` property per addon (value: version)                                                                                                                                        |
| github | Annotations unchanged; the job summary lists the addons                                                                                                                                                           |
| HTML   | Addons in the header; a language filter beside the severity filter                                                                                                                                                |

- The JSON additions are additive: they changed no `schema_version` (OUT-08), and consumers ignore them. They are
  not declared in `report.schema.json` (TODO, OUT-18). The rule IDs of addon rules are qualified
  (`python:pep8/naming/class_names`, REG-02).
- `--group-by` accepts no new value; `stats --by language` covers the per-language view (plan 13).

## 6. SARIF

Target: SARIF 2.1.0, the version GitHub code scanning accepts (`sources/outputs/sarif/renderer.py:render_sarif`). The
output has no timestamp.

| SARIF element                   | Source                                                                                                                                                                             |
|---------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `runs[0].tool.driver`           | `name`, `version`, `informationUri`, `rules[]` sorted by rule ID                                                                                                                   |
| `tool.driver.rules[]`           | `id` (qualified, 3.0.0), `name` (code), short and full description, `help` (rationale), `helpUri` (`docs_url`), default level, `properties` (tags, category, detection, `ruleset`) |
| `results[]`                     | `ruleId`, `ruleIndex`, `kind` (`fail` or `review`), `level`, `message.text`, location                                                                                              |
| `results[].level`               | `note` (info), `warning` (minor), `error` (major, fatal); `none` for review items                                                                                                  |
| `results[].locations`           | `artifactLocation.uri` relative, `uriBaseId: "%SRCROOT%"`, region start and end line/column                                                                                        |
| `results[].partialFingerprints` | `{"jccs/v1": "<fingerprint>"}` so GitHub tracks results across commits                                                                                                             |
| `results[].properties`          | `severity`, `code`, `detection`, `counted`, `data`                                                                                                                                 |
| `invocations[0]`                | `executionSuccessful`, `exitCode`, `exitCodeDescription`                                                                                                                           |
| `originalUriBaseIds`            | `%SRCROOT%`: URI of the project root                                                                                                                                               |
| `runs[0].properties`            | `findings`, `review`, `counted`, `fixed`, `severities`, `limits`, `rulesets`; `addons` with an addon                                                                               |
| `results[].suppressions[]`      | `inSource` (inline, plan 25: on every result, `accepted`, reason as `justification`) or `external` (baseline, plan 06)                                                             |

`tool.driver.rules` lists the active rules and every rule with a result; internal `jccs/*` codes get a descriptor
from `sarif/renderer.py:_internal_descriptor`.

## 7. Other formats

| Format                                                                        | Status            | Design                                                                                                                                                                                                                                                                                                                                                                                              |
|-------------------------------------------------------------------------------|-------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `junit`                                                                       | implemented       | One `<testsuite>` per analysed file, one `<testcase>` per diagnostic named `<code> <line>:<column>`; counted fatal is `<error>`, other counted is `<failure type="<code>">`; not counted or review passes with the line in `<system-out>`; clean file has one passing case `clean`; `--summary-only` gives one case `summary` per file                                                              |
| `github`                                                                      | implemented       | Workflow commands `::error` (major, fatal), `::warning` (minor), `::notice` (info, review items, title `<code> (to review)`); properties `file`, `line`, `col`, `endLine`, `endColumn`, `title`; `%`, CR, LF escaped in data, plus `:` and `,` in properties; most severe first; one summary line at the end; `--max-annotations` caps with a notice; past 50 a notice says GitHub shows 50 per job |
| `html`                                                                        | implemented       | `--report` only; see section 7.1                                                                                                                                                                                                                                                                                                                                                                    |
| `gitlab`, `checkstyle`, `jsonl`, `markdown`, Epitech-compatible log (plan 10) | deferred (OUT-06) | Not in the `--format` enum; added when a concrete CI need appears, each as one renderer in the registry                                                                                                                                                                                                                                                                                             |

The GitHub step summary and step outputs are written by `sources/integrations/ci/github.py`, not by the renderer
(plan 10).

### 7.1 HTML report

One self-contained page (`sources/outputs/html/renderer.py:render_html`): inline style and script, no network access,
opens from disk, printable, usable without JavaScript.

| Part    | Content                                                                                                                                                                                                          |
|---------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Header  | `PASSED` or `FAILED` badge, project root, JCCS version, files analysed                                                                                                                                           |
| Summary | One card per count (findings, each severity, review items, fixes), severity bar, result, thresholds line `Fails on minor and above, 0 tolerated. Shows minor and above, 7 hidden.` (hidden part left out when 0) |
| By rule | Code, title, worst severity, count; sortable by any column                                                                                                                                                       |
| Fixes   | With `--fix`: the fixes applied, one dropdown per file                                                                                                                                                           |
| Items   | Every finding and review item, one dropdown per file; each item has a Source and rule dropdown with the lines around the location, a caret, and the rule title, summary and rationale                            |
| Data    | The JSON report embedded in `<script type="application/json" id="jccs-report">`                                                                                                                                  |

With JavaScript the page adds: search (path, code, title, message, severity), one check box per severity, a show
filter (findings, review items, both), group by file, rule or flat list, expand and collapse all, summary cards and
rule codes as filters, copy of `path:line:column`, theme switch (system, light, dark, kept in browser storage), and a
download of the embedded JSON as `jccs-report.json`. `/` focuses the search and `Esc` clears it. Printing opens every
dropdown. `--summary-only` leaves out the item list.

## 8. JSON outputs of the other commands

Every JSON output MUST carry `schema_version` and `tool` (`{name, version}`) and MUST have a schema file next to
`report.schema.json` in `sources/outputs/json/`. JSON goes to stdout; messages go to stderr. `info --schema <name>`
(proposed, plan 02) prints a schema by name; today `info --schema` prints the report schema.

Built so far (3.6.0): every output carries `schema_version`; only `check --format json` carries `tool`, `doctor` and
`explain` carry `jccs_version`, the others neither; `report.schema.json` is the only schema file (TODO, OUT-16).
The table gives the shipped versions and keys.

| Command and flag                                  | Schema file                        | `schema_version`                    | Top-level keys after `schema_version`                                                                                                                            | Content owner |
|---------------------------------------------------|------------------------------------|-------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| `check --format json`                             | `report.schema.json`               | 3 (`JSON_SCHEMA_VERSION`)           | `tool`, `run`, `summary`, `diagnostics`, `fixes`, `errors`                                                                                                       | this plan     |
| `watch -f json`                                   | none                               | 3 (`WATCH_JSON_SCHEMA_VERSION`)     | One object per line (NDJSON): `kind` `run` (`run`, `started_at`, `duration_ms`, `changed`, `exit_code`, `new`, `fixed`, `suppressed`, `report`), `error`, `stop` | plan 14       |
| `info --json`                                     | none                               | 2 (`INFO_SCHEMA_VERSION`)           | `name`, `url`, version and build keys, rule counts, `report_schema_versions`; `addons` with addons                                                               | plan 02       |
| `addons --json`                                   | `addons.schema.json` (not written) | 1 (`ADDONS_SCHEMA_VERSION`, 3.0.0)  | `addons[]` (`name`, `version`, `distribution`, `source`, `api`, `state`, `languages`...), `vanilla_languages`; same for `--show`, `--check`                      | plan 18       |
| `stats --json`                                    | none                               | 3 (`STATS_SCHEMA_VERSION`)          | `project`, `source`, `run`, `fail_on`, `totals`, `density`, `fixable`, `sections`, `truncated`                                                                   | plan 13       |
| `score --json`                                    | none                               | 2 (`SCORE_SCHEMA_VERSION`)          | `project`, `source`, `run`, `score`, `grade`, `weighted`, `lines`, `density`, `strict`, `counts`, `trend`...                                                     | plan 13       |
| `history --json`                                  | none                               | 3 (`HISTORY_SCHEMA_VERSION`)        | `project`, `scopes`, `runs[]`; with `--projects`: `projects[]`; with `--forget`: `forgotten[]`                                                                   | plan 13       |
| `doctor --json`                                   | none                               | 3 (`DOCTOR_SCHEMA_VERSION`, 3.6.0)  | `jccs_version`, `root`, `offline`, `groups`, `checks[]`, `summary`, `repairs`                                                                                    | plan 16       |
| `explain --json`                                  | none                               | 3 (`EXPLAIN_SCHEMA_VERSION`)        | `jccs_version`, `query`, `matched_by`, `project`, `explanations[]` (plan 15 §7); `--list --json`: `codes[]` (plan 15 §8)                                         | plan 15       |
| `rule --list`, `--search`, `--show` with `--json` | none                               | 3 (`RULE_JSON_SCHEMA_VERSION`)      | `rules[]`; with `--show`: `rule`                                                                                                                                 | plan 03       |
| `rule --validate --json`                          | none                               | 2 (`RULE_VALIDATE_SCHEMA_VERSION`)  | `path`, `valid`, `problems`, `notes`                                                                                                                             | plan 03       |
| `rule --list-rulesets --json`                     | none                               | 1 (`RULESETS_JSON_SCHEMA_VERSION`)  | `rulesets[]`                                                                                                                                                     | plan 22       |
| `score --shields`                                 | shields.io endpoint schema         | (`schemaVersion` 1, shields format) | `label`, `message`, `color`                                                                                                                                      | plan 13       |

- `history` reads the global store; when it does not exist, `history --json` prints an empty `runs` array, exit 0.
- `stats` reads the snapshot of the last full `check` (plan 13 §4.4, INS-22); without it, it exits 4. `stats --json`
  has `source` `last` and `run` set to the recorded run.
- `score --shields` follows the external shields.io endpoint format; it carries no `tool` block, and `--json` with
  `--shields` is a usage error (plan 13 §7.7, SC1).
- `doctor --json` `status` values are `ok`, `warning`, `error`, `skipped`; since 3.6.0 each check has a `level`
  (`auto`, `confirm`, `hint`, or `null` for `ok` and `skipped`); the exit code follows plan 16.

## 9. Summaries and statistics

- Always in JSON, a subset in text: totals by severity and rule, files scanned, skipped and failed, hidden count,
  counted findings, fixed count, outcome reason.
- `--super-verbose`: per-phase time and per-rule diagnostic count on stderr; per-rule time and files per second are
  not measured yet.
- `--summary-only` reduces any report to its totals: no `diagnostics` and `fixes` entries in JSON, one case per file in
  junit, totals only in text and github.
- Project statistics (density, top files, categories) belong to `jccs stats` (plan 13), not to `check`.

### 9.1 Limits verdict (2.2.0)

When the project sets `[limits]` (plan 05 §4.6), every output except JUnit MUST show the verdict (OUT-17):

| Output       | Form                                                                                                       |
|--------------|------------------------------------------------------------------------------------------------------------|
| text         | `Limits (<name>): ACCEPTED\|REJECTED - fatal 0/0, major 5/0 (findings/tolerated). <name> would reject ...` |
| JSON         | `run.limits` (section 5.1)                                                                                 |
| SARIF        | `runs[0].properties.limits`, same object                                                                   |
| GitHub       | After the summary line: `::error` (rejected) or `::notice` (accepted), `title=<name> limits`               |
| GitHub files | Job summary line `**<name> limits: <status>**`; step output `limits` (`accepted`, `rejected`, `none`)      |
| HTML         | `<p class="outcome ... limits">` with the text line                                                        |
| `--ci`       | One `jccs: limits:` line on stderr (section 10)                                                            |

The text line is printed at every verbosity that prints the result line. The result reason carries the verdict too
(plan 06 §9).

## 10. Machine-readable interfaces for CI

| Interface                                | Output                                                                                                 | Notes                                                       |
|------------------------------------------|--------------------------------------------------------------------------------------------------------|-------------------------------------------------------------|
| `check --format json/sarif/junit/github` | Report                                                                                                 | Plus repeatable `--report` for several artifacts            |
| `check` exit code                        | 0, 84, 1 to 5, 130                                                                                     | Table in plan 02; 5 is `--timeout` (3.6.0)                  |
| `info --json`                            | Version, build, rule counts, report `schema_version`s supported                                        | Preflight                                                   |
| `info --schema`                          | JSON Schema of the report                                                                              | Validate and parse reports                                  |
| `rule --list --json`                     | Rule catalog                                                                                           | Rules and arguments; section 8 lists the other `rule` JSON  |
| `info --check-env`                       | Exit 0 or 4, one line per check                                                                        | Pipeline preflight                                          |
| CI environment extras                    | `$GITHUB_OUTPUT` (`findings`, `counted`, `exit_code`, `exit_reason`, `limits`), `$GITHUB_STEP_SUMMARY` | Written by `integrations/ci` under `--ci` in GitHub Actions |
| `check --ci` limits line                 | `jccs: limits: status=<accepted\|rejected> name="<name>" <sev>=<n>/<max> ...` on stderr                | Only with `[limits]`, whatever the format (OUT-17)          |
| 2.2.0 commands                           | `stats`, `score`, `history`, `doctor`, `explain` with `--json`                                         | Section 8                                                   |

## 11. Output writing rules

- `--output <path>` and each `--report` target are written atomically (temporary file in the same directory, then
  replace), parent directories created (`sources/outputs/report.py:write_atomically`).
- `-` means stdout. Two writers MUST NOT target the same path (plan 02, K9).
- `--report` infers the format from the extension (`.txt`, `.json`, `.xml`, `.sarif`, `.html`, `.htm`) unless a
  `<format>:` prefix names one (`sources/outputs/registry.py:parse_report_target`); another extension is exit 2.
- A failed report write exits 4, after printing the findings summary to stderr, so work is never silently lost.
- Partial runs (timeout, interrupt) MUST write a valid report with `run.status` set accordingly.

## 12. Renderer architecture

- `sources/outputs/registry.py:RENDERERS` maps each `ReportFormat` to a pure function `(ReportView, RenderOptions)
  -> str`; each format lives in `sources/outputs/<format>/renderer.py`.
- `ReportView` (`sources/outputs/report.py`) splits findings from review items and holds the display codes, totals and
  source lines shared by every renderer.
- `RenderOptions` holds `include_timing`, `summary_only`, `max_annotations`; 2.2.0 adds the display options
  (`group_by`, `top`, `explain`, the since-last result).
- Renderers are pure: no I/O, no clock. The check handler writes stdout and files; the coloured grouped terminal view
  is built in `sources/subcommands/check/handler.py` with `TextOptions`.
- The display pipeline of section 4 runs before rendering and produces a new `CheckReport` (as `hide_below` does), so
  renderers receive filtered diagnostics and need no knowledge of the filters.
- Renderers buffer: sorted output needs the full set of diagnostics.

## 13. Testing

- Golden outputs per format for fixed fixtures; JSON validated against `report.schema.json`; SARIF validated against
  the official schema (copy kept for tests only); JUnit validated against an XSD; GitHub command escaping tested with
  hostile messages.
- Determinism: a `--ci` run twice gives byte-identical reports.
- Contract: `info --schema` output equals the shipped schema file; each 2.2.0 JSON output is validated against its
  schema file.
- Display pipeline: `--since-last`, `--group-by`, `--top`, `--explain` never change the exit code; every refusal (K20,
  K21, K22, K30) exits 2 (group `APPLICATION`, plan 11).

## 14. Decisions

| ID       | Topic                | Decision                                                                                      | Status      |
|----------|----------------------|-----------------------------------------------------------------------------------------------|-------------|
| `OUT-01` | v1 formats           | `text`, `json`, `junit`, `sarif`, `github`, plus `html` through `--report` only               | implemented |
| `OUT-02` | JSON structure       | Flat `diagnostics` array plus `summary`, with `schema_version`                                | implemented |
| `OUT-03` | CI reproducibility   | Non-deterministic data only in `run.timing`, omitted under `--ci`                             | implemented |
| `OUT-04` | Colour and glyphs    | Adaptive colour (terminal, `NO_COLOR`, `FORCE_COLOR`, `--no-color`) with ASCII glyph fallback | partial     |
| `OUT-05` | SARIF version        | 2.1.0                                                                                         | implemented |
| `OUT-06` | Extra formats        | `codeclimate`, `checkstyle` (3.8.0), `jsonl`, `markdown` (3.9.0); Epitech log deferred        | partial     |
| `OUT-07` | JUnit mapping        | Suite per file, case per diagnostic, passing `clean` case                                     | implemented |
| `OUT-08` | Contract versioning  | Explicit `schema_version`, additive changes keep it                                           | implemented |
| `OUT-09` | Minimum severity     | Display filter after the outcome; `jccs/*` never hidden; hidden and hidden counted shown      | implemented |
| `OUT-10` | HTML report          | Self-contained page of section 7.1 with embedded JSON                                         | implemented |
| `OUT-11` | Display pipeline     | Outcome, `--min-severity`, `--since-last`, `--group-by`, `--top`, `--explain`, render         | implemented |
| `OUT-12` | Since-last rendering | Only new diagnostics shown; `New: N  Fixed: M`; JSON `summary.since_last`                     | implemented |
| `OUT-13` | Group by             | Text only, `file`, `rule`, `severity`; explicit flag with non-text output is exit 2           | implemented |
| `OUT-14` | Top groups           | Text only, ranked groups, hidden groups line                                                  | implemented |
| `OUT-15` | Explain decoration   | text, json, sarif, html decorated; junit and github ignore it                                 | implemented |
| `OUT-16` | JSON of new commands | One schema file per output in `sources/outputs/json/`, each with its `schema_version`         | accepted    |
| `OUT-17` | Limits verdict       | text line, JSON `run.limits`, SARIF `properties.limits`, GitHub annotation, HTML; not JUnit   | implemented |
| `OUT-18` | Addons in reports    | Section 5.3 additions, only when addons are enabled; JSON keys additive, no version change    | partial     |
| `OUT-19` | SARIF extensions     | One `tool.extensions[]` component per addon, holding its rules                                | implemented |
| `OUT-20` | `addons --json`      | `addons.schema.json`, `ADDONS_SCHEMA_VERSION = 1` (plan 18 §6.2)                              | partial     |

## 15. Risks

| Risk                                       | Mitigation                                                                      |
|--------------------------------------------|---------------------------------------------------------------------------------|
| Report schema churn breaks CI consumers    | Versioned schemas, additive rule, contract tests                                |
| Huge reports (SARIF size, annotation caps) | `--max-annotations` with notice; `--summary-only`; artifacts in CI docs         |
| Colour or Unicode garbage in logs          | Adaptive colour; ASCII fallback                                                 |
| Non-determinism (timing, ordering)         | Determinism test under `--ci`                                                   |
| Renderer duplication                       | Shared `ReportView`, golden tests, small interface                              |
| Display flags read as a change of verdict  | Result line and exit code computed before the pipeline; summary keeps `counted` |

## 16. Invariants and limits

INVARIANT: the exit code is decided before the display pipeline; no display flag changes it (plan 11 tests).
INVARIANT: `--min-severity` never hides a `jccs/*` diagnostic (`engine/api.py:hide_below`).
INVARIANT: two `--ci` runs on identical input give byte-identical reports (`json/renderer.py:json_document`).
INVARIANT: renderers do no I/O and read no clock (`outputs/registry.py:RENDERERS`).
INVARIANT: the default flat text line keeps the format `<path>:<line>:<column>: <severity> [<code>] <message>`.
INVARIANT: without an enabled addon or a skipped language, no report carries the additions of section 5.3
           (`outputs/report.py:ReportView.has_addons`, `languages_shown`; OUT-18, ADD-13).
INVARIANT: the `[limits]` verdict is rendered from `Outcome.limits` only (`engine/outcome.py:limits_payload`,
           `limits_record`, `limits_sentence`; `JT_APPLICATION_JCCS_Check:JT_check_limits_outputs`).
LIMIT:     JUnit carries no limits verdict.
LIMIT:     since 3.3.0 `--min-severity` hides counted diagnostics too; the totals line names them (`(19 counted)`),
           the JSON report has no `hidden_counted` key.
LIMIT:     `--group-by` and `--top` change only the text format; other formats ignore the config key.
LIMIT:     `--since-last` compares with the last full run; a partial run counts only analysed files as fixed.
LIMIT:     the html since-last paragraph appends " (no previous run)" with one space; the text line uses two.
LIMIT:     `errors` is reserved and always empty.
LIMIT:     `--super-verbose` shows per-phase time and per-rule counts, not per-rule time.
TODO:      a `--color auto|always|never` flag (OUT-04, plan 02 gap list); the `check` text output is ASCII only, so it
           needs no glyph fallback.
TODO:      SARIF `external` suppressions for baselines (plan 06) and `fixes[]` once fix edit ranges exist (plan 07).
TODO:      schema files for every JSON output of section 8, and the `tool` block in every output (OUT-16).
TODO:      `addons.schema.json` (OUT-20).
TODO:      declare `tool.addons`, `run.addons`, `run.languages` and `diagnostics[].language` in `report.schema.json`
           (OUT-18).
TODO:      the Epitech-compatible log of OUT-06, after a concrete CI request (`codeclimate`, `checkstyle`, `jsonl` and
`markdown` exist: plans 32 and 36).

## 17. Open questions

1. Should the text format offer an official-checker-compatible line format for students (plan 10, INT-05)?
2. Should `--format` accept several values (`--format text,sarif`) in addition to repeatable `--report`?
3. Is an NDJSON streaming format needed for very large projects, beyond `watch -f json`?
4. Should the `New: N  Fixed: M` line also name the date of the reference run?
5. Should `-s` with `--group-by` or `--top` be refused like `--summary-only` (K21), since nothing is grouped?
