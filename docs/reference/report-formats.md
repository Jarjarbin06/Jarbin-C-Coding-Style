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
- [Code Climate](#code-climate)
- [Checkstyle](#checkstyle)
- [JSON Lines](#json-lines)
- [Markdown](#markdown)
- [Review](#review)
- [Addons in reports](#addons-in-reports)
- [Suppressions in reports](#suppressions-in-reports)
- [Baseline and changed lines in reports](#baseline-and-changed-lines-in-reports)
- [Flags that change reports](#flags-that-change-reports)
- [See also](#see-also)

## Formats

| Format        | [`--format`](cli/check.md#--format) | [`--report`](cli/check.md#--report) | Extension inferred | Content                                  |
|---------------|-------------------------------------|-------------------------------------|--------------------|------------------------------------------|
| `text`        | Yes (default)                       | Yes                                 | `.txt`             | Human-readable lines and totals          |
| `json`        | Yes                                 | Yes                                 | `.json`            | Contract v4, every field below           |
| `junit`       | Yes                                 | Yes                                 | `.xml`             | JUnit XML, one test suite per file       |
| `sarif`       | Yes                                 | Yes                                 | `.sarif`           | SARIF 2.1.0                              |
| `github`      | Yes                                 | Yes                                 | -                  | **GitHub Actions** workflow commands     |
| `html`        | No                                  | Yes                                 | `.html`, `.htm`    | One self-contained page                  |
| `codeclimate` | Yes                                 | Yes                                 | -                  | **GitLab** Code Quality; since 3.8.0     |
| `checkstyle`  | Yes                                 | Yes                                 | -                  | Checkstyle XML; since 3.8.0              |
| `jsonl`       | Yes                                 | Yes                                 | `.jsonl`           | JSON Lines, one line each; since 3.9.0   |
| `markdown`    | Yes                                 | Yes                                 | `.md`              | Result and table of findings; since 3.9.0|
| `review`      | No                                  | Yes                                 | -                  | Fix suggestions for a review; since 3.9.0|

- `--format` sets what goes to standard output, or to the file of [`--output`](cli/check.md#--output).
- `--report [<format>:]<path>` writes one more file and can be repeated. Without a `<format>:` prefix, the format
  comes from the extension; another extension is a usage error (exit code `2`). `codeclimate` and `checkstyle` have no
  extension of their own: name them, as in `--report codeclimate:gl-code-quality.json`.
- Every format holds both findings and review items. Review items never count toward failure.
- Since 2.1.0, every format leaves out the diagnostics below [`--min-severity`](cli/check.md#--min-severity) (default
  `minor`), except internal `jccs/*` items; since 3.3.0, also those that count toward failure. Most review items are
  `info`: the samples below that show them use `--min-severity info`.
- Since 2.2.0, with [`--since-last`](cli/check.md#--since-last), every format holds the new findings only; the `text`,
  `json` and `html` formats also give the new and fixed counts.
- Since 3.0.0, every format except `github` names the [ruleset](../guides/selecting-rules.md) of each checked
  language, and machine formats identify rules by their qualified ID: `jccs:epitech/global_scope/trailing_spaces` for
  a built-in rule, `project:<category>/<name>` for a custom rule. Rule codes (`C-G7`) do not change. Makefile findings
  name the rules of the `make` ruleset: `jccs:make/global_scope/file_header` for `C-G1`.
- Since 3.0.0, when the project enables [addons](../guides/addons.md), every format names them, and JSON gives the
  language of each diagnostic: see [Addons in reports](#addons-in-reports). Without an enabled addon, the reports do
  not change.
- Since 3.5.0, findings that an [inline directive](../guides/suppressing-findings.md) suppresses never count, and
  every format reports them in its own way: see [Suppressions in reports](#suppressions-in-reports).
- Since 3.8.0, with [`--baseline`](cli/check.md#--baseline) or
  [`--changed-lines`](cli/check.md#--changed-lines), every format holds the findings left after the filter: see
  [Baseline and changed lines in reports](#baseline-and-changed-lines-in-reports).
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
| Suppressed part  | With `--show-suppressed`: `Suppressed findings (<n>):` and one line each    |
| Findings by rule | Code, count and title of each rule with findings, most findings first       |
| Totals line      | Files analysed (other files apart), findings, review items, hidden ones     |
| Suppressed line  | `Suppressed: <n> inline (...)`, only when the run has suppressions (3.5.0)  |
| Fixed line       | After `--fix`: `Fixed: <n> fix(es) in <m> file(s)`                          |
| New line         | With `--since-last`: `New: <n>  Fixed: <m>`                                 |
| Result line      | `PASSED` or `FAILED`, with the number of counted findings and the threshold |
| Limits line      | With [`[limits]`](configuration-file.md#limits): `ACCEPTED` or `REJECTED`   |

The `Findings by rule` part has one row per code and title: since 3.0.0, the `C-G1` findings of C files and of
Makefiles share one row, although they come from two rules (`jccs:epitech/global_scope/file_header` and
`jccs:make/global_scope/file_header`). The `rule` layout of `--group-by` shows them in two blocks.

When diagnostics are hidden by `--min-severity`, the totals line ends with `Hidden: <n> below <level>`, where
`<level>` is the lowest severity shown, followed by `(<k> counted)` when `<k>` of them count toward failure. Without
`--min-severity info`, the same project gives:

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

Since 3.5.0, when an [inline directive](../guides/suppressing-findings.md) suppresses a finding, a `Suppressed` line
follows the totals line, also with `--summary-only` and `--silent`. Suppressed findings are in none of the other
parts or counts. The line adds the directive diagnostics when there are some: `unused directives: <n>`,
`invalid: <n>`, `ignored: <n>`. With a directive that suppresses nothing, `jccs check --ci` ends with:

```text
Files analysed: 1  |  Findings: 1 (0 fatal, 0 major, 0 minor, 1 info)  |  To review: 0  |  Hidden: 4 below minor
Suppressed: 2 inline (unused directives: 1)
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

With [`--show-suppressed`](cli/check.md#--show-suppressed), a `Suppressed findings` part follows the findings: one
flat line per suppressed finding, then the form and scope of its directive, the directive line and the reason, in
brackets. `jccs check --show-suppressed` gives:

```text
Suppressed findings (2):
src/table.c:9:1: info [C-F2:meaning] Does the name 'lookupValue' define the task the function executes, in English? (to review)  [jccs next line, line 8: name of the specification]
src/table.c:9:12: minor [C-F2:snake_case] function name 'lookupValue' is not in snake_case  [jccs next line, line 8: name of the specification]

Files analysed: 1  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Suppressed: 2 inline
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

The part lists every suppressed finding, also those below `--min-severity`. With `--since-last`, the `New` line ends
with `  Suppressed: <n>` when findings of the reference run are now suppressed: they are not counted as fixed.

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

A single JSON object, contract version `4`, with keys in a fixed order. The JSON Schema (draft 2020-12) is printed by
`jccs info --schema`. `jccs info` lists the versions it writes in `report_schema_versions`.

Since 3.8.0, `schema_version` changes once per release that changes the contract: a new key, a key that changes
meaning or becomes required. Still ignore the keys you do not know: a reader of version `3` reads version `4` that way.

| `schema_version` | Written by               | Change                                                               |
|-----------------:|--------------------------|----------------------------------------------------------------------|
| `1`              | **JCCS** 2.x             | First contract                                                       |
| `2`              | **JCCS** 3.0.0 to 3.4.x  | Qualified rule IDs, `run.rulesets`                                   |
| `3`              | **JCCS** 3.5.0 to 3.7.x  | `run.suppressions`, `summary.suppressed`, `diagnostics[].suppressed` |
| `4`              | **JCCS** 3.8.0 and later | `summary.baseline`, `summary.changed_lines`                          |

From version `1` to `2`, see [Migrate to JCCS 3](../guides/migrating-to-3.md). A tool that reads version `2` reads
version `3` when it ignores unknown keys and treats a `diagnostics[].suppressed` object as "this finding does not
count". Without `--show-suppressed`, every listed diagnostic has `"suppressed": null`, as in version `2`.

```bash
jccs check --ci --show-suppressed --format json
```

A shortened sample, for a project with one directive that suppresses two diagnostics:

```json
{
  "schema_version": 4,
...
  "run": {
...
    "status": "ok",
    "exit_code": 0,
    "exit_reason": "0 finding(s) >= minor within max_errors 0",
    "fail_on": "minor",
    "max_errors": 0,
    "min_severity": "minor",
    "limits": null,
    "rulesets": {
      "c": "jccs:epitech",
      "make": "jccs:make"
    },
    "suppressions": {
      "policy": "allow",
      "native": "all",
      "honoured": true
    },
    "cache": {
      "enabled": false,
      "directory": null
    }
  },
  "summary": {
    "files": {
      "scanned": 1,
      "skipped": 0,
      "failed": 0,
      "cache_hits": 0
    },
    "diagnostics": {
      "total": 0,
      "fatal": 0,
      "major": 0,
      "minor": 0,
      "info": 0
    },
    "review": 0,
    "hidden": 4,
    "counted": 0,
    "fixed": 0,
    "fixed_unsafe": 0,
    "by_rule": {},
    "suppressed": {
      "total": 2,
      "by_form": {
        "jccs": 2
      },
      "unused": 0,
      "invalid": 0,
      "ignored": 0
    }
  },
  "diagnostics": [
...
    {
      "rule": "jccs:epitech/functions/naming_functions",
      "check": "snake_case",
      "code": "C-F2:snake_case",
      "severity": "minor",
      "detection": "automatic",
      "review": false,
      "message": "function name 'lookupValue' is not in snake_case",
      "path": "src/table.c",
      "line": 9,
      "column": 12,
      "end_line": 9,
      "end_column": 23,
      "fingerprint": "d9aa8d0b519f283abd8eb561caee0da9",
      "data": {
        "class": "function",
        "expected": "matching [a-z0-9_]+",
        "value": "lookupValue"
      },
      "suppressed": {
        "kind": "inline",
        "form": "jccs",
        "scope": "next_line",
        "line": 8,
        "column": 4,
        "reason": "name of the specification"
      },
      "fix": {
        "applicability": "unsafe",
        "kind": "rename_identifier"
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
| `schema_version` | integer | `4` for this contract (since 3.8.0; `3` from 3.5.0 to 3.7.x)                         |
| `tool`           | object  | `name` (`jccs`) and `version` of **JCCS**; `addons` when an addon is enabled (3.0.0) |
| `run`            | object  | How the run went                                                                     |
| `summary`        | object  | Totals                                                                               |
| `diagnostics`    | array   | Findings and review items                                                            |
| `fixes`          | array   | Fixes applied by `--fix`                                                             |
| `errors`         | array   | Reserved; always empty                                                               |

### `run`

| Field          | Type           | Content                                                                                                            |
|----------------|----------------|--------------------------------------------------------------------------------------------------------------------|
| `root`         | string         | Absolute path of the project root                                                                                  |
| `config`       | string or null | Configuration file used; `null` when none was read                                                                 |
| `status`       | string         | `ok`, `findings`, `error`, or `timeout` when `--timeout` cut the run (3.6.0); the schema also allows `interrupted` |
| `exit_code`    | integer        | Exit code of the analysis: `0`, `84`, or `1` when a check crashed                                                  |
| `exit_reason`  | string         | Same text as the result line, e.g. `2 finding(s) >= minor exceeded max_errors 0`                                   |
| `fail_on`      | string         | Threshold in effect: `info`, `minor`, `major` or `fatal`                                                           |
| `max_errors`   | integer        | Tolerated counted findings in effect                                                                               |
| `min_severity` | string         | Lowest severity shown; since 2.1.0                                                                                 |
| `limits`       | object or null | Verdict of [`[limits]`](configuration-file.md#limits); `null` without limits                                       |
| `rulesets`     | object         | Qualified ruleset of each checked language, `{"c": "jccs:linux"}`; since 3.0.0                                     |
| `addons`       | string         | `disabled` when the project enables addons and the run disables them; since 3.0.0                                  |
| `languages`    | object         | `checked`, `skipped` and `reason`, only with addons; since 3.0.0                                                   |
| `suppressions` | object         | Inline suppression settings: `policy`, `native`, `honoured`; since 3.5.0                                           |
| `cache`        | object         | `enabled` (boolean) and `directory` (absolute path or null); since 2.1.0                                           |
| `timing`       | object         | `total_ms` and `phases_ms` per phase; left out under `--ci`                                                        |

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

Since 3.5.0, `run.suppressions` is always present. It says which [inline directives](../guides/suppressing-findings.md)
the run honours:

| Field      | Type            | Content                                                                 |
|------------|-----------------|-------------------------------------------------------------------------|
| `policy`   | string          | `policy` of `[suppressions]`: `allow`, `require-reason` or `forbid`     |
| `native`   | array or string | Tools whose native comments are honoured, sorted (`["noqa"]`), or `all` |
| `honoured` | boolean         | `false` under `--no-suppressions`: no directive is honoured             |

`policy` and `native` come from [`[suppressions]`](configuration-file.md#suppressions).

`run.cache.enabled` is `false` and `run.cache.directory` is `null` when the cache is off (`--no-cache`,
`cache = false`, or `--ci` without `--cache`). When the cache is on but cannot be opened, `enabled` is `false` and
`directory` names it. See [Speed up checks with the cache](../guides/caching.md).

### `summary`

| Field                                            | Type    | Content                                                         |
|--------------------------------------------------|---------|-----------------------------------------------------------------|
| `files.scanned`                                  | integer | Files analysed, other files of the context included             |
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
| `suppressed`                                     | object  | Suppressed diagnostics and directive diagnostics; since 3.5.0   |
| `since_last`                                     | object  | With `--since-last` only; since 2.2.0, see below                |
| `baseline`                                       | object  | With a baseline only; since 3.8.0, see below                    |
| `changed_lines`                                  | object  | With `--changed-lines` only; since 3.8.0, see below             |

`summary.suppressed` is always present. Suppressed diagnostics are in none of the other counts: `diagnostics`,
`review`, `hidden`, `counted` and `by_rule` count the diagnostics that are not suppressed.

| Field     | Type    | Content                                                                                  |
|-----------|---------|------------------------------------------------------------------------------------------|
| `total`   | integer | Diagnostics an inline directive suppresses, below `run.min_severity` included            |
| `by_form` | object  | The same, per directive form: `jccs`, or the tool of a native comment (`noqa`, `eslint`) |
| `unused`  | integer | `jccs/unused-suppression` diagnostics: selectors that match nothing in their scope       |
| `invalid` | integer | `jccs/invalid-suppression` diagnostics: malformed directives, unknown rules              |
| `ignored` | integer | `jccs/ignored-suppression` diagnostics: directives recognised and not honoured           |

Under `--no-suppressions`, every count is `0`.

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

Since 3.8.0, `summary.baseline` is present when a [baseline](../guides/adopting.md#hide-the-known-findings) applies
(`--baseline` or `[jccs] baseline`), and `summary.changed_lines` with
[`--changed-lines`](cli/check.md#--changed-lines). Both are optional in the schema. With both, `jccs check --baseline
.JCCS/baseline.json --changed-lines HEAD --format json --summary-only` gives:

```json
"baseline": {
  "path": ".JCCS/baseline.json",
  "hidden": 3,
  "fixed": 1
},
"changed_lines": {
  "ref": "HEAD",
  "files": 1,
  "lines": 6,
  "hidden": 5
}
```

| Field                  | Type    | Content                                                                                 |
|------------------------|---------|-----------------------------------------------------------------------------------------|
| `baseline.path`        | string  | The baseline file, as given                                                             |
| `baseline.hidden`      | integer | Findings of the run hidden because the file lists them                                  |
| `baseline.fixed`       | integer | Entries of the file that match no finding of the analysed files and rules               |
| `changed_lines.ref`    | string  | The git reference, or `:staged`                                                         |
| `changed_lines.files`  | integer | Files with an added or changed line                                                     |
| `changed_lines.lines`  | integer | Added or changed lines                                                                  |
| `changed_lines.hidden` | integer | Findings left out because their span overlaps no changed line                           |

Hidden findings are in none of the other counts, and not in `diagnostics`.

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
| `language`    | string          | Rule language, with addons only; `""` for kind `other` files; since 3.0.0           |
| `line`        | integer         | Start line                                                                          |
| `column`      | integer         | Start column                                                                        |
| `end_line`    | integer or null | End line, when known                                                                |
| `end_column`  | integer or null | End column, when known                                                              |
| `fingerprint` | string          | Stable identifier of the diagnostic across runs                                     |
| `data`        | object          | Values of the message (`value`, `limit`, `name`, `question`...)                     |
| `suppressed`  | object or null  | The directive that suppresses the diagnostic, else `null`; since 3.5.0, see below   |
| `fix`         | object or null  | `applicability` (`safe`, `unsafe`) and `kind` of the fixer; `null` when not fixable |
| `explanation` | object          | With `--explain` only: `rationale`, `advice` and `doc`; since 2.2.0                 |

Since 3.9.1, a diagnostic on a file that no language checks (a `README.md`, a text file) has an empty `language`, not
the language of its rule. A file-level diagnostic (line `1`, column `1`, no end, about the whole file) has a
`fingerprint` built from its rule and its path only, so text added at the top of the file keeps it; other
fingerprints also use the text of the line. Baselines, `--since-last` and the history match by fingerprint.

`explanation` is present only with [`--explain`](cli/check.md#--explain) or `explain = true`; without them the key is
left out. The three keys are always present. `rationale` is the full rationale of the rule (string), `advice` how to
fix a finding by hand (string), and `doc` the URL of its reference page, or `null` when the rule has none:

```json
"explanation": {
  "rationale": "Uniform spacing lets the eye separate names, operators and punctuation without effort. One consistent form also makes searching the code easier and avoids diffs that only change whitespace.",
  "advice": "Use a single space around binary operators and after commas and keywords, and none before semicolons or after function names.",
  "doc": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.7.0/docs/reference/rules/epitech/layout.md#c-l3-spaces"
}
```

Since 3.5.0, suppressed diagnostics are in the `diagnostics` array only with
[`--show-suppressed`](cli/check.md#--show-suppressed), sorted with the others; their `suppressed` object describes the
directive. Every other diagnostic has `"suppressed": null`.

| Field    | Type    | Content                                                                  |
|----------|---------|--------------------------------------------------------------------------|
| `kind`   | string  | `inline`; the schema also allows `baseline`, unused (see below)          |
| `form`   | string  | `jccs` for a `jccs:` comment, else the tool of a native comment (`noqa`) |
| `scope`  | string  | `line`, `next_line`, `block` or `file`                                   |
| `line`   | integer | Line of the directive                                                    |
| `column` | integer | Column of the directive                                                  |
| `reason` | string  | Text after `--` in the directive; `""` without a reason                  |

Findings that a baseline hides are never listed in `diagnostics`, even with `--show-suppressed`: only
`summary.baseline` counts them.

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

| Diagnostic                           | Test case                              |
|--------------------------------------|----------------------------------------|
| Counted finding, `fatal`             | `<error>`                              |
| Counted finding, other severity      | `<failure>`                            |
| Not counted, or review item          | Passes; the line is in `<system-out>`  |
| Suppressed, with `--show-suppressed` | Skipped; the line is in `<system-out>` |
| File without diagnostic              | One passing case named `clean`         |

With `--summary-only`, each file has a single case named `summary`, failed when the file has a counted finding.

Since 3.5.0, suppressed diagnostics are left out, so a file whose only diagnostics are suppressed has one `clean`
case. With [`--show-suppressed`](cli/check.md#--show-suppressed), each one is a skipped test case whose message names
the form and scope of the directive and its reason, `suppressed (<form> <scope>): <reason>`. The `testsuite` elements
count them in `skipped`, and `testsuites` gets a `skipped` attribute. `jccs check --ci --format junit --show-suppressed`
gives:

```text
<?xml version='1.0' encoding='utf-8'?>
<testsuites name="jccs" tests="2" failures="0" errors="0" skipped="2">
  <testsuite name="src/table.c" tests="2" failures="0" errors="0" skipped="2">
    <properties>
      <property name="ruleset.c" value="jccs:epitech" />
      <property name="ruleset.make" value="jccs:make" />
    </properties>
    <testcase name="C-F2:meaning 9:1" classname="src/table.c">
      <skipped message="suppressed (jccs next_line): name of the specification" />
      <system-out>src/table.c:9:1: info [C-F2:meaning] Does the name 'lookupValue' define the task the function executes, in English? (to review)</system-out>
    </testcase>
    <testcase name="C-F2:snake_case 9:12" classname="src/table.c">
      <skipped message="suppressed (jccs next_line): name of the specification" />
      <system-out>src/table.c:9:12: minor [C-F2:snake_case] function name 'lookupValue' is not in snake_case</system-out>
    </testcase>
  </testsuite>
</testsuites>
```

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

| Element                         | Content                                                                                                            |
|---------------------------------|--------------------------------------------------------------------------------------------------------------------|
| `tool.driver`                   | `name`, `version`, `informationUri`, and `rules` sorted by rule ID                                                 |
| `tool.driver.rules[]`           | `id` (qualified rule ID), `name` (code), descriptions, `help`, `helpUri`, `properties`                             |
| `tool.extensions[]`             | One per enabled addon: `name`, `version`, `informationUri`, `rules`; since 3.0.0                                   |
| `results[].ruleId`, `ruleIndex` | Rule of the result                                                                                                 |
| `results[].rule`                | Addon rule, instead of `ruleIndex`: `id`, `index`, `toolComponent.index`; since 3.0.0                              |
| `results[].kind`                | `fail` for a finding, `review` for a review item                                                                   |
| `results[].level`               | `note` (`info`), `warning` (`minor`), `error` (`major`, `fatal`); `none` for review items                          |
| `results[].locations`           | Path relative to `%SRCROOT%`, start and end line and column                                                        |
| `results[].partialFingerprints` | `jccs/v1`: the fingerprint of the JSON report                                                                      |
| `results[].suppressions`        | Directive that suppresses the result, or `[]`; on every result since 3.5.0                                         |
| `results[].baselineState`       | With a baseline only: `new`, or `unchanged` for a known finding; since 3.8.0                                       |
| `results[].fixes`               | With `--changed-lines` only: the fix of the finding, when it lies in the changed lines; since 3.9.0 (below)        |
| `results[].properties`          | `severity`, `code`, `detection`, `counted`, `data`                                                                 |
| `originalUriBaseIds`            | `%SRCROOT%`: URI of the project root                                                                               |
| `columnKind`                    | `unicodeCodePoints`: columns count characters, not bytes                                                           |
| `invocations[]`                 | `executionSuccessful` (`false` when a check crashed or `--timeout` cut the run), `exitCode`, `exitCodeDescription` |
| `properties`                    | `findings`, `review`, `counted`, `fixed`, `severities`, `limits`, `rulesets`                                       |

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
  "markdown": "Uniform spacing lets the eye separate names, operators and punctuation without effort. One consistent form also makes searching the code easier and avoids diffs that only change whitespace.\n\n**How to fix:** Use a single space around binary operators and after commas and keywords, and none before semicolons or after function names.\n\nSee `jccs explain C-L3` or [the reference](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.7.0/docs/reference/rules/epitech/layout.md#c-l3-spaces)."
},
"helpUri": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.7.0/docs/reference/rules/epitech/layout.md#c-l3-spaces"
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

The result of the trailing spaces of `src/main.c`, line 14, in the project of the [text sample](#text):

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
  "suppressions": [],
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

Since 3.5.0, every result has a `suppressions` array, as SARIF requires it on all results of a run or on none. It is
empty for a result that no directive suppresses. Suppressed results are always in `results`, with or without
`--show-suppressed`: code scanning tools such as **GitHub** code scanning show them as suppressed and filter them
themselves. Their `properties.counted` is `false`, and the run `properties` counts leave them out. A suppressed result
has one object:

| Field           | Content                                                                  |
|-----------------|--------------------------------------------------------------------------|
| `kind`          | `inSource`: the suppression is a comment in the source                   |
| `status`        | `accepted`                                                               |
| `justification` | The reason of the directive; left out when the directive has none        |
| `location`      | `physicalLocation` of the directive: path, `startLine` and `startColumn` |

Under `--no-suppressions`, the arrays are present and empty. In the project of the [JSON sample](#json),
`jccs check --ci --format sarif` gives this result, shortened:

```json
{
  "ruleId": "jccs:epitech/functions/naming_functions",
  "ruleIndex": 15,
  "kind": "fail",
  "level": "warning",
  "message": {
    "text": "C-F2:snake_case: function name 'lookupValue' is not in snake_case"
  },
...
  "partialFingerprints": {
    "jccs/v1": "d9aa8d0b519f283abd8eb561caee0da9"
  },
  "suppressions": [
    {
      "kind": "inSource",
      "status": "accepted",
      "justification": "name of the specification",
      "location": {
        "physicalLocation": {
          "artifactLocation": {
            "uri": "src/table.c",
            "uriBaseId": "%SRCROOT%"
          },
          "region": {
            "startLine": 8,
            "startColumn": 4
          }
        }
      }
    }
  ],
  "properties": {
    "severity": "minor",
    "code": "C-F2:snake_case",
    "detection": "automatic",
    "counted": false,
...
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

Since 3.5.0, suppressed findings are never annotated, with or without `--show-suppressed`: annotations are for
findings to act on. When the run has suppressions, a `jccs: Suppressed:` line follows the summary line, with the
same text as in the [text format](#text). `jccs check --format github` gives:

```text
jccs: 0 finding(s) (0 fatal, 0 major, 0 minor, 0 info), 0 to review; 0 finding(s) >= minor within max_errors 0
jccs: Suppressed: 2 inline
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

For the project of the [text sample](#text), the lines appended to `$GITHUB_OUTPUT` are:

```text
findings=2
counted=2
exit_code=84
exit_reason=2 finding(s) >= minor exceeded max_errors 0
limits=none
```

The job summary is a **Markdown** heading `jccs: passed` or `jccs: failed`, the result text, a totals table, a
`**<name> limits: accepted**` or `**<name> limits: rejected**` line when the project sets limits, and a table of
findings per rule. Since 3.0.0, an `Addons: <name> <version>` line follows the totals table when an addon is
enabled. The `limits` output is since 2.2.0. A file that cannot be written gives a warning on standard error; the
exit code does not change. See [Environment variables](environment-variables.md).

Since 3.9.0, with [`--changed-lines`](cli/check.md#--changed-lines), a result whose fix edits only changed lines
gets `fixes`: one replacement of the whole lines, the same suggestion as the [Review](#review) report, which
**GitHub** code scanning shows as a suggested change. The fix engine proves each fix alone, as `--fix` would apply
it; a fix that edits another file or a line outside the changed lines gives none. Without `--changed-lines`, no
result has `fixes`: proving every fix of a whole project alone takes minutes. In a work tree where the line
`return x+1;` of `src/main.c` changed since `HEAD`, `jccs check --changed-lines HEAD --report sarif:jccs.sarif`
gives this `fixes` to its `C-L3` result:

```json
"fixes": [
  {
    "description": {
      "text": "fix the spacing (safe fix)"
    },
    "artifactChanges": [
      {
        "artifactLocation": {
          "uri": "src/main.c",
          "uriBaseId": "%SRCROOT%"
        },
        "replacements": [
          {
            "deletedRegion": {
              "startLine": 14,
              "startColumn": 1,
              "endLine": 14,
              "endColumn": 16
            },
            "insertedContent": {
              "text": "    return x + 1;"
            }
          }
        ]
      }
    ]
  }
]
```

## HTML

One self-contained page to open in a browser. Its style and script are inline: it loads nothing from the network and
opens from disk. Only `--report` writes it.

```bash
jccs check --report html:jccs.html
```

| Part       | Content                                                                                       |
|------------|-----------------------------------------------------------------------------------------------|
| Header     | `PASSED` or `FAILED` badge, project root, **JCCS** version, files analysed, rulesets, addons  |
| Summary    | One card per count (findings, each severity, review items, fixes), a severity bar, the result |
| History    | Charts of the recorded runs of the project; since 3.9.0 (below)                               |
| By rule    | Code, title, worst severity and number of findings of each rule; sortable by any column       |
| Fixes      | With `--fix`: the fixes applied, in one dropdown per file                                     |
| Items      | Every finding and review item, in one dropdown per file                                       |
| Suppressed | Suppressed findings, in one closed dropdown; since 3.5.0                                      |
| Data       | The JSON report, embedded in `<script type="application/json" id="jccs-report">`              |

Since 3.9.0, when the [history](../guides/history.md) holds at least two full runs of the project, a History section
follows the summary: the findings per severity and the score of the last 50 recorded full runs, oldest on the left,
and a line per rule for the five rules with the most findings of the newest run, over the runs recorded by **JCCS**
3.9.0 or later. While fewer than two runs recorded their rules (runs of older versions), the third chart is a bar
per rule of this run instead. The charts are SVG drawn in the page, with no script; a point
shows its run number, date, **JCCS** version and value on hover, and the colours follow the light or dark theme.
There is no History section with `--no-history`, with `history = false`, or under `--ci` unless `JCCS_GLOBAL_DIR`
names the history (a CI cache). The run being written is not in the charts yet: it is recorded after the report.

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

Since 3.5.0, when the run has suppressions, a paragraph under the thresholds line gives the `Suppressed:` text of
the text format, and a **Suppressed** section follows the items. Its **Suppressed findings** dropdown is closed and
holds one table row per suppressed finding: location, code, message, form and scope of the directive, directive line
and reason. The section is there with or without `--show-suppressed`, since the page is the complete record of the
run; `--summary-only` leaves it out with the items. The suppressed findings are not in the cards, the filters or the
rule table.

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

## Code Climate

Since 3.8.0. The JSON array that **GitLab** Code Quality reads: one issue per shown finding. Review items are in it
only when [`--min-severity info`](cli/check.md#--min-severity) shows them. With `--summary-only`, the array is empty
(`[]`). Name the format, as no extension selects it:

```bash
jccs check --format codeclimate
```

For the project of the [text sample](#text), the first issue of the output:

```json
[
  {
    "type": "issue",
    "check_name": "jccs:epitech/layout_inside_a_function_scope/spaces",
    "description": "C-L3:binary_operator: operator '+' must have one space on both sides",
    "categories": [
      "Style"
    ],
    "severity": "minor",
    "fingerprint": "5bded55af8884a75fc677f51067fd887",
    "location": {
      "path": "src/main.c",
      "lines": {
        "begin": 14
      }
    }
  },
...
]
```

| Field                 | Content                                                                          |
|-----------------------|----------------------------------------------------------------------------------|
| `type`                | Always `issue`                                                                   |
| `check_name`          | Qualified rule ID                                                                |
| `description`         | `<code>: <message>`                                                              |
| `categories`          | Always `["Style"]`                                                               |
| `severity`            | `blocker` (`fatal`), `major` (`major`), `minor` (`minor`), `info` (`info`)       |
| `fingerprint`         | The fingerprint of the JSON report, stable across runs                           |
| `location.path`       | File, relative to the project root                                               |
| `location.lines`      | `begin`, and `end` when the finding spans several lines                          |

**GitLab** matches `location.path` against the repository: run `jccs check` with the project root at the repository
root. See [GitLab CI](../integrations/ci-gitlab.md#show-findings-in-merge-requests).

## Checkstyle

Since 3.8.0. Checkstyle XML, read by **Jenkins** Warnings NG and other tools: one `<file>` per path, one `<error>` per
shown finding. Review items follow the same rule as [Code Climate](#code-climate). Name the format: a `.xml` path
alone gives `junit`.

```bash
jccs check --format checkstyle
```

For the project of the [text sample](#text), the output is:

```text
<?xml version='1.0' encoding='utf-8'?>
<checkstyle version="4.3">
  <file name="src/main.c">
    <error line="14" column="13" severity="warning" message="C-L3:binary_operator: operator '+' must have one space on both sides" source="jccs:epitech/layout_inside_a_function_scope/spaces" />
    <error line="14" column="16" severity="warning" message="C-G7: trailing space(s)" source="jccs:epitech/global_scope/trailing_spaces" />
  </file>
</checkstyle>
```

| Attribute         | Content                                                                    |
|-------------------|----------------------------------------------------------------------------|
| `file.name`       | File, relative to the project root                                         |
| `error.line`      | Start line                                                                 |
| `error.column`    | Start column                                                               |
| `error.severity`  | `error` (`fatal`, `major`), `warning` (`minor`), `info` (`info`)           |
| `error.message`   | `<code>: <message>`                                                        |
| `error.source`    | Qualified rule ID                                                          |

See [Other CI services](../integrations/ci-other.md#jenkins).

## JSON Lines

Since 3.9.0. One compact JSON object per line, for tools that read a stream (`jq -c`, log shippers, a database
import). Every line has a `kind`:

| `kind`       | Line               | Keys                                                                         |
|--------------|--------------------|------------------------------------------------------------------------------|
| `run`        | First              | `schema_version` (`1`), `tool` and `run`, as in the [JSON report](#json)     |
| `diagnostic` | One per diagnostic | The keys of an item of [`diagnostics[]`](#diagnostics), in the same order    |
| `summary`    | Last               | The keys of [`summary`](#summary)                                            |

With `--summary-only`, only the `run` and `summary` lines are written. Under `--ci`, `run` has no `timing`, as in
JSON. For the project of the [text sample](#text), `jccs check --ci --format jsonl` gives four lines, shortened here:

```text
{"kind":"run","schema_version":1,"tool":{"name":"jccs","version":"3.9.0"},"run":{"root":"/home/me/demo",...}}
{"kind":"diagnostic","rule":"jccs:epitech/layout_inside_a_function_scope/spaces","check":"binary_operator","code":"C-L3:binary_operator",...}
{"kind":"diagnostic","rule":"jccs:epitech/global_scope/trailing_spaces","check":"trailing","code":"C-G7",...}
{"kind":"summary","files":{"scanned":2,"skipped":0,"failed":0,"cache_hits":0},"diagnostics":{"total":2,...},...}
```

```bash
jccs check --ci --format jsonl | jq -c 'select(.kind == "diagnostic") | [.path, .line, .code]'
```

## Markdown

Since 3.9.0. A short report for a pull request or merge request comment, a wiki page or a chat message: the result,
the findings by severity, then a table row per shown finding. Review items follow the same rule as
[Code Climate](#code-climate); with `--summary-only` there is no table. After 200 rows, a line counts the findings
left out: keep the [JSON report](#json) for the complete record. Characters that would break a table (`|`, `<`,
`>`) are escaped. For the project of the [text sample](#text), `jccs check --ci --format markdown` gives:

```markdown
## JCCS report

**Result: FAILED** (2 finding(s) &gt;= minor exceeded max_errors 0), JCCS 3.9.0.

| Severity | Findings |
|----------|---------:|
| fatal | 0 |
| major | 0 |
| minor | 2 |
| info | 0 |
| **total** | **2** |

Counted: 2. Review items: 0. Files: 2.

### Findings (2)

| Location | Code | Severity | Message |
|----------|------|----------|---------|
| `src/main.c:14:13` | C-L3:binary_operator | minor | operator '+' must have one space on both sides |
| `src/main.c:14:16` | C-G7 | minor | trailing space(s) |
```

With a [baseline](cli/check.md#--baseline) or [`--changed-lines`](cli/check.md#--changed-lines), a line under the
counts gives the findings the filter hid. Under **GitHub Actions**, `--ci` already writes its own job summary: see
[GitHub Actions](../integrations/ci-github.md#what-the-job-produces).

## Review

Since 3.9.0. The fixes of the shown findings, as suggestions for a pull request review: each one replaces whole lines
of a changed file with their fixed text. Only `--report` writes it, and only with
[`--changed-lines`](cli/check.md#--changed-lines): a suggestion is kept when every line it edits is a changed line.
The [GitHub Action](../integrations/ci-github.md#post-fix-suggestions) and the
[GitLab job](../integrations/ci-gitlab.md#post-fix-suggestions) post them as review comments.

```bash
jccs check --changed-lines HEAD --report review:jccs-review.json
```

For a file whose new line 10 is `    int value = 1+2;`, the file is:

```json
{
  "schema_version": 1,
  "generated_by": "jccs 3.9.0",
  "marker": "jccs-review",
  "comment_limit": 30,
  "ref": "HEAD",
  "suggestions": [
    {
      "path": "main.c",
      "start_line": 10,
      "end_line": 10,
      "rule": "jccs:epitech/layout_inside_a_function_scope/spaces",
      "code": "C-L3",
      "severity": "minor",
      "message": "C-L3: operator '+' must have one space on both sides",
      "fix": "safe",
      "description": "fix the spacing",
      "replacement": "    int value = 1 + 2;",
      "fingerprint": "99d92bb0e813e2e061c89bde2ce22d6e"
    }
  ]
}
```

| Field                          | Content                                                                              |
|--------------------------------|--------------------------------------------------------------------------------------|
| `schema_version`               | `1`                                                                                  |
| `marker`                       | Hidden text of the posted comments, so that the next run updates or removes them     |
| `comment_limit`                | Most comments one run posts                                                          |
| `ref`                          | Ref of `--changed-lines`                                                             |
| `suggestions[].path`           | File, relative to the root of the git work tree (the path a review comment names)    |
| `suggestions[].start_line`     | First replaced line                                                                  |
| `suggestions[].end_line`       | Last replaced line                                                                   |
| `suggestions[].fix`            | `safe`, or `unsafe` (the comment asks to check it)                                   |
| `suggestions[].replacement`    | New text of the lines, without the last line break; empty deletes them               |
| `suggestions[].fingerprint`    | Fingerprint of the finding                                                           |

- A fix that also edits another file gives no suggestion.
- Since 3.9.1, only the findings the run shows get suggestions: [`--min-severity`](cli/check.md#--min-severity)
  hides the others. The fixes of one line range give one combined suggestion, the first finding's, whose `message`
  ends with `(and <n> more fix(es) on these lines)`. With `int value = add(1,2)+3;` on line 10:

  ```json
  "message": "C-L3: no space before a comma and one space after it (and 1 more fix(es) on these lines)",
  "replacement": "    int value = add(1, 2) + 3;",
  ```
- `--report review:` without `--changed-lines` is a usage error (exit code `2`), and so is `--fix` with it.
- With `--summary-only`, `suggestions` is empty.

## Addons in reports

Since 3.0.0, a run with an enabled [addon](../guides/addons.md) names it in every format. Without an enabled addon,
none of these keys, lines or attributes appear, so the reports of a project without addons do not change.

| Format | With an enabled addon                                                                        |
|--------|----------------------------------------------------------------------------------------------|
| text   | `Addons: <name> <version>, ...` before the findings                                          |
| JSON   | `tool.addons`, `run.languages`, `diagnostics[].language`; `schema_version` does not change   |
| JUnit  | One `<property name="addon.<name>" value="<version>" />` per addon, after the rulesets       |
| SARIF  | One `tool.extensions[]` component per addon, holding the rules of that addon                 |
| GitHub | Annotations unchanged; the job summary has an `Addons:` line                                 |
| HTML   | `addons <name> <version>` in the header, `data-language` on each item, a **Language** filter |

With the official addon `python` enabled (`[addons] enable = python`), in a project with `src/main.c` and
`scripts/build.py`, `jccs check --ci` gives:

```text
Addons: python 1.4.0

scripts/build.py:3:10: minor [PYPEP8-W291] trailing whitespace
src/main.c:1:1: minor [C-G1:c_header] missing or invalid standard header

Findings by rule:
  C-G1            1  File header
  PYPEP8-W291     1  No trailing whitespace

Files analysed: 2  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 8 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

In JSON, `tool.addons` gives the name, version and API version of each addon, `run.languages` the checked languages,
and each diagnostic its `language`, right after `path`:

```json
"tool": {
  "name": "jccs",
  "version": "3.7.0",
  "addons": [
    {
      "name": "python",
      "version": "1.4.0",
      "api": "1.2"
    }
  ]
},
...
"languages": {
  "checked": [
    "c",
    "make",
    "python"
  ],
  "skipped": [],
  "reason": null
},
...
"path": "scripts/build.py",
"language": "python",
```

In SARIF, the rules of an addon move from `tool.driver.rules` to its extension, and their results reference it:

```json
"extensions": [
  {
    "name": "python",
    "version": "1.4.0",
    "informationUri": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-python",
    "rules": [
...
      {
        "id": "python:pep8/whitespace/trailing",
        "name": "PYPEP8-W291",
...
      }
    ]
  }
]
```

```json
"rule": {
  "id": "python:pep8/whitespace/trailing",
  "index": 102,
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
  "skipped": [
    "python"
  ],
  "reason": "--no-addons"
},
```

Since 3.9.1, `skipped` lists the languages of the disabled official addons that the project enables, here `python`.

## Suppressions in reports

Since 3.5.0, a finding that an [inline directive](../guides/suppressing-findings.md) suppresses never counts toward
failure, the totals or the limits. Each format reports it as its readers expect:

| Format | By default                                                        | With `--show-suppressed`                       |
|--------|-------------------------------------------------------------------|------------------------------------------------|
| text   | `Suppressed: <n> inline` line after the totals                    | Also a `Suppressed findings` part              |
| JSON   | `run.suppressions`, `summary.suppressed`; not in `diagnostics`    | Also in `diagnostics`, with `suppressed` set   |
| JUnit  | Left out                                                          | One skipped test case each                     |
| SARIF  | In `results`, with a filled `suppressions` array                  | Same                                           |
| GitHub | Never annotated; `jccs: Suppressed:` line after the summary       | Same                                           |
| HTML   | `Suppressed:` paragraph and a closed **Suppressed** section       | Same                                           |

The `jccs/unused-suppression`, `jccs/invalid-suppression` and `jccs/ignored-suppression` diagnostics are ordinary
diagnostics in every format; the text `Suppressed` line and `summary.suppressed` also count them.

With [`--no-suppressions`](cli/check.md#--no-suppressions), no directive is honoured: every finding is reported and
counted as if the directives did not exist, `run.suppressions.honoured` is `false`, `summary.suppressed` counts `0`,
and every SARIF `suppressions` array is empty. The two flags cannot be combined.

## Baseline and changed lines in reports

Since 3.8.0, a finding hidden by a [baseline](../guides/adopting.md#hide-the-known-findings) or left out by
[`--changed-lines`](cli/check.md#--changed-lines) never counts toward failure, the totals or the limits.

| Format        | Baseline                                               | Changed lines                      |
|---------------|--------------------------------------------------------|------------------------------------|
| text          | `Baseline:` line after the totals                      | `Changed lines:` line              |
| JSON          | `summary.baseline`                                     | `summary.changed_lines`            |
| SARIF         | `baselineState` on every result; known findings listed | Left-out findings not in `results` |
| Other formats | Hidden findings left out                               | Left-out findings left out         |

The text lines read, for example:

```text
Baseline: 3 known finding(s) hidden, 1 fixed (run --baseline-write to prune them)
Changed lines: 1 file(s), 6 line(s) since HEAD  (8 finding(s) outside them)
```

The advice in parentheses appears only when some entries are fixed; the `Changed lines` parenthesis only when some
findings were left out. With `:staged`, the line says `staged` instead of `since <ref>`.

In SARIF, a new finding gets `"baselineState": "new"`. A known finding is listed with `"baselineState": "unchanged"`
and a suppression of kind `external`, so code-scanning tools do not open it again:

```json
"baselineState": "unchanged",
"suppressions": [
  {
    "kind": "external",
    "status": "accepted",
    "justification": "baseline .JCCS/baseline.json"
  }
]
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
| [`--show-suppressed`](cli/check.md#--show-suppressed) | Text: `Suppressed findings`; JSON: suppressed `diagnostics`; JUnit: skipped cases             |
| [`--no-suppressions`](cli/check.md#--no-suppressions) | Every finding counts; `run.suppressions.honoured` is `false`; empty SARIF `suppressions`      |
| [`--baseline`](cli/check.md#--baseline)               | Known findings left out; text: `Baseline` line; `summary.baseline`; SARIF `baselineState`     |
| [`--changed-lines`](cli/check.md#--changed-lines)     | Findings off the changed lines left out; text: `Changed lines` line; `summary.changed_lines`  |

Under `--ci`, a project with limits also gets one `jccs: limits: status=<accepted|rejected> ...` line on standard
error, whatever the format: see [Compare with grader limits](../guides/limits.md#detect-the-verdict-in-ci).

`jccs test` has its own `text`, `json` and `junit` reports: see [`jccs test`](cli/test.md#--format).

## See also

- [Write reports](../guides/reports.md): pick formats and files for a local run or a pipeline
- [GitHub Actions](../integrations/ci-github.md): annotations, job summary and SARIF upload in a workflow
- [Exit codes](exit-codes.md): what `run.exit_code` and `run.status` mean
- [Suppress findings](../guides/suppressing-findings.md): the inline directives these reports describe
- [Adopt JCCS on an existing project](../guides/adopting.md): the baseline and changed lines these reports describe
