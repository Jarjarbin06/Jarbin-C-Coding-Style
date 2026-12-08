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
- [Read the limits verdict](#read-the-limits-verdict)
- [Limit GitHub annotations](#limit-github-annotations)
- [Keep or drop the run log](#keep-or-drop-the-run-log)
- [See also](#see-also)

## Pick a format

`jccs check` prints a text report by default. Choose another format with `--format` (`-f`):

| Format   | For                                                     | `--format` | `--report` |
|----------|---------------------------------------------------------|------------|------------|
| `text`   | People, terminals, log files                            | Yes        | Yes        |
| `json`   | Scripts and dashboards (versioned schema)               | Yes        | Yes        |
| `junit`  | CI test views (**GitLab**, **Jenkins**)                 | Yes        | Yes        |
| `sarif`  | Code scanning tools (**GitHub** code scanning, editors) | Yes        | Yes        |
| `github` | **GitHub Actions** annotations on the pull request      | Yes        | Yes        |
| `html`   | One self-contained page to open in a browser or archive | No         | Yes        |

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
jccs: 5 finding(s) >= minor exceeded max_errors 0
```

The exit code is the same as without `--output`. Missing parent directories are created.

## Write several reports in one run

Add `--report [FORMAT:]PATH` once per extra report file. The console report is kept:

```bash
jccs check --summary-only \
    --report reports/jccs.sarif \
    --report junit:reports/junit.xml \
    --report reports/jccs.html
```

Without a `FORMAT:` prefix, the extension decides the format:

| Extension       | Format  |
|-----------------|---------|
| `.txt`          | `text`  |
| `.json`         | `json`  |
| `.xml`          | `junit` |
| `.sarif`        | `sarif` |
| `.html`, `.htm` | `html`  |

Use the prefix for any other extension, and for the `github` format: `--report github:annotations.txt`.

- Every report of a run describes the same result, whatever the console level (`--super-silent` included).
- Two reports cannot share a destination, and a report cannot overwrite `--output`: **JCCS** stops with exit code
  `2` before the analysis.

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

The setting applies to the console report and to every `--output` and `--report` file. It never hides a result that
counts toward failure, nor an internal `jccs/*` item: with `--fail-on info` or `--strict`, `info` results show. The
exit code does not change. The summary of a plain `jccs check` counts what was left out:

```text
Files analysed: 2  |  Findings: 4 (0 fatal, 0 major, 4 minor, 0 info)  |  To review: 0  |  Hidden: 9 below minor
Result: FAILED (4 finding(s) >= minor exceeded max_errors 0)
```

## Explain each result

Since 2.2.0, `--explain` adds why each shown result matters, and the command that tells more:

```bash
jccs check --explain
```

The output looks like this:

```text
main.c:8:14: minor [C-L3:comma] no space before a comma and one space after it
    why: Uniform spacing lets the eye separate names, operators and punctuation without effort.
    see: jccs explain C-L3:comma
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
set `explain = true` in `[jccs]` of `.JCCS/.jccs.ini`. See [Understand a rule](explaining.md).

## Read the limits verdict

Since 2.2.0, when `.JCCS/.jccs.ini` sets [`[limits]`](../reference/configuration-file.md#limits), such as the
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

## Limit GitHub annotations

The `github` format writes one annotation per finding and review item shown, most severe first. **GitHub** shows
a limited number of annotations per step; keep the most useful ones with `--max-annotations`:

```bash
jccs check --format github --max-annotations 2
```

The output looks like this:

```text
::warning file=src/main.c,line=10,col=22,endLine=10,endColumn=23,title=C-L3%3Acomma::no space before a comma and one space after it
::warning file=src/main.c,line=12,col=1,title=C-L2%3Atabulation::tabulation used for indentation
::notice title=jccs::2 more finding(s) not annotated (--max-annotations 2); see the full report (--report)
jccs: 4 finding(s) (0 fatal, 0 major, 4 minor, 0 info), 0 to review; 4 finding(s) >= minor exceeded max_errors 0
```

The last notice counts what was left out, review items included; results hidden by `--min-severity` are neither
annotated nor counted. Keep the full result in a file with `--report`.

## Keep or drop the run log

Each `jccs check` run also writes a log of what it did (configuration, active rules, timing per rule) in
`.JCCS/logs/`. The log is separate from the report.

| Flag               | Effect                                                    |
|--------------------|-----------------------------------------------------------|
| `--no-log`         | Write no log file                                         |
| `--json-log`, `-j` | Write the log as JSON lines instead of the JAR-LOG format |
| `--show-log`       | Print the log on standard error at the end of the run     |

```bash
jccs check --no-log
```

`.JCCS/.gitignore` lists `logs/`, so logs are never committed. **JCCS** does not delete old logs: add `--no-log` to
frequent runs (editor, hooks) or empty the folder from time to time.

## See also

- [Report formats](../reference/report-formats.md): the fields of every format
- [Exit codes](../reference/exit-codes.md): what each exit code means
- [Understand a rule](explaining.md): what `jccs explain` prints about a code
- [GitHub Actions](../integrations/ci-github.md): annotations, job summary and code scanning in a workflow
- [`jccs check`](../reference/cli/check.md#--report): exact syntax of `--report` and the other flags
