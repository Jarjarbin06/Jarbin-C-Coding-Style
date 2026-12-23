# Choose a report

[Documentation](../README.md) › Guides › Reports

Pick the report format that fits the reader (a person, a CI service, a code scanning tool), write one or several
report files, and make CI runs reproducible.

## Contents

- [Pick a format](#pick-a-format)
- [Write the report to a file](#write-the-report-to-a-file)
- [Write several reports in one run](#write-several-reports-in-one-run)
- [Run deterministically in CI](#run-deterministically-in-ci)
- [Hide low-severity results](#hide-low-severity-results)
- [Explain each result](#explain-each-result)
- [Group the text report](#group-the-text-report)
- [Show the largest groups](#show-the-largest-groups)
- [Show only what changed](#show-only-what-changed)
- [Read the rulesets of a run](#read-the-rulesets-of-a-run)
- [Read the addons of a run](#read-the-addons-of-a-run)
- [Read the limits verdict](#read-the-limits-verdict)
- [Read suppressed findings](#read-suppressed-findings)
- [Limit GitHub annotations](#limit-github-annotations)
- [Keep or drop the run log](#keep-or-drop-the-run-log)
- [See also](#see-also)

## Pick a format

`jccs check` prints a text report by default. Choose another format with `--format` (`-f`):

| Format        | For                                                         | `--format` | `--report` |
|---------------|-------------------------------------------------------------|------------|------------|
| `text`        | People, terminals, log files                                | Yes        | Yes        |
| `json`        | Scripts and dashboards (versioned schema)                   | Yes        | Yes        |
| `junit`       | CI test views (**GitLab**, **Jenkins**)                     | Yes        | Yes        |
| `sarif`       | Code scanning tools (**GitHub** code scanning, editors)     | Yes        | Yes        |
| `github`      | **GitHub Actions** annotations on the pull request          | Yes        | Yes        |
| `html`        | One self-contained page to open in a browser or archive     | No         | Yes        |
| `codeclimate` | **GitLab** Code Quality in merge requests; since 3.8.0      | Yes        | Yes        |
| `checkstyle`  | **Jenkins** Warnings NG and other Checkstyle readers; 3.8.0 | Yes        | Yes        |
| `jsonl`       | Streams: one JSON object per line (`jq -c`); since 3.9.0    | Yes        | Yes        |
| `markdown`    | Pull request comments, wikis, chat messages; since 3.9.0    | Yes        | Yes        |
| `review`      | Fix suggestions for a pull request review; since 3.9.0      | No         | Yes        |

```bash
jccs check --format json
```

The content of each format is described in [Report formats](../reference/report-formats.md). Print the JSON Schema
of the `json` format with `jccs info --schema`.

## Write the report to a file

Add `--output` (`-o`) to write the report to a file instead of standard output:

```bash
jccs check --format json --output jccs.json
```

The result line goes to standard error, so the console still shows whether the run passed:

```text
jccs: 8 finding(s) >= minor exceeded max_errors 0
```

The exit code is the same as without `--output`. Missing parent directories are created.

- **Mode:** a new report file gets the mode of any new file of your shell (`0666` minus the `umask`, so `0644` with
  the usual `umask 022`), since 3.9.1; a file that is replaced keeps its mode.
- **Devices and pipes:** a path that is not a regular file, such as a named pipe, is written in place.
- **Errors:** a file that cannot be written stops the run with exit code `4` and its real cause:
  `Cannot write '/dev/full': No space left on device.`

## Write several reports in one run

Add `--report [FORMAT:]PATH` once per extra report file. The console report is kept:

```bash
jccs check --summary-only \
    --report reports/jccs.sarif \
    --report junit:reports/junit.xml \
    --report reports/jccs.html
```

Without a `FORMAT:` prefix, the extension decides the format:

| Extension       | Format     |
|-----------------|------------|
| `.txt`          | `text`     |
| `.json`         | `json`     |
| `.xml`          | `junit`    |
| `.sarif`        | `sarif`    |
| `.html`, `.htm` | `html`     |
| `.jsonl`        | `jsonl`    |
| `.md`           | `markdown` |

Use the prefix for any other extension, and for the `github`, `codeclimate`, `checkstyle` and `review` formats:
`--report github:annotations.txt`, `--report codeclimate:gl-code-quality.json`,
`--report checkstyle:jccs-checkstyle.xml`. Without it, a `.json` path is `json` and a `.xml` path is `junit`.

- Every report of a run describes the same result, whatever the console level (`--super-silent` included).
- Two reports cannot share a destination, and a report cannot overwrite `--output`: **JCCS** stops with exit code
  `2` before the analysis.
- An unknown prefix, such as `jsno:out.json`, stops with exit code `2` (since 3.9.1). For a file whose name holds a
  colon, give the format first: `--report json:jsno:out.json`.

> [!TIP]
> Report files inside the project are analysed by the next run and give `C-O1` review items, hidden by default.
> Write them outside the project, or exclude their folder: `jccs check --exclude reports`.

## Run deterministically in CI

Add `--ci` to every CI run:

```bash
jccs check --ci --report json:jccs.json
```

`--ci` changes the following:

| Without `--ci`                                    | With `--ci`                                                |
|---------------------------------------------------|------------------------------------------------------------|
| Colours on a terminal                             | No colours                                                 |
| Findings grouped by file on a terminal, excerpts  | One stable line per finding: `<path>:<line>:<column>: ...` |
| `run.timing` in the `json` report                 | No timing: the same input gives the same report            |
| Result cache on (since 2.1.0)                     | Cache off, unless `--cache <dir>` names one                |
| `--format text` by default                        | `--format github` by default in **GitHub Actions**         |
| No job summary                                    | Job summary and step outputs in **GitHub Actions**         |
| No limits line on standard error                  | `jccs: limits: status=...` when the project sets limits    |

`--ci` changes neither the rules that run nor the exit code rules. With `--fix`, it prints a notice: files are
rewritten, and the exit code reflects the findings that remain.

With `--ci --cache <dir>`, a run with an empty cache and a run with a full one give different `json` and `html`
reports: `summary.files.cache_hits` counts the files read from the cache. The `text`, `junit`, `sarif` and `github`
reports and the exit code are the same. Leave the cache off where you compare whole report files.
See [Speed up checks with the cache](caching.md#use-the-cache-in-ci).

**JCCS** detects **GitHub Actions** from `GITHUB_ACTIONS=true`. The job summary and step outputs are described in
[GitHub Actions](../integrations/ci-github.md).

## Hide low-severity results

Since 2.1.0, `jccs check` leaves out the results below `minor`: most review items, and `info` findings. Choose the
lowest severity shown with `--min-severity`:

```bash
jccs check --min-severity info
```

| `--min-severity` | Shows                                          |
|------------------|------------------------------------------------|
| `info`           | Everything, review items included              |
| `minor`          | `minor`, `major` and `fatal` results (default) |
| `major`          | `major` and `fatal` results                    |
| `fatal`          | `fatal` results only                           |

The setting applies to the console report and to every `--output` and `--report` file, and hides results that count
toward failure too; it never hides an internal `jccs/*` item. The verdict and the exit code do not change. The summary
of a plain `jccs check` counts what was left out, and how many of the hidden results count
(`Hidden: 37 below major (7 counted)`):

```text
Files analysed: 4  |  Findings: 8 (0 fatal, 1 major, 7 minor, 0 info)  |  To review: 0  |  Hidden: 30 below minor
Result: FAILED (8 finding(s) >= minor exceeded max_errors 0)
```

## Explain each result

Since 2.2.0, `--explain` adds why each shown result matters, and the command that tells more:

```bash
jccs check --explain
```

The output looks like this:

```text
src/helper.c:1:1: minor [C-G1:c_header] missing or invalid standard header
    why: A standard header makes every file state its project and purpose in the same place.
    see: jccs explain C-G1:c_header
```

- **Text:** two lines under each diagnostic, on the console and in `text` report files.
- **JSON:** each diagnostic gets an `explanation` object with the full `rationale`, the `advice` and the `doc` URL.
  Without `--explain`, the key is left out.
- **SARIF:** each rule gets `help.markdown`: the rationale, how to fix, and the `jccs explain` command with a link
  to the reference page.
- **HTML:** each item gets a closed **Why this matters** dropdown with the rationale, how to fix, the
  `jccs explain` command and its **Copy** button, and a link to the reference page.
- **JUnit and GitHub:** unchanged.

`--explain` never changes the exit code, the counts nor the order of the results. It is refused with
`--summary-only`, `--super-silent` and `--extreme-silent` (exit code `2`). To turn it on for every run of a project,
set `explain = true` in `[jccs]` of `.JCCS/jccs.ini`. See [Understand a rule](explaining.md).

## Group the text report

Since 2.2.0, `--group-by` chooses the blocks of the text report: `file` (the default), `rule` or `severity`.

```bash
jccs check --group-by rule
```

The output looks like this:

```text
C-L3 jccs:epitech/layout_inside_a_function_scope/spaces (5)
  src/main.c:10:18 no space before a comma and one space after it
  src/main.c:12:26 no space before a comma and one space after it
  src/main.c:17:32 operator '>' must have one space on both sides
  src/utils.c:10:14 no space before a comma and one space after it
  src/utils.c:12:13 operator '+' must have one space on both sides

C-F3 jccs:epitech/functions/number_of_columns (1)
  src/utils.c:17:81 line is 89 columns long (max 80)

C-G1 jccs:epitech/global_scope/file_header (1)
  src/helper.c:1:1 missing or invalid standard header

C-L2 jccs:epitech/layout_inside_a_function_scope/indentation (1)
  src/main.c:12:1 tabulation used for indentation

Findings by rule:
...
```

| `--group-by` | Block header                 | Order of the blocks           | Line in a block                             |
|--------------|------------------------------|-------------------------------|---------------------------------------------|
| `file`       | Path, on a terminal          | Path                          | Same as without `--group-by`                |
| `rule`       | `<code> <rule ID> (<count>)` | Most results first, then code | `<path>:<line>:<column> <message>`          |
| `severity`   | `<severity> (<count>)`       | `fatal` to `info`             | `<path>:<line>:<column> [<code>] <message>` |

Since 3.0.0, the rule ID of a block header is qualified: `jccs:<set>/<category>/<name>` for a built-in rule,
`project:<category>/<name>` for a custom rule.

With `--group-by severity`, the same project gives:

```text
major (1)
  src/utils.c:17:81 [C-F3] line is 89 columns long (max 80)

minor (7)
  src/helper.c:1:1 [C-G1:c_header] missing or invalid standard header
  src/main.c:10:18 [C-L3:comma] no space before a comma and one space after it
...
```

- Review items keep their own `To review (<count>):` part, grouped the same way.
- The rule totals, the summary and the exit code do not change.
- Text files written with `--report text:<path>` use the same layout.

To choose the layout for every run of a project, set `group_by` in `[jccs]` of `.JCCS/jccs.ini`; `--group-by`
wins over it. See [Configuration file](../reference/configuration-file.md#jccs).

```ini
[jccs]
group_by = rule
```

`--group-by` changes the text layout only. With another `--format` and no text `--report`, it stops with exit code
`2`:

```text
jccs: error: --group-by only changes the text format.
hint: Use -f text, or add --report text:PATH.
```

## Show the largest groups

Since 2.2.0, `--top <n>` keeps the `<n>` largest groups of the text report: the groups with the most counted findings,
then the most review items, then by name. A last line tells how many groups are left out:

```bash
jccs check --group-by rule --top 2
```

The output looks like this:

```text
C-L3 jccs:epitech/layout_inside_a_function_scope/spaces (5)
  src/main.c:10:18 no space before a comma and one space after it
  src/main.c:12:26 no space before a comma and one space after it
  src/main.c:17:32 operator '>' must have one space on both sides
  src/utils.c:10:14 no space before a comma and one space after it
  src/utils.c:12:13 operator '+' must have one space on both sides

C-F3 jccs:epitech/functions/number_of_columns (1)
  src/utils.c:17:81 line is 89 columns long (max 80)

... 2 more rules hidden (--top 2)

Findings by rule:
  C-L3     5  Spaces
  C-F3     1  Number of columns
  C-G1     1  File header
  C-L2     1  Indentation

Files analysed: 4  |  Findings: 8 (0 fatal, 1 major, 7 minor, 0 info)  |  To review: 0  |  Hidden: 30 below minor
Result: FAILED (8 finding(s) >= minor exceeded max_errors 0)
```

The groups follow `--group-by`: files, rules or severities. The rule totals and the summary still count every
result, and the exit code does not change. `<n>` is at least `1`, and `--top` needs a text output, as `--group-by`
does.

`--group-by` and `--top` cannot be combined with `--summary-only`, `--super-silent` or `--extreme-silent` (exit code
`2`).

## Show only what changed

Since 2.2.0, `--since-last` shows only the findings that are new since the last recorded full run of the project,
and counts the ones fixed since:

```bash
jccs check --since-last
```

After you fix the `+` operator of `src/utils.c` and add a function with a new comma problem, the output looks like
this:

```text
src/utils.c:20:14: minor [C-L3:comma] no space before a comma and one space after it

Findings by rule:
  C-L3     1  Spaces

Files analysed: 4  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 33 below minor
New: 1  Fixed: 1
Result: FAILED (8 finding(s) >= minor exceeded max_errors 0)
```

- **Reference:** the last full `jccs check` recorded in the [history](history.md) of the project, read before the
  analysis. A finding is the same when its fingerprint is the same, even if lines moved.
- **Counts:** the findings, the rule totals and the summary describe the new findings only. `New` counts them;
  `Fixed` counts the findings of the reference, at or above `--min-severity`, that are gone.
- **Exit code:** unchanged. The `Result` line still judges every finding of the run.
- **Partial runs:** with paths, `--changed-only`, `--only` or `--include`, only the analysed files can count as
  fixed.

Without a recorded run, every finding is new. Standard error says so, and the text line ends with
`(no previous run)`:

```text
jccs: note: no previous run: every finding is new
```

When the reference run selected other rules, rulesets or files (`--only`, `--ruleset`, `--include`, `--exclude`, or
the same keys of the configuration), new and fixed can come from the selection rather than from your changes:

```text
jccs: note: the previous run used a different rule selection; new and fixed may include rule changes
```

The `json` report holds the counts in `summary.since_last`, the `html` report has a `New: <n>  Fixed: <m>`
paragraph, and the other formats list the new findings only. See [Report formats](../reference/report-formats.md).
`--since-last` cannot be combined with `--stdin`, `--diff` or `--rollback` (exit code `2`).

Since 3.8.0, two more filters show only what is new, without the history: a baseline hides the known findings, and
`--changed-lines <ref>` keeps the findings on the lines changed since a git reference. Both add a line after the totals
and a `summary` object to the `json` report. See [Adopt JCCS on an existing project](adopting.md).

## Read the rulesets of a run

Since 3.0.0, each language is checked against one ruleset: `epitech` by default for C, or the one chosen with
`--ruleset` or `[rulesets]` in `.JCCS/jccs.ini` (see [Select rules](selecting-rules.md)). The reports say which:

```bash
jccs check --ruleset linux
```

The text report starts with a `Rulesets` line when a language uses another ruleset than its default:

```text
Rulesets: c=linux

src/main.c:14:13: major [CLINUX-L4:binary_operator] operator '+' must have one space on each side
src/main.c:14:16: major [CLINUX-G1] trailing whitespace
...
```

| Report   | Where                                                                                     |
|----------|-------------------------------------------------------------------------------------------|
| `text`   | `Rulesets: c=linux` first line, only for a non-default ruleset                            |
| `json`   | `run.rulesets`, always: `{"c": "jccs:linux"}`; rule IDs in `rule` and `by_rule` qualified |
| `sarif`  | `runs[0].properties.rulesets`; `ruleset` in the `properties` of each rule descriptor      |
| `junit`  | `<property name="ruleset.c" value="jccs:linux" />` at the start of each `<testsuite>`     |
| `html`   | `rulesets c: jccs:linux` in the header; a **Ruleset** filter when items mix rulesets      |
| `github` | Nothing; the codes (`CLINUX-G1`) show the ruleset                                         |

Custom rules of the project run with every ruleset, unless their file lists some under `rulesets`. Their ID is
`project:<category>/<name>`, and the SARIF and HTML reports give them the ruleset `project`. Scripts that read 2.x
reports need the new IDs: see [Migrate to JCCS 3](migrating-to-3.md).

## Read the addons of a run

Since 3.0.0, when the project enables an [addon](addons.md), the reports name it and the language of each result.
With the official addon `python` enabled (`[addons] enable = python`) in a project with `src/main.c` and
`scripts/build.py`:

```bash
jccs check --ci
```

The text report starts with an `Addons` line:

```text
Addons: python 1.4.0

scripts/build.py:3:10: minor [PYPEP8-W291] trailing whitespace
src/main.c:1:1: minor [C-G1:c_header] missing or invalid standard header
...
```

| Report   | Where                                                                                  |
|----------|----------------------------------------------------------------------------------------|
| `text`   | `Addons: python 1.4.0` first line                                                      |
| `json`   | `tool.addons` (name, version, API), `run.languages`, and `language` in each diagnostic |
| `sarif`  | One `tool.extensions` entry per addon, with the rules of that addon                    |
| `junit`  | `<property name="addon.python" value="1.4.0" />` in each `<testsuite>`                 |
| `html`   | `addons python 1.4.0` in the header; a **Language** filter when items mix languages    |
| `github` | Annotations unchanged; an `Addons:` line in the job summary                            |

Without an enabled addon, none of these appear and the reports do not change. With
[`--no-addons`](../reference/cli/global.md#--no-addons), the text report starts with
`Addons: disabled (--no-addons)`, the JSON report has `run.addons` set to `disabled`, and the run is not written to
the history: it checks fewer languages, so it cannot be compared with the others. See
[Report formats](../reference/report-formats.md#addons-in-reports) for every field.

## Read the limits verdict

Since 2.2.0, when `.JCCS/jccs.ini` sets [`[limits]`](../reference/configuration-file.md#limits), such as the
`epitech` preset of `jccs init` does, every report carries the verdict:

| Report   | Where                                                                |
|----------|----------------------------------------------------------------------|
| `text`   | `Limits (<name>): ACCEPTED` or `REJECTED` line after the result      |
| `json`   | `run.limits`: `name`, `status`, `exceeded`, `severities`             |
| `sarif`  | `runs[0].properties.limits`, the same object                         |
| `github` | `::error` (rejected) or `::notice` (accepted) titled `<name> limits` |
| `html`   | A `Limits` paragraph under the result                                |
| `junit`  | Nothing                                                              |

Under `--ci`, standard error also gets one `jccs: limits:` line for scripts. A rejected verdict makes the run exit with
`84`. [Compare with grader limits](limits.md) explains the verdict and how to read it in CI.

## Read suppressed findings

Since 3.5.0, a finding that an inline directive suppresses never counts, and the reports say so. The text
report ends with a `Suppressed` line:

```bash
jccs check
```

The output looks like this:

```text
Files analysed: 1  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Suppressed: 2 inline
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

| Report   | Where                                                                                |
|----------|--------------------------------------------------------------------------------------|
| `text`   | `Suppressed: <n> inline` line; with `--show-suppressed`, one line per finding        |
| `json`   | `summary.suppressed`, `run.suppressions`; with `--show-suppressed`, in `diagnostics` |
| `sarif`  | Always in `results`, with a `suppressions` entry that code scanning tools read       |
| `junit`  | With `--show-suppressed`, one skipped test case each                                 |
| `html`   | A closed **Suppressed** section with each directive and its reason                   |
| `github` | Never annotated; a `jccs: Suppressed:` line after the summary                        |

Add `--show-suppressed` to see each suppressed finding with its directive, or `--no-suppressions` to report every
finding as if no directive existed. [Suppress findings in the code](suppressing-findings.md) explains the directives,
and [Report formats](../reference/report-formats.md#suppressions-in-reports) gives every field.

## Limit GitHub annotations

The `github` format writes one annotation per finding and review item shown, most severe first. **GitHub** shows
a limited number of annotations per step; keep the most useful ones with `--max-annotations`:

```bash
jccs check --format github --max-annotations 2
```

The output looks like this:

```text
::error file=src/utils.c,line=17,col=81,endLine=17,endColumn=90,title=C-F3::line is 89 columns long (max 80)
::warning file=src/helper.c,line=1,col=1,title=C-G1%3Ac_header::missing or invalid standard header
::notice title=jccs::6 more finding(s) not annotated (--max-annotations 2); see the full report (--report)
jccs: 8 finding(s) (0 fatal, 1 major, 7 minor, 0 info), 0 to review; 8 finding(s) >= minor exceeded max_errors 0
```

The last notice counts what was left out, review items included; results hidden by `--min-severity` are neither
annotated nor counted. Keep the full result in a file with `--report`.

## Keep or drop the run log

Each `jccs check` run also writes a log of what it did (configuration, active rules, timing per rule) in
`.JCCS/logs/`. The log is separate from the report.

| Flag               | Effect                                                    |
|--------------------|-----------------------------------------------------------|
| `--no-log`         | Write no log file                                         |
| `--json-log`, `-j` | Write the log as JSON Lines (`jccs_<time>.jsonl`) instead of the JAR-LOG format |
| `--show-log`       | Print the log on standard error at the end of the run     |

```bash
jccs check --no-log
```

With `--show-log`, the log follows the report on standard error. It starts like this:

```text
════════════════════════════════════════════════════════════════════════════
jar-log v2  run=ca01e480-82ac-4f4e-8654-d721f0ca6c44  start=2026-12-22 09:45:05,350851
────────────────────────────────────────────────────────────────────────────
seq    timestamp                     level     scope        message
...
```

`.JCCS/.gitignore` lists `logs/`, so logs are never committed. **JCCS** does not delete old logs: add `--no-log` to
frequent runs (editor, hooks) or empty the folder from time to time.

## See also

- [Report formats](../reference/report-formats.md): the fields of every format
- [Exit codes](../reference/exit-codes.md): what each exit code means
- [Understand a rule](explaining.md): what `jccs explain` prints about a code
- [GitHub Actions](../integrations/ci-github.md): annotations, job summary and code scanning in a workflow
- [`jccs check`](../reference/cli/check.md#--report): exact syntax of `--report` and the other flags
