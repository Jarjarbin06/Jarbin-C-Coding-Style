# Findings and review items

[Documentation](../README.md) › Concepts › Findings and review items

Why `jccs check` reports two kinds of results, what severities and detection kinds mean, which results can make a
run fail, and which ones it hides. Read it before you tune `--fail-on`, `--max-errors`, `--strict` or
`--min-severity`.

## Contents

- [Two kinds of results](#two-kinds-of-results)
- [Severities](#severities)
- [Detection kinds](#detection-kinds)
- [Internal items](#internal-items)
- [What counts toward failure](#what-counts-toward-failure)
- [Hidden results](#hidden-results)
- [Thresholds](#thresholds)
- [Grader limits](#grader-limits)
- [See also](#see-also)

## Two kinds of results

Some items of the **Epitech C Coding Style** can be decided from the source: a trailing space is there or not. Others
need judgement: whether a function does only one thing, whether a name is clear English. **JCCS** keeps the two apart:

- **Finding:** the source does not follow a rule, as far as a program can tell. Findings can fail the run.
- **Review item:** a question or a likely problem that a person must confirm. Heuristic review items fail the run only
  when you ask for it; manual ones never do.

The text output lists review items apart and counts them apart: in a terminal under a `To review (<n>):` heading, and
in the one-line layout of a pipe or `--ci` with `(to review)` at the end of each line. Most review items are `info`,
which `jccs check` hides by default (see [Hidden results](#hidden-results)). With `--min-severity info`, the one-line
output of [First check](../getting-started/first-check.md) looks like this:

```text
src/add.c:12:13: minor [C-L3:binary_operator] operator '+' must have one space on both sides
src/main.c:11:16: minor [C-L4:opening] the opening bracket of a function must be alone on its line
src/main.c:12:9: minor [C-V1:snake_case] variable name 'myResult' is not in snake_case
...
src/main.c:11:1: info [C-F1] Does 'main' do only one thing, at one level of abstraction, with a single reason to change? (to review)
src/main.c:11:1: info [C-F2:meaning] Does the name 'main' define the task the function executes, in English? (to review)
src/main.c:12:27: info [C-G9] '3' should be defined as a global constant or a macro (to review)

Findings by rule:
  C-L3     1  Spaces
  C-L4     1  Curly brackets
  C-V1     1  Naming identifiers

Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 12
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

In the JSON report, each diagnostic has a `detection` field and a `review` field set to `true` for review items.

## Severities

Every result has one severity, from lowest to highest:

| Severity | Meaning                                                    |
|----------|------------------------------------------------------------|
| `info`   | Advisory; most review items have this severity             |
| `minor`  | A style deviation                                          |
| `major`  | A mandatory rule is clearly not followed                   |
| `fatal`  | A hard constraint, or code that cannot be checked properly |

A rule has a severity, and each of its checks can have its own: rule `C-O3` is `major`, but its manual question about
logical entities is `info`. `jccs rule --show <rule>` prints both, the severity of the rule on its `severity:` line
and the severity and detection of each check under `Checks`:

```bash
jccs rule --show C-O3
```

The output ends with these lines:

```text
Checks:
  functions_per_file  node_metric  major  automatic
  non_static_per_file  node_metric  major  automatic
  logical_entity  manual_review  info  manual
```

You can change them per project in `.JCCS/jccs.ini` with the `severity` and `check.<check_id>.severity` keys of a
`[rule:<id>]` section.

## Detection kinds

Each check declares how reliable it is:

| Detection   | Result      | Fails the run                                   |
|-------------|-------------|-------------------------------------------------|
| `automatic` | Finding     | Yes, at or above `fail_on`                      |
| `heuristic` | Review item | Only with `--strict` or `strict_heuristics`     |
| `manual`    | Review item | Never                                           |

- **Automatic:** decided from the tokens and the syntax tree, such as spacing, line length or nesting depth.
- **Heuristic:** an approximation of a semantic rule, such as magic numbers (`C-G9`) or pointers that could be
  `const` (`C-A1`). It can be wrong in both directions, so a person confirms it.
- **Manual:** the rule cannot be decided by a program. **JCCS** asks a question once per file or function, so you know
  where to look.

The [rule reference](../reference/rules/README.md) gives the detection of every rule, and `jccs rule --show` the
detection of every check.

## Internal items

**JCCS** reports its own problems with `jccs/*` codes, in the same report as the findings:

| Code                       | Severity | Meaning                                                                | Counted         |
|----------------------------|----------|------------------------------------------------------------------------|-----------------|
| `jccs/internal-error`      | `fatal`  | A check crashed                                                        | Exit code `1`   |
| `jccs/analysis-error`      | `fatal`  | A language frontend crashed on the file                                | Exit code `1`   |
| `jccs/encoding`            | `minor`  | The file is not valid UTF-8, or is UTF-16 or UTF-32 text (not checked) | Yes             |
| `jccs/syntax-error`        | `info`   | Regions the parser could not read                                      | At `info` only  |
| `jccs/file-skipped`        | `info`   | File too large or unreadable, not analysed (`minor` when binary)       | Never           |
| `jccs/timeout`             | `info`   | Not analysed: the run reached its `--timeout` budget (since 3.6.0)     | Exit code `5`   |
| `jccs/fix-rejected`        | `info`   | A fix was dropped, or no safe edit could be proved for the finding     | Never           |
| `jccs/invalid-suppression` | `minor`  | A suppression directive that does not parse or cannot apply            | Yes             |
| `jccs/unused-suppression`  | `info`   | A directive selector that suppresses nothing (`[suppressions] unused`) | At its severity |
| `jccs/ignored-suppression` | `info`   | A directive the project does not honour                                | Never           |

Internal items are shown at every `--min-severity`, except `jccs/fix-rejected`, which follows it like other `info`
items since 3.9.1. A source file with binary content (NUL bytes) gets a `minor` `jccs/file-skipped`, so it shows
by default, and still never counts (since 3.9.1). With `max_file_size = 10` in `.JCCS/jccs.ini`, for example, every
file of [First check](../getting-started/first-check.md) is skipped:

```text
src/main.c:1:1: info [jccs/file-skipped] file not analysed: larger than 10 bytes
```

A crashed check, or a frontend that crashed on a file, always gives exit code `1`, whatever the thresholds and even
with `--exit-zero`: a crash never hides findings behind a success. The other checks and files are still checked. A run
that reaches the budget of `--timeout` gives exit code `5` the same way, unless a check crashed.

## What counts toward failure

A result counts toward failure when all of these hold:

- it is not suppressed by an inline directive (see [Suppress findings](../guides/suppressing-findings.md));
- it is not a known finding of the baseline, and, with `--changed-lines`, it is on a changed line (since 3.8.0, see
  [Adopting](../guides/adopting.md));
- it is not a manual review item, and not `jccs/file-skipped`, `jccs/fix-rejected`, `jccs/ignored-suppression` or
  `jccs/timeout`;
- it is not a heuristic review item, unless `--strict` is given or `strict_heuristics = true` in `.JCCS/jccs.ini`;
- its severity is at or above the `fail_on` threshold.

The run fails with exit code `84` when the number of counted results is greater than `max_errors`. The last line of
the output states the count, the threshold and the tolerance, so you can see why a run passed or failed.

Manual review items never count because no setting can make a program answer their question. Counting them would
fail every project, whatever its quality. Heuristic items stay out by default for a related reason: a false positive
would block a merge that a person would accept.

## Hidden results

Since 2.1.0, `jccs check` hides the results below a minimum severity, set with `--min-severity` (default `minor`).
They leave the terminal output and every report, and the summary counts them instead
(`Hidden: 12 below minor`). By default, this hides `info` results, so most review items only show up with
`--min-severity info`.

Hiding is a display choice, never a verdict:

- a result that counts toward failure is hidden like any other result below the minimum, and the summary names how
  many of the hidden results count; the `Result` line still gives the reason of a failure;
- internal `jccs/*` items are never hidden;
- the exit code is the same as without hiding.

With `--min-severity major`, the three `minor` findings of [First check](../getting-started/first-check.md) leave the
output, but the run still fails:

```text
Files analysed: 3  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 15 below major (3 counted)
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

Since 2.2.0, `--since-last` also leaves out the results that the last full run already had, counted ones included:
the `Result` line can say `FAILED` while no finding is listed. The exit code still judges every result. See
[Show only what changed](../guides/reports.md#show-only-what-changed).

## Thresholds

Each threshold has a project default in `.JCCS/jccs.ini` and a flag that overrides it for one run:

| Setting             | Flag                | Effect                                                     |
|---------------------|---------------------|------------------------------------------------------------|
| `fail_on`           | `--fail-on <level>` | Lowest severity that counts                                |
| `max_errors`        | `--max-errors <n>`  | Number of counted results tolerated before failure         |
| `strict_heuristics` | `--strict`          | Heuristic review items count like findings                 |
| -                   | `--exit-zero`       | Exit code `0` instead of `84`; a crash still gives `1`     |
| `[limits]`          | -                   | Findings tolerated per severity by an external grader      |

The defaults are written, with their comments, in the `.JCCS/jccs.ini` that **JCCS** creates, and in the
[`--fail-on`](../reference/cli/check.md#--fail-on) and [`--max-errors`](../reference/cli/check.md#--max-errors)
reference.

Most heuristic checks have the severity `info`, so `--strict` also lowers the threshold to `info`, and refuses another
`--fail-on`. In `.JCCS/jccs.ini`, set both `strict_heuristics = true` and `fail_on = info` for the same effect.
`--max-errors` suits progressive adoption: set it to the current count, then lower it as the project improves. On
the project of [First check](../getting-started/first-check.md), `jccs check --max-errors 3` passes:

```text
Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
Result: PASSED (3 finding(s) >= minor within max_errors 3)
```

With `--strict`, the heuristic review item `C-G9` of the same project counts, and the `Result` line says so:

```text
Result: FAILED (4 finding(s) >= info (including 1 heuristic review item(s)) exceeded max_errors 0)
```

## Grader limits

`fail_on` and `max_errors` describe your own gate: one threshold and one total. A grader such as the **Epitech**
automated tests judges differently: it tolerates a number of findings for each severity. Since 2.2.0, the `[limits]`
section of `.JCCS/jccs.ini` describes that second gate, and every run says whether the grader would accept the
project.

The limits count the same results as `fail_on`, with the same exclusions: manual review items never count, heuristic
review items count only with `--strict` or `strict_heuristics`, and internal items never count. Only the threshold
differs: every severity is counted, so `--fail-on major` does not hide `minor` findings from a `minor` limit.

A rejected verdict fails the run with exit code `84` even when `max_errors` tolerates the findings, because a project
the grader rejects should not look like a success. The verdict stays advisory: **JCCS** is not the official checker,
and its counts can differ from the grader's. See [Compare with grader limits](../guides/limits.md).

## See also

- [How JCCS works](how-jccs-works.md): the run from discovery to the exit code
- [Reviewing](../guides/reviewing.md): go through the review items of a project
- [Configuration file](../reference/configuration-file.md): every key of `.JCCS/jccs.ini`
- [Exit codes](../reference/exit-codes.md): every exit code of every command
