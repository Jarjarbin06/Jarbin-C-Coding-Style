# Report formats

[Documentation](../README.md) › Reference › Report formats

What each report format of `jccs check` contains, field by field for JSON, with a real sample of each. To choose and
write reports in practice, read [Write reports](../guides/reports.md).

## Contents

- [Formats](#formats)
- [Text](#text)
- [JSON](#json)
- [JUnit](#junit)
- [SARIF](#sarif)
- [GitHub](#github)
- [HTML](#html)
- [Addons in reports](#addons-in-reports)
- [Flags that change reports](#flags-that-change-reports)
- [See also](#see-also)

## Formats

| Format   | [`--format`](cli/check.md#--format) | [`--report`](cli/check.md#--report) | Extension inferred | Content                              |
|----------|-------------------------------------|-------------------------------------|--------------------|--------------------------------------|
| `text`   | Yes (default)                       | Yes                                 | `.txt`             | Human-readable lines and totals      |
| `json`   | Yes                                 | Yes                                 | `.json`            | Contract v2, every field below       |
| `junit`  | Yes                                 | Yes                                 | `.xml`             | JUnit XML, one test suite per file   |
| `sarif`  | Yes                                 | Yes                                 | `.sarif`           | SARIF 2.1.0                          |
| `github` | Yes                                 | Yes                                 | -                  | **GitHub Actions** workflow commands |
| `html`   | No                                  | Yes                                 | `.html`, `.htm`    | One self-contained page              |

- `--format` sets what goes to standard output, or to the file of [`--output`](cli/check.md#--output).
- `--report [<format>:]<path>` writes one more file and can be repeated. Without a `<format>:` prefix, the format
  comes from the extension; another extension is a usage error (exit code `2`).
- Every format holds both findings and review items. Review items never count toward failure.
- Since 2.1.0, every format leaves out the diagnostics below [`--min-severity`](cli/check.md#--min-severity) (default
  `minor`), except those that count toward failure and internal `jccs/*` items. Most review items are `info`: the
  samples below that show them use `--min-severity info`.
- Since 2.2.0, with [`--since-last`](cli/check.md#--since-last), every format holds the new findings only; the `text`,
  `json` and `html` formats also give the new and fixed counts.
- Since 3.0.0, every format except `github` names the [ruleset](../guides/selecting-rules.md) of each checked
  language, and machine formats identify rules by their qualified ID: `jccs:epitech/global_scope/trailing_spaces` for
  a built-in rule, `project:<category>/<name>` for a custom rule. Rule codes (`C-G7`) do not change. Makefile findings
  name the rules of the `make` ruleset: `jccs:make/global_scope/file_header` for `C-G1`.
- Since 3.0.0, when the project enables [addons](../guides/addons.md), every format names them, and JSON gives the
  language of each diagnostic: see [Addons in reports](#addons-in-reports). Without an enabled addon, the reports do
  not change.
- Paths in reports are relative to the project root, with `/` separators. Lines and columns start at `1`.

## Text

The default output. On a terminal, findings are grouped by file with the source line and a caret; review items
follow under **To review**.

```bash
jccs check --min-severity info
```

The output looks like this:

```text
src/main.c
  14:13    minor  C-L3:binary_operator  operator '+' must have one space on both sides
            return x+1;
                    ^
  14:16    minor  C-G7  trailing space(s)
            return x+1;
                       ^^^

To review (10):
include/demo.h
  1:1      info   C-O3:logical_entity  Does include/demo.h match a single logical entity, grouping only related functions?
...

Findings by rule:
  C-G7     1  Trailing spaces
  C-L3     1  Spaces

Files analysed: 2  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 10
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

When standard output is not a terminal, with `--ci`, with `--output`, and in `--report text:<path>`, each diagnostic
is one stable line without colour, `<path>:<line>:<column>: <severity> [<code>] <message>`:

```text
src/main.c:14:13: minor [C-L3:binary_operator] operator '+' must have one space on both sides
src/main.c:14:16: minor [C-G7] trailing space(s)
include/demo.h:1:1: info [C-O3:logical_entity] Does include/demo.h match a single logical entity, grouping only related functions? (to review)
...
```

| Part             | Content                                                                     |
|------------------|-----------------------------------------------------------------------------|
| Addons line      | `Addons: <name> <version>, ...`, only when an addon is enabled (3.0.0)      |
| Not checked line | `Not checked: <languages> (...)`, only when addons are disabled (3.0.0)     |
| Rulesets line    | `Rulesets: c=linux`, only when a language uses a non-default ruleset        |
| Findings         | One entry per finding, by file, rule or severity (`--group-by`)             |
| Review items     | Same layout; flat lines end with `(to review)`                              |
| Hidden groups    | With `--top <n>`: `... <k> more <groups> hidden (--top <n>)`                |
| Findings by rule | Code, count and title of each rule with findings, most findings first       |
| Totals line      | Files analysed, findings per severity, review items, hidden diagnostics     |
| Fixed line       | After `--fix`: `Fixed: <n> fix(es) in <m> file(s)`                          |
| New line         | With `--since-last`: `New: <n>  Fixed: <m>`                                 |
| Result line      | `PASSED` or `FAILED`, with the number of counted findings and the threshold |
| Limits line      | With [`[limits]`](configuration-file.md#limits): `ACCEPTED` or `REJECTED`   |

The `Findings by rule` part has one row per code and title: since 3.0.0, the `C-G1` findings of C files and of
Makefiles share one row, although they come from two rules (`jccs:epitech/global_scope/file_header` and
`jccs:make/global_scope/file_header`). The `rule` layout of `--group-by` shows them in two blocks.

When diagnostics are hidden by `--min-severity`, the totals line ends with `Hidden: <n> below <level>`, where
`<level>` is the lowest severity shown. Without `--min-severity info`, the same project gives:

```text
Files analysed: 2  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 10 below minor
```

Since 3.0.0, when a language is checked with another ruleset than its default, a `Rulesets` line comes first, also
with `--summary-only` and `--silent`, but not with `--super-silent`. With `jccs check --ruleset linux`, the same
project gives:

```text
Rulesets: c=linux

src/main.c:14:13: major [CLINUX-L4:binary_operator] operator '+' must have one space on each side
src/main.c:14:16: major [CLINUX-G1] trailing whitespace

Findings by rule:
  CLINUX-G1     1  Trailing whitespace
  CLINUX-L4     1  Spaces

Files analysed: 2  |  Findings: 2 (0 fatal, 2 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 15 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

The 15 hidden diagnostics are the `info` review items of the `linux` ruleset; `--min-severity info` shows them.

`<code>` is the rule code, followed by `:<check>` when the rule has several checks. The verbosity flags
([`--silent`](cli/check.md#--silent) and the others) remove parts of this output.

Since 2.2.0, [`--group-by`](cli/check.md#--group-by) (or `group_by` in `[jccs]`) chooses the blocks, on a terminal
and in flat output alike:

| Layout     | Block header                                | Line in the block                            |
|------------|---------------------------------------------|----------------------------------------------|
| `file`     | The path, on a terminal; none in flat lines | As shown above                               |
| `rule`     | `<code> <qualified rule ID> (<count>)`      | `<path>:<line>:<column> <message>`, indented |
| `severity` | `<severity> (<count>)`, `fatal` to `info`   | `<path>:<line>:<column> [<code>] <message>`  |

Rule blocks come with the most results first; review items follow in their own `To review (<n>):` part, grouped the
same way. [`--top <n>`](cli/check.md#--top) keeps the `<n>` groups with the most counted findings, then the most review
items, then by name. The other parts always count every result. With `jccs check --group-by rule --top 1`:

```text
C-G7 jccs:epitech/global_scope/trailing_spaces (1)
  src/main.c:14:16 trailing space(s)

... 1 more rules hidden (--top 1)
```

Since 2.2.0, with [`--since-last`](cli/check.md#--since-last), the findings and the totals describe the new findings
only, and a line before the result counts them and the fixed ones. It ends with `  (no previous run)` when no
reference run exists:

```text
New: 1  Fixed: 1
Result: FAILED (8 finding(s) >= minor exceeded max_errors 0)
```

Since 2.2.0, when the project sets [`[limits]`](configuration-file.md#limits), the result line ends with the verdict
and a `Limits` line follows it, also with `--summary-only`, `--silent` and `--super-silent`:

```text
Result: FAILED (17 finding(s) >= minor exceeded max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 5/0, minor 12/3))
Limits (Epitech TA): REJECTED - fatal 0/0, major 5/0, minor 12/3 (findings/tolerated). Epitech TA would reject this project: major 5/0, minor 12/3.
```

Each limited severity is written `<severity> <findings>/<tolerated>`, most severe first. Within the limits, the line
reads `ACCEPTED - ...` and ends with `<name> would accept this project.` See
[Compare with grader limits](../guides/limits.md).

Since 2.2.0, [`--explain`](cli/check.md#--explain) (or `explain = true` in `[jccs]`) adds two lines under each shown
diagnostic, indented by 4 spaces: the first sentence of the rule rationale, and the command that explains the code as
printed:

```text
main.c:8:14: minor [C-L3:comma] no space before a comma and one space after it
    why: Uniform spacing lets the eye separate names, operators and punctuation without effort.
    see: jccs explain C-L3:comma
```

## JSON

A single JSON object, contract version `2`, with keys in a fixed order. The JSON Schema (draft 2020-12) is printed by
`jccs info --schema`. New fields can be added without changing `schema_version`: ignore keys you do not know.

Since 3.0.0, `schema_version` is `2`: rule IDs in `diagnostics[].rule`, `summary.by_rule` and `fixes[].rule` are
qualified, and `run.rulesets` is new. **JCCS** 2.x wrote version `1`. `jccs info` lists the versions it writes in
`report_schema_versions`. See [Migrate to JCCS 3](../guides/migrating-to-3.md).

```bash
jccs check --format json --output jccs.json
```

A shortened sample:

```json
{
  "schema_version": 2,
  "tool": {
    "name": "jccs",
    "version": "3.0.0"
  },
  "run": {
...
    "status": "findings",
    "exit_code": 84,
    "exit_reason": "2 finding(s) >= minor exceeded max_errors 0",
    "fail_on": "minor",
    "max_errors": 0,
    "min_severity": "minor",
    "limits": null,
    "rulesets": {
      "c": "jccs:epitech",
      "make": "jccs:make"
    },
    "cache": {
      "enabled": true,
      "directory": "/home/user/project/.JCCS/cache"
    }
  },
  "summary": {
    "files": {
      "scanned": 2,
      "skipped": 0,
      "failed": 0,
      "cache_hits": 2
    },
    "diagnostics": {
      "total": 2,
      "fatal": 0,
      "major": 0,
      "minor": 2,
      "info": 0
    },
    "review": 0,
    "hidden": 10,
    "counted": 2,
    "fixed": 0,
    "fixed_unsafe": 0,
    "by_rule": {
      "jccs:epitech/global_scope/trailing_spaces": 1,
      "jccs:epitech/layout_inside_a_function_scope/spaces": 1
    }
  },
  "diagnostics": [
...
    {
      "rule": "jccs:epitech/global_scope/trailing_spaces",
      "check": "trailing",
      "code": "C-G7",
      "severity": "minor",
      "detection": "automatic",
      "review": false,
      "message": "trailing space(s)",
      "path": "src/main.c",
      "line": 14,
      "column": 16,
      "end_line": 14,
      "end_column": 19,
      "fingerprint": "c959fe739b517c79ecdee0f9d0e595e5",
      "data": {
        "value": "   "
      },
      "suppressed": null,
      "fix": {
        "applicability": "safe",
        "kind": "strip_trailing_whitespace"
      }
    }
  ],
  "fixes": [],
  "errors": []
}
```

### Top level

| Field            | Type    | Content                                                                              |
|------------------|---------|--------------------------------------------------------------------------------------|
| `schema_version` | integer | Always `2` for this contract                                                         |
| `tool`           | object  | `name` (`jccs`) and `version` of **JCCS**; `addons` when an addon is enabled (3.0.0) |
| `run`            | object  | How the run went                                                                     |
| `summary`        | object  | Totals                                                                               |
| `diagnostics`    | array   | Findings and review items                                                            |
| `fixes`          | array   | Fixes applied by `--fix`                                                             |
| `errors`         | array   | Reserved; always empty                                                               |

### `run`

| Field          | Type           | Content                                                                           |
|----------------|----------------|-----------------------------------------------------------------------------------|
| `root`         | string         | Absolute path of the project root                                                 |
| `config`       | string or null | Configuration file used; `null` when none was read                                |
| `status`       | string         | `ok`, `findings` or `error`; the schema also allows `timeout`, `interrupted`      |
| `exit_code`    | integer        | Exit code of the analysis: `0`, `84`, or `1` when a check crashed                 |
| `exit_reason`  | string         | Same text as the result line, e.g. `2 finding(s) >= minor exceeded max_errors 0`  |
| `fail_on`      | string         | Threshold in effect: `info`, `minor`, `major` or `fatal`                          |
| `max_errors`   | integer        | Tolerated counted findings in effect                                              |
| `min_severity` | string         | Lowest severity shown, after lowering to `fail_on`; since 2.1.0                   |
| `limits`       | object or null | Verdict of [`[limits]`](configuration-file.md#limits); `null` without limits      |
| `rulesets`     | object         | Qualified ruleset of each checked language, `{"c": "jccs:linux"}`; since 3.0.0    |
| `addons`       | string         | `disabled` when the project enables addons and the run disables them; since 3.0.0 |
| `languages`    | object         | `checked`, `skipped` and `reason`, only with addons; since 3.0.0                  |
| `cache`        | object         | `enabled` (boolean) and `directory` (absolute path or null); since 2.1.0          |
| `timing`       | object         | `total_ms` and `phases_ms` per phase; left out under `--ci`                       |

`run.exit_code` ignores [`--exit-zero`](cli/check.md#--exit-zero): with that flag, the process exits `0` while the
report still says `84`.

Since 2.2.0, `run.limits` compares the run with the `[limits]` of the project:

```json
"limits": {
  "name": "Epitech TA",
  "status": "rejected",
  "exceeded": [
    "major",
    "minor"
  ],
  "severities": {
    "fatal": {
      "findings": 0,
      "tolerated": 0
    },
    "major": {
      "findings": 5,
      "tolerated": 0
    },
    "minor": {
      "findings": 12,
      "tolerated": 3
    }
  }
}
```

| Field        | Type   | Content                                                                          |
|--------------|--------|----------------------------------------------------------------------------------|
| `name`       | string | `name` of `[limits]`, else `limits`                                              |
| `status`     | string | `accepted` or `rejected`                                                         |
| `exceeded`   | array  | Severities over their limit, most severe first; empty when accepted              |
| `severities` | object | One entry per limited severity: `findings` (counted) and `tolerated` (the limit) |

`run.limits` is `null` when no severity has a limit. It is not in the `required` list of the schema.

`run.rulesets` is always present, even when every language uses its default ruleset. Its keys are the checked
languages, its values qualified ruleset IDs (`<package>:<set>`). A language left out of `languages` in `[jccs]` is not
listed.

`run.cache.enabled` is `false` and `run.cache.directory` is `null` when the cache is off (`--no-cache`,
`cache = false`, or `--ci` without `--cache`). When the cache is on but cannot be opened, `enabled` is `false` and
`directory` names it. See [Speed up checks with the cache](../guides/caching.md).

### `summary`

| Field                                            | Type    | Content                                                         |
|--------------------------------------------------|---------|-----------------------------------------------------------------|
| `files.scanned`                                  | integer | Files analysed                                                  |
| `files.skipped`                                  | integer | Analysed files not loaded (over `max_file_size`)                |
| `files.failed`                                   | integer | Reserved; always `0`                                            |
| `files.cache_hits`                               | integer | Analysed files read from the result cache; since 2.1.0          |
| `diagnostics.total`                              | integer | Findings (review items excluded)                                |
| `diagnostics.fatal`, `.major`, `.minor`, `.info` | integer | Findings per severity                                           |
| `review`                                         | integer | Review items                                                    |
| `hidden`                                         | integer | Diagnostics left out below `run.min_severity`; since 2.1.0      |
| `counted`                                        | integer | Findings that count toward failure with the threshold in effect |
| `fixed`                                          | integer | Fixes applied by `--fix`                                        |
| `fixed_unsafe`                                   | integer | Fixes of `fixed` applied by `--unsafe-fixes`; since 3.0.0       |
| `by_rule`                                        | object  | Findings per qualified rule ID; rules without findings left out |
| `since_last`                                     | object  | With `--since-last` only; since 2.2.0, see below                |

`summary.since_last` is present with [`--since-last`](cli/check.md#--since-last) only, and optional in the schema.
The `diagnostics` array and the totals then hold the new findings only:

```json
"since_last": {
  "reference_run": {
    "id": 17,
    "started_at": "2026-12-10T13:06:13Z",
    "version": "3.0.0",
    "selection_changed": false
  },
  "new": 0,
  "fixed": 0
}
```

| Field                             | Type           | Content                                                                 |
|-----------------------------------|----------------|-------------------------------------------------------------------------|
| `reference_run`                   | object or null | Last recorded full run compared with; `null` when there is none         |
| `reference_run.id`                | integer        | Run ID in the history, as `jccs history` shows it                       |
| `reference_run.started_at`        | string         | Start time of that run, UTC, ISO 8601                                   |
| `reference_run.version`           | string         | **JCCS** version of that run                                            |
| `reference_run.selection_changed` | boolean        | `true` when that run selected other rules, rulesets or files            |
| `new`                             | integer        | Findings shown that the reference run did not have                      |
| `fixed`                           | integer        | Findings of the reference run, at or above `run.min_severity`, now gone |

### `diagnostics[]`

| Field         | Type            | Content                                                                             |
|---------------|-----------------|-------------------------------------------------------------------------------------|
| `rule`        | string          | Qualified rule ID (`jccs:epitech/<category>/<name>`), or an internal `jccs/*` code  |
| `check`       | string or null  | Check ID inside the rule                                                            |
| `code`        | string          | Display code: rule code, plus `:<check>` when the rule has several checks           |
| `severity`    | string          | `info`, `minor`, `major` or `fatal`                                                 |
| `detection`   | string          | `automatic`, `heuristic` or `manual`                                                |
| `review`      | boolean         | `true` for a review item                                                            |
| `message`     | string          | Message, without the leading code                                                   |
| `path`        | string          | File, relative to the root                                                          |
| `language`    | string          | Rule language, with addons only; since 3.0.0                                        |
| `line`        | integer         | Start line                                                                          |
| `column`      | integer         | Start column                                                                        |
| `end_line`    | integer or null | End line, when known                                                                |
| `end_column`  | integer or null | End column, when known                                                              |
| `fingerprint` | string          | Stable identifier of the diagnostic across runs                                     |
| `data`        | object          | Values of the message (`value`, `limit`, `name`, `question`...)                     |
| `suppressed`  | null            | Reserved; always `null`                                                             |
| `fix`         | object or null  | `applicability` (`safe`, `unsafe`) and `kind` of the fixer; `null` when not fixable |
| `explanation` | object          | With `--explain` only: `rationale`, `advice` and `doc`; since 2.2.0                 |

`explanation` is present only with [`--explain`](cli/check.md#--explain) or `explain = true`; without them the key is
left out. The three keys are always present. `rationale` is the full rationale of the rule (string), `advice` how to
fix a finding by hand (string), and `doc` the URL of its reference page, or `null` when the rule has none:

```json
"explanation": {
  "rationale": "Uniform spacing lets the eye separate names, operators and punctuation without effort. One consistent form also makes searching the code easier and avoids diffs that only change whitespace.",
  "advice": "Use a single space around binary operators and after commas and keywords, and none before semicolons or after function names.",
  "doc": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.0.0/docs/reference/rules/epitech/layout.md#c-l3-spaces"
}
```

A built-in rule ID is `<package>:<set>/<category>/<name>`: `jccs:linux/global_scope/trailing_whitespace` for rule
`CLINUX-G1`. A custom rule of the project is `project:<category>/<name>`.

### `fixes[]`

| Field           | Type           | Content                                                        |
|-----------------|----------------|----------------------------------------------------------------|
| `path`          | string         | Fixed file                                                     |
| `rule`          | string         | Qualified rule ID                                              |
| `check`         | string or null | Check ID                                                       |
| `code`          | string         | Rule code, without check                                       |
| `kind`          | string         | Fixer that ran                                                 |
| `line`          | integer        | Line of the fixed finding                                      |
| `applicability` | string         | `safe`, or `unsafe` with `--unsafe-fixes`; since 3.0.0         |

After `jccs check --fix --format json`, the array looks like this:

```json
  "fixes": [
    {
      "path": "src/main.c",
      "rule": "jccs:epitech/global_scope/trailing_spaces",
      "check": "trailing",
      "code": "C-G7",
      "kind": "strip_trailing_whitespace",
      "line": 14,
      "applicability": "safe"
    },
...
  ],
```

## JUnit

JUnit XML for test dashboards. Each analysed file is a `testsuite`; each diagnostic is a `testcase` named
`<code> <line>:<column>`.

| Diagnostic                      | Test case                             |
|---------------------------------|---------------------------------------|
| Counted finding, `fatal`        | `<error>`                             |
| Counted finding, other severity | `<failure>`                           |
| Not counted, or review item     | Passes; the line is in `<system-out>` |
| File without diagnostic         | One passing case named `clean`        |

With `--summary-only`, each file has a single case named `summary`, failed when the file has a counted finding.

Since 3.0.0, each `testsuite` starts with a `<properties>` block that names the ruleset of each checked language:
`<property name="ruleset.<language>" value="<package>:<set>" />`.

```bash
jccs check --min-severity info --report junit:jccs.xml
```

A shortened sample:

```text
<?xml version='1.0' encoding='utf-8'?>
<testsuites name="jccs" tests="12" failures="2" errors="0">
  <testsuite name="include/demo.h" tests="3" failures="0" errors="0" skipped="0">
    <properties>
      <property name="ruleset.c" value="jccs:epitech" />
      <property name="ruleset.make" value="jccs:make" />
    </properties>
    <testcase name="C-O3:logical_entity 1:1" classname="include/demo.h">
      <system-out>include/demo.h:1:1: info [C-O3:logical_entity] Does include/demo.h match a single logical entity, grouping only related functions? (to review)</system-out>
    </testcase>
...
  <testsuite name="src/main.c" tests="9" failures="2" errors="0" skipped="0">
    <properties>
      <property name="ruleset.c" value="jccs:epitech" />
      <property name="ruleset.make" value="jccs:make" />
    </properties>
...
    <testcase name="C-G7 14:16" classname="src/main.c">
      <failure type="C-G7" message="trailing space(s)">src/main.c:14:16: minor [C-G7] trailing space(s)</failure>
    </testcase>
  </testsuite>
</testsuites>
```

## SARIF

SARIF 2.1.0, one run, for code-scanning tools. The output has no timestamp: two runs on the same input give the same
file.

| Element                         | Content                                                                                     |
|---------------------------------|---------------------------------------------------------------------------------------------|
| `tool.driver`                   | `name`, `version`, `informationUri`, and `rules` sorted by rule ID                          |
| `tool.driver.rules[]`           | `id` (qualified rule ID), `name` (code), descriptions, `help`, `helpUri`, `properties`      |
| `tool.extensions[]`             | One per enabled addon: `name`, `version`, `informationUri`, `rules`; since 3.0.0            |
| `results[].ruleId`, `ruleIndex` | Rule of the result                                                                          |
| `results[].rule`                | Addon rule, instead of `ruleIndex`: `id`, `index`, `toolComponent.index`; since 3.0.0       |
| `results[].kind`                | `fail` for a finding, `review` for a review item                                            |
| `results[].level`               | `note` (`info`), `warning` (`minor`), `error` (`major`, `fatal`); `none` for review items   |
| `results[].locations`           | Path relative to `%SRCROOT%`, start and end line and column                                 |
| `results[].partialFingerprints` | `jccs/v1`: the fingerprint of the JSON report                                               |
| `results[].properties`          | `severity`, `code`, `detection`, `counted`, `data`                                          |
| `originalUriBaseIds`            | `%SRCROOT%`: URI of the project root                                                        |
| `invocations[]`                 | `executionSuccessful` (`false` when a check crashed), `exitCode`, `exitCodeDescription`     |
| `properties`                    | `findings`, `review`, `counted`, `fixed`, `severities`, `limits`, `rulesets`                |

`properties.limits` (since 2.2.0) is the same object as [`run.limits`](#run) of the JSON report, or `null`.
`properties.rulesets` (since 3.0.0) is the same object as `run.rulesets`, for example
`{"c": "jccs:epitech", "make": "jccs:make"}`.

`tool.driver.rules` lists the active rules and every rule with a result; each descriptor also has a default level.
Rule `properties` hold `tags`, `category`, `detection` and, since 3.0.0, `ruleset`: the qualified ruleset of a
built-in rule (`jccs:epitech`), or `project` for a custom rule. `help` and `helpUri` come from `rationale` and
`docs_url` of the [rule file](rule-file-format.md#rule).
Since 2.2.0, every built-in rule has a rationale, so `help.text` is filled for each of them.

Since 2.2.0, [`--explain`](cli/check.md#--explain) (or `explain = true` in `[jccs]`) adds `help.markdown` to every
rule descriptor, internal `jccs/*` codes included: the rationale, `**How to fix:**` with the advice, and a line that
names the `jccs explain` command and links to the reference page. `helpUri` then falls back to that reference page
when the rule file has no `docs_url`, and `help.text` holds the rationale as one paragraph:

```json
"help": {
  "text": "Uniform spacing lets the eye separate names, operators and punctuation without effort. One consistent form also makes searching the code easier and avoids diffs that only change whitespace.",
  "markdown": "Uniform spacing lets the eye separate names, operators and punctuation without effort. One consistent form also makes searching the code easier and avoids diffs that only change whitespace.\n\n**How to fix:** Use a single space around binary operators and after commas and keywords, and none before semicolons or after function names.\n\nSee `jccs explain C-L3` or [the reference](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.0.0/docs/reference/rules/epitech/layout.md#c-l3-spaces)."
},
"helpUri": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.0.0/docs/reference/rules/epitech/layout.md#c-l3-spaces"
```

```bash
jccs check --report sarif:jccs.sarif
```

The descriptor of rule `C-G7`, in `tool.driver.rules`:

```json
{
  "id": "jccs:epitech/global_scope/trailing_spaces",
  "name": "C-G7",
  "shortDescription": {
    "text": "Trailing spaces"
  },
...
  "defaultConfiguration": {
    "level": "warning"
  },
  "properties": {
    "tags": [],
    "category": "global_scope",
    "detection": "automatic",
    "ruleset": "jccs:epitech"
  }
}
```

One result of the report:

```json
{
  "ruleId": "jccs:epitech/global_scope/trailing_spaces",
  "ruleIndex": 29,
  "kind": "fail",
  "level": "warning",
  "message": {
    "text": "C-G7: trailing space(s)"
  },
  "locations": [
    {
      "physicalLocation": {
        "artifactLocation": {
          "uri": "src/main.c",
          "uriBaseId": "%SRCROOT%"
        },
        "region": {
          "startLine": 14,
          "startColumn": 16,
          "endLine": 14,
          "endColumn": 19
        }
      }
    }
  ],
  "partialFingerprints": {
    "jccs/v1": "c959fe739b517c79ecdee0f9d0e595e5"
  },
  "properties": {
    "severity": "minor",
    "code": "C-G7",
    "detection": "automatic",
    "counted": true,
    "data": {
      "value": "   "
    }
  }
}
```

## GitHub

**GitHub Actions** workflow commands: one annotation per diagnostic, most severe first, then one summary line, then
one limits annotation when the project sets [`[limits]`](configuration-file.md#limits).

| Diagnostic                 | Command     | Title                |
|----------------------------|-------------|----------------------|
| `major` or `fatal` finding | `::error`   | `<code>`             |
| `minor` finding            | `::warning` | `<code>`             |
| `info` finding             | `::notice`  | `<code>`             |
| Review item                | `::notice`  | `<code> (to review)` |

- Properties are `file`, `line`, `col`, and `endLine`, `endColumn` when known.
- `%` and line breaks are escaped; in properties, `:` and `,` too.
- With [`--max-annotations`](cli/check.md#--max-annotations), the extra diagnostics are left out and one `::notice`
  says how many.
- Without it, every diagnostic is emitted; past 50, a `::notice` says that **GitHub** displays only 50 per job.

```bash
jccs check --format github --min-severity info
```

The output looks like this:

```text
::warning file=src/main.c,line=14,col=13,endLine=14,endColumn=14,title=C-L3%3Abinary_operator::operator '+' must have one space on both sides
::warning file=src/main.c,line=14,col=16,endLine=14,endColumn=19,title=C-G7::trailing space(s)
::notice file=include/demo.h,line=1,col=1,title=C-O3%3Alogical_entity (to review)::Does include/demo.h match a single logical entity, grouping only related functions?
...
jccs: 2 finding(s) (0 fatal, 0 major, 2 minor, 0 info), 10 to review; 2 finding(s) >= minor exceeded max_errors 0
```

Since 2.2.0, with limits, the summary line ends with the verdict and an annotation follows it: `::error` when the
project is rejected, `::notice` when it is accepted, titled `<name> limits`:

```text
jccs: 17 finding(s) (0 fatal, 5 major, 12 minor, 0 info), 0 to review; 17 finding(s) >= minor exceeded max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 5/0, minor 12/3)
::error title=Epitech TA limits::Epitech TA would reject this project: major 5/0, minor 12/3. Findings/tolerated: fatal 0/0, major 5/0, minor 12/3.
```

With [`--ci`](cli/check.md#--ci) inside **GitHub Actions** (`GITHUB_ACTIONS=true`), `github` is the default format,
and **JCCS** also appends a job summary to `$GITHUB_STEP_SUMMARY` and step outputs to `$GITHUB_OUTPUT`:

| Step output   | Content                                   |
|---------------|-------------------------------------------|
| `findings`    | `summary.diagnostics.total` of the report |
| `counted`     | Findings counted toward failure           |
| `exit_code`   | Exit code of the analysis                 |
| `exit_reason` | Text of the result line                   |
| `limits`      | `accepted`, `rejected` or `none`          |

The job summary is a **Markdown** heading `jccs: passed` or `jccs: failed`, the result text, a totals table, a
`**<name> limits: accepted**` or `**<name> limits: rejected**` line when the project sets limits, and a table of
findings per rule. Since 3.0.0, an `Addons: <name> <version>` line follows the totals table when an addon is
enabled. The `limits` output is since 2.2.0. A file that cannot be written gives a warning on standard error; the
exit code does not change. See [Environment variables](environment-variables.md).

## HTML

One self-contained page to open in a browser. Its style and script are inline: it loads nothing from the network and
opens from disk. Only `--report` writes it.

```bash
jccs check --report html:jccs.html
```

| Part    | Content                                                                                       |
|---------|-----------------------------------------------------------------------------------------------|
| Header  | `PASSED` or `FAILED` badge, project root, **JCCS** version, files analysed, rulesets, addons  |
| Summary | One card per count (findings, each severity, review items, fixes), a severity bar, the result |
| By rule | Code, title, worst severity and number of findings of each rule; sortable by any column       |
| Fixes   | With `--fix`: the fixes applied, in one dropdown per file                                     |
| Items   | Every finding and review item, in one dropdown per file                                       |
| Data    | The JSON report, embedded in `<script type="application/json" id="jccs-report">`              |

Since 3.0.0, the header ends with the ruleset of each checked language, `rulesets c: jccs:linux`, and each item
carries a `data-ruleset` attribute: the qualified ruleset of its rule, or `project` for a custom rule.

Since 2.2.0, with [`[limits]`](configuration-file.md#limits), a second paragraph under the result gives the same
`Limits (<name>): ACCEPTED` or `REJECTED` text as the text format.

Since 2.2.0, with [`--since-last`](cli/check.md#--since-last), a paragraph under the result gives
`New: <n>  Fixed: <m>`, followed by `(no previous run)` when no reference run exists, and the items are the new
findings only.

Under the result, the thresholds line gives `fail_on`, `max_errors` and, since 2.1.0, the lowest severity shown:
`Fails on minor and above, 0 tolerated. Shows minor and above, 10 hidden.` The hidden count is left out when nothing
is hidden.

Each item shows its severity, code, location, message, and whether it is a review item or counts toward failure. Its
**Source and rule** dropdown shows the source lines around the location, with a caret under the column, and the
title, summary and rationale of the rule. Since 2.2.0, every built-in rule has a rationale.

Since 2.2.0, with [`--explain`](cli/check.md#--explain) (or `explain = true` in `[jccs]`), each item also gets a
closed **Why this matters** dropdown, whose title shows the first sentence of the rationale. It holds the full
rationale, **How to fix** with the advice, **Learn more** with the `jccs explain <code>` command and a **Copy** button
for it, and a link to the reference page. The **Source and rule** dropdown then leaves out its **Why** entry.

The page works without JavaScript: every file dropdown is open. With JavaScript, it adds these controls:

| Control          | Effect                                                                               |
|------------------|--------------------------------------------------------------------------------------|
| Search           | Keeps the items whose path, code, rule title, message or severity contain the text   |
| Severity         | One check box per severity present in the report                                     |
| Show             | Findings and review items, findings only, or review items only                       |
| Language         | Every language, or one; only with addons and items of several languages (3.0.0)      |
| Ruleset          | Every ruleset, or one; only when the items come from more than one ruleset (3.0.0)   |
| Group by         | One dropdown per file, one per rule, or a flat list                                  |
| Expand, Collapse | Opens or closes every dropdown                                                       |
| Summary cards    | Show only the items of that card                                                     |
| Rule codes       | Group by rule and show only the items of that rule                                   |
| Copy             | Copies the `path:line:column` of an item, or its `jccs explain` command              |
| Theme            | Switches between the system theme, light and dark; the choice is kept in the browser |
| Download JSON    | Saves the embedded JSON report as `jccs-report.json`                                 |

Press <kbd>/</kbd> to go to the search field and <kbd>Esc</kbd> to clear it. Printing the page opens every dropdown.
With `--summary-only`, the page has no item list.

## Addons in reports

Since 3.0.0, a run with an enabled [addon](../guides/addons.md) names it in every format. Without an enabled addon,
none of these keys, lines or attributes appear, so the reports of a project without addons do not change.

| Format | With an enabled addon                                                                        |
|--------|----------------------------------------------------------------------------------------------|
| text   | `Addons: <name> <version>, ...` before the findings                                          |
| JSON   | `tool.addons`, `run.languages`, `diagnostics[].language`; `schema_version` stays `2`         |
| JUnit  | One `<property name="addon.<name>" value="<version>" />` per addon, after the rulesets       |
| SARIF  | One `tool.extensions[]` component per addon, holding the rules of that addon                 |
| GitHub | Annotations unchanged; the job summary has an `Addons:` line                                 |
| HTML   | `addons <name> <version>` in the header, `data-language` on each item, a **Language** filter |

With an addon `sample` that checks `*.sample` files, `jccs check --ci` gives:

```text
Addons: sample 1.0.0

scripts/build.sample:1:1: minor [FL-L1:marker] marker
scripts/build.sample:1:11: minor [FL-L1:width] line is 25 columns long (max 10)
src/main.c:1:1: minor [C-G1:c_header] missing or invalid standard header

Findings by rule:
  FL-L1     2  Marker
  C-G1      1  File header

Files analysed: 2  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

In JSON, `tool.addons` gives the name, version and API version of each addon, `run.languages` the checked languages,
and each diagnostic its `language`, right after `path`:

```json
"tool": {
  "name": "jccs",
  "version": "3.0.0",
  "addons": [
    {
      "name": "sample",
      "version": "1.0.0",
      "api": "1.0"
    }
  ]
},
...
"languages": {
  "checked": [
    "c",
    "make",
    "sample"
  ],
  "skipped": [],
  "reason": null
},
...
"path": "scripts/build.sample",
"language": "sample",
```

In SARIF, the rules of an addon move from `tool.driver.rules` to its extension, and their results reference it:

```json
"extensions": [
  {
    "name": "sample",
    "version": "1.0.0",
    "informationUri": "https://example.org/jccs-sample",
    "rules": [
      {
        "id": "sample:samplelang/lines/marker",
        "name": "FL-L1",
        ...
      }
    ]
  }
]
```

```json
"rule": {
  "id": "sample:samplelang/lines/marker",
  "index": 0,
  "toolComponent": {
    "index": 0
  }
}
```

`informationUri` is the homepage of the addon, left out when the addon has none.

With [`--no-addons`](cli/global.md#--no-addons) or `JCCS_DISABLE_ADDONS=1`, in a project that enables addons, the
reports say that addons are disabled, and the run is not written to the [history](../guides/history.md):

| Format | With disabled addons                                                                     |
|--------|------------------------------------------------------------------------------------------|
| text   | `Addons: disabled (--no-addons)`, then `Not checked: <languages> (...)` when one is left |
| JSON   | `run.addons` is `disabled`; `run.languages` names the skipped languages and the reason   |
| JUnit  | `<property name="addons" value="disabled" />`                                            |
| SARIF  | `properties.addons` is `disabled`                                                        |
| GitHub | The job summary has an `Addons: disabled` line                                           |
| HTML   | `addons disabled` in the header                                                          |

With `jccs --no-addons check --ci --format json`, the same project gives:

```json
"rulesets": {
  "c": "jccs:epitech",
  "make": "jccs:make"
},
"addons": "disabled",
"languages": {
  "checked": [
    "c",
    "make"
  ],
  "skipped": [],
  "reason": "--no-addons"
},
```

## Flags that change reports

| Flag                                                  | Effect on reports                                                                             |
|-------------------------------------------------------|-----------------------------------------------------------------------------------------------|
| [`--summary-only`](cli/check.md#--summary-only)       | Text and GitHub: totals only; JSON: empty `diagnostics` and `fixes`; JUnit: one case per file |
| [`--ci`](cli/check.md#--ci)                           | No colour, flat text, no `run.timing`, no cache: reports are byte-identical between runs      |
| [`--cache`](cli/check.md#--cache)                     | JSON and HTML: `run.cache` names the directory; `summary.files.cache_hits` varies by run      |
| [`--no-cache`](cli/check.md#--no-cache)               | JSON: `run.cache.enabled` is `false`, `summary.files.cache_hits` is `0`                       |
| [`--max-annotations`](cli/check.md#--max-annotations) | GitHub format: at most that many annotations                                                  |
| [`--fix`](cli/check.md#--fix)                         | Reports describe the files after the fix; `fixes` and `fixed` are filled                      |
| [`--diff`](cli/check.md#--diff)                       | With `--fix`: standard output is the diff; `--report` files describe the files before the fix |
| [`--no-color`](cli/global.md#--no-color)              | Text format without colour                                                                    |
| [`--min-severity`](cli/check.md#--min-severity)       | Every format: diagnostics below the level are left out; `run.min_severity`, `summary.hidden`  |
| [`--explain`](cli/check.md#--explain)                 | Text: `why:`, `see:`; JSON: `explanation`; SARIF: `help.markdown`; HTML: Why this matters     |
| [`--ruleset`](cli/check.md#--ruleset)                 | Rules and codes of that set; text: `Rulesets` line; `run.rulesets` and its equivalents        |
| [`--no-addons`](cli/global.md#--no-addons)            | Addon languages not checked; every format says that addons are disabled                       |

Under `--ci`, a project with limits also gets one `jccs: limits: status=<accepted|rejected> ...` line on standard
error, whatever the format: see [Compare with grader limits](../guides/limits.md#detect-the-verdict-in-ci).

`jccs test` has its own `text`, `json` and `junit` reports: see [`jccs test`](cli/test.md#--format).

## See also

- [Write reports](../guides/reports.md): pick formats and files for a local run or a pipeline
- [GitHub Actions](../integrations/ci-github.md): annotations, job summary and SARIF upload in a workflow
- [`jccs check`](cli/check.md): `--format`, `--report` and `--output`
- [Exit codes](exit-codes.md): what `run.exit_code` and `run.status` mean
