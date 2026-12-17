# Read project statistics

[Documentation](../README.md) › Guides › Statistics

See where the findings of a project are, with `jccs stats` (since 2.2.0): totals, density, and the rules, files,
categories, rulesets and directories with the most findings at the last full check. Read this before a cleanup, to
choose what to fix first.

## Contents

- [How it works](#how-it-works)
- [Keep the statistics up to date](#keep-the-statistics-up-to-date)
- [Where the snapshot lives](#where-the-snapshot-lives)
- [See the statistics](#see-the-statistics)
- [Choose the sections](#choose-the-sections)
- [See the findings per ruleset](#see-the-findings-per-ruleset)
- [Show every row](#show-every-row)
- [Draw bars](#draw-bars)
- [Know what to run next](#know-what-to-run-next)
- [Choose what counts](#choose-what-counts)
- [Use the statistics in scripts](#use-the-statistics-in-scripts)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## How it works

- `jccs stats` never analyses a file: checks belong to `jccs check`. It reads the snapshot of the last **full**
  `jccs check` of the project and prints counts instead of the list of findings.
- Each recorded full `jccs check` replaces that snapshot. Until the next one, `jccs stats` shows the same numbers,
  even after you edit the sources.
- It never fails on findings: the exit code is `0` whatever the snapshot holds. Use `jccs check` to gate a commit or
  a pipeline.
- It writes nothing: no history row, no `.JCCS/status`, no `.JCCS/` folder, no snapshot.
- It takes no path and none of the selection flags of `jccs check`. `-r <path>` names the project, from any of its
  folders.

## Keep the statistics up to date

A `jccs check` replaces the snapshot only when the run is both full and recorded in the [history](history.md):

| Run                                                                           | Snapshot            |
|-------------------------------------------------------------------------------|---------------------|
| `jccs check`, whole project, exit code `0` or `84`                            | Replaced            |
| Limited by paths, `--changed-only`, `--stdin-filelist`, `--only`, `--include` | Kept (partial run)  |
| Full run with another ruleset (`--ruleset linux`)                             | Replaced            |
| `--no-history`, `--ci`, `--stdin`, `--fix --diff`, `--no-suppressions`       | Kept (not recorded) |
| Ends with another exit code (`1`, `2`, `3`, `4`, `130`)                       | Kept                |
| `history = false` in `.JCCS/jccs.ini` or `~/.JCCS-global/config.ini`          | Never written       |

To refresh the statistics, run a full check from any folder of the project, then `jccs stats`:

```bash
jccs check
jccs stats
```

> [!NOTE]
> A check limited to `src` does not change `jccs stats`: it still shows the last full check. Run `jccs check`
> without paths to refresh it.

## Where the snapshot lives

The snapshot is `~/.JCCS-global/projects-3/<id>.json`, or `$JCCS_GLOBAL_DIR/projects-3/<id>.json` when
`JCCS_GLOBAL_DIR` is set. `<id>` is the project identifier shown in the JSON output. The folder is readable by you
only (`0700`, files `0600`), and each file is replaced in one step, so a crash never leaves half a snapshot.

| Kept                                                                         | Never kept                         |
|------------------------------------------------------------------------------|------------------------------------|
| Per diagnostic: qualified rule ID, code, check, severity, path, line         | Finding messages                   |
| Per diagnostic: counted or not, detection, review item, safe fix             | Columns                            |
| Per suppressed diagnostic: `suppressed` (`inline`, since 3.5.0)              | Directive texts and reasons        |
| Per file: lines of code                                                      | Source text                        |
| Per rule found: its title                                                    | Anything outside the project files |
| The run: time, version, scope, `fail_on`, strict, exit code, score, rulesets |                                    |

Since 3.0.0, `jccs stats` reads `projects-3/` only. The 2.x snapshots in `projects/` stay on disk and are never read:
after an update to 3.0.0, run a full `jccs check` before `jccs stats`.

`jccs history --forget` deletes the snapshot of the project, and `jccs history --forget --all` every snapshot. See
[Forget a project](history.md#forget-a-project).

## See the statistics

From any folder of the project, after a full `jccs check`:

```bash
jccs stats
```

The output looks like this:

```text
jccs stats  /home/user/demo  (last check 2026-12-10 14:11, jccs 3.4.0)

Totals
  files            4
  lines of code    49          non-blank lines
  diagnostics      52          fatal 0  major 2  minor 19  info 31
  failing          21          at or above minor: these make jccs check fail
  to review        31          heuristic or manual checks: never fail, read them by hand
  score            29/100 (F)  of the recorded check, 100 is best

Density            428.57      failing findings per 1000 lines of code (lower is better)
Fixable            17 of 52 diagnostics have a safe fix; jccs check --fix applies them

Top rules                           failing  all
  C-L3     Spaces                         7    7
  C-L6     Blank lines                    4    4
  C-G2     Separation of functions        2    2
  C-L4     Curly brackets                 2    2
  C-F2     Naming functions               1   11
  C-F3     Number of columns              1    1
  C-G1     File header                    1    1
  C-G7     Trailing spaces                1    1
  C-H2     Include guard                  1    1
  C-L2     Indentation                    1    1
  ... 6 rules without failing findings (--all-rows)

Top files            failing  all  per kLOC
  src/utils.c             13   28    619.05
  src/main.c               5    9    357.14
  src/utils.h              2    8    666.67
  tests/test_main.c        1    7     90.91

Categories                        failing  all
  layout_inside_a_function_scope       14   14
  global_scope                          4    6
  functions                             2   17
  header_files                          1    2
  ... 2 categories without failing findings (--all-rows)

Directories  failing  all  per kLOC
  src             20   45    526.32
  tests            1    7     90.91

Severities  failing  all
  fatal           0    0
  major           2    2
  minor          19   19
  info            0   31  below minor: never fails

Next
  jccs explain C-L3       why the rule with most failing findings exists and how to fix it
  jccs check src/utils.c  the findings of the file with most failing findings
  jccs check --fix        apply the 17 safe fixes
  jccs history --graph    how these numbers changed over time
```

The header names the project root, the local time of the recorded check and the **JCCS** version that ran it. The
first three blocks are always shown, and each line says what its number means:

| Line            | Content                                                                                 |
|-----------------|-----------------------------------------------------------------------------------------|
| `files`         | Files analysed                                                                          |
| `lines of code` | Non-blank lines of the analysed files, at the time of the check                         |
| `diagnostics`   | Every diagnostic, then the count of each severity                                       |
| `failing`       | Findings at or above the failure level: the ones that make `jccs check` fail            |
| `to review`     | Heuristic and manual results: they never fail, a human reads them                       |
| `suppressed`    | Findings inline directives suppressed, outside every other total; shown when not `0`    |
| `score`         | Score and grade of the recorded check, out of 100 (100 is best)                         |
| `Density`       | Failing findings per 1000 lines of code, with 2 decimals; `n/a` when there is no line   |
| `Fixable`       | Diagnostics that `jccs check --fix` fixes safely; the hint shows only when there is one |

- **Failing:** the level comes from the recorded check, or from [`--fail-on`](#choose-what-counts). A failing
  finding is a counted finding: the JSON output calls it `counted`.
- **To review:** see [Findings and review items](../concepts/findings-and-review-items.md).
- **Score:** it is the one the recorded check printed; `--fail-on` does not change it.

In each section, **failing** is the number of failing findings and **all** the number of diagnostics, review items
included. Rules show their code and title. Rows are sorted by failing, then all, then name. The **per kLOC** column of
a file or a directory is its failing findings per 1000 lines of code, `n/a` for a file without lines. A directory is
the first folder of the path; files at the root are grouped under `(root)`. In the Severities section, a level below
the failure level is marked `below <level>: never fails`.

### Suppressed findings

Since 3.5.0, the findings that [inline directives](suppressing-findings.md) suppress are counted apart: they are
in no other total, in no **failing** or **all** column, and not in the density. When the check had some, the totals
get a `suppressed` line and the Rules section a **suppressed** column. A rule whose findings are all suppressed comes
after the others:

```bash
jccs stats --by rule --all-rows
```

The output shows, among the totals and the rules:

```text
  to review        4           heuristic or manual checks: never fail, read them by hand
  suppressed       2           hidden by inline directives: never fail, not in the totals above
...
Top rules                            failing  all  suppressed
  C-F1     Coherence of functions          0    1           0
  C-G9     Constant values                 0    1           0
  C-O3     File coherence                  0    1           0
  C-O4     Naming files and folders        0    1           0
  C-F2     Naming functions                0    0           2
```

The column counts the suppressed findings at or above `--min-severity`. With `--graph`, a rule row ends with
`2 suppressed` instead.

## Choose the sections

`--by` shows only the sections you name, and can be repeated:

| Value       | Section     | One row per                                 |
|-------------|-------------|---------------------------------------------|
| `rule`      | Top rules   | Rule: code, title, failing, all             |
| `file`      | Top files   | File: path, failing, all, per kLOC          |
| `category`  | Categories  | Category of rules                           |
| `ruleset`   | Rulesets    | Ruleset of the rules (since 3.0.0)          |
| `directory` | Directories | First folder of the path, with its per kLOC |
| `severity`  | Severities  | Severity: `fatal`, `major`, `minor`, `info` |

`--top <n>` keeps the first `<n>` rows of each section (default `10`, at least `1`). A cut section ends with a
`... <k> more (--top)` line. The Severities section is never cut.

```bash
jccs stats --by file --by rule --top 3
```

The output looks like this:

```text
...
Top rules                           failing  all
  C-L3     Spaces                         7    7
  C-L6     Blank lines                    4    4
  C-G2     Separation of functions        2    2
  ... 7 more (--top)
  ... 6 rules without failing findings (--all-rows)

Top files      failing  all  per kLOC
  src/utils.c       13   28    619.05
  src/main.c         5    9    357.14
  src/utils.h        2    8    666.67
  ... 1 more (--top)
...
```

Sections always come in the same order, whatever the order of the `--by` flags. A value given twice shows its section
once. Totals, Density and Fixable stay above the sections, and the Next block below them.

## See the findings per ruleset

Since 3.0.0, the Rulesets section counts the findings of each [ruleset](selecting-rules.md): the ruleset checked for
each language, `project` for the custom rules of the project, and `internal` for the internal `jccs/*` results.
Without `--by`, it shows only when the results come from more than one ruleset. With a custom rule, the demo project
gives:

```bash
jccs stats --by ruleset
```

```text
...
Rulesets        failing  all
  jccs:epitech       21   52
  project             1    1
...
```

The Categories section reads the category from the qualified rule ID: `jccs:epitech/global_scope/trailing_spaces` and
`project:global_scope/trailing_spaces` both count under `global_scope`.

## Show every row

By default, the Top rules, Top files, Categories and Directories sections leave out the rows without any failing
finding, and end with a line that counts them: `... <k> files without failing findings (--all-rows)`. These rows
only hold review items or findings below the failure level. `--all-rows` lists them too, after the failing rows:

```bash
jccs stats --by rule --by category --all-rows
```

The output looks like this:

```text
...
Top rules                           failing  all
  C-L3     Spaces                         7    7
  C-L6     Blank lines                    4    4
  C-G2     Separation of functions        2    2
  C-L4     Curly brackets                 2    2
  C-F2     Naming functions               1   11
  C-F3     Number of columns              1    1
  C-G1     File header                    1    1
  C-G7     Trailing spaces                1    1
  C-H2     Include guard                  1    1
  C-L2     Indentation                    1    1
  ... 6 more (--top)

Categories                        failing  all
  layout_inside_a_function_scope       14   14
  global_scope                          4    6
  functions                             2   17
  header_files                          1    2
  files_organization                    0   10
  advanced                              0    3
...
```

`--top` still applies. The Severities section always shows its four rows, and the JSON output always keeps every row.

## Draw bars

`--graph` draws each section as horizontal bars instead of a table:

```bash
jccs stats --graph --by file --by severity
```

The output looks like this, on a terminal 100 columns wide:

```text
...
Bars: █ failing  ░ not failing, scaled on the largest row of each section

Top files
  src/utils.c        ███████████████████░░░░░░░░░░░░░░░░░░░░░  13 of 28  619.05 per kLOC
  src/main.c         ███████░░░░░░                               5 of 9  357.14 per kLOC
  src/utils.h        ███░░░░░░░░                                 2 of 8  666.67 per kLOC
  tests/test_main.c  █░░░░░░░░░                                  1 of 7  90.91 per kLOC

Severities
  fatal                                              0 of 0
  major  ███                                         2 of 2
  minor  █████████████████████████                 19 of 19
  info   ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   0 of 31  below minor: never fails
...
```

- One legend line comes before the sections: the full block (`█`) is the failing part, the light block (`░`) the
  rest of the diagnostics.
- In each section, the longest bar is the row with the most diagnostics; the other bars are scaled on it.
- `<failing> of <all>` is on the right; files and directories add their failing findings per 1000 lines (`per kLOC`).
- On a colour terminal, each severity row has the colour of its severity.
- When the output is not **UTF-8**, the bars use `#` and `.` instead.

The bars use the width of the terminal, or the `COLUMNS` variable when it is set. `--graph` cannot be used with
`--json` (exit code `2`).

## Know what to run next

The Next block ends the text output, with or without `--graph`. Each line is a command to copy, with what it shows:

| Command                    | Shown when                  | Shows                                               |
|----------------------------|-----------------------------|-----------------------------------------------------|
| `jccs explain <rule code>` | A finding fails             | Why the top rule exists and how to fix its findings |
| `jccs check <file>`        | A finding fails             | The findings of the top file                        |
| `jccs check --fix`         | A diagnostic has a safe fix | Applies the safe fixes counted under Fixable        |
| `jccs history --graph`     | Always                      | How the numbers changed over time                   |

The top rule and the top file are the ones with the most failing findings in the whole snapshot, whatever `--by`,
`--top` and `--min-severity` select. They follow `--fail-on`.

## Choose what counts

Two flags change the numbers read from the snapshot, without running a check:

| Flag                     | Default                          | Effect                                          |
|--------------------------|----------------------------------|-------------------------------------------------|
| `--fail-on <level>`      | `fail_on` of the recorded check  | Lowest severity of a failing finding            |
| `--min-severity <level>` | `info`                           | Lowest severity of the diagnostics in a section |

`<level>` is one of `info`, `minor`, `major`, `fatal`. Totals always count every diagnostic. `--min-severity` leaves
out of the sections every diagnostic below it, failing findings included; the totals still count them.

With another `--fail-on` level, **JCCS** recomputes what fails from the snapshot, with the rules of `jccs check`:

- Manual review items never fail.
- Heuristic review items fail only when the recorded check was strict (`--strict` or `strict_heuristics`).
- Every other diagnostic fails when its severity is at or above the level.

With `--fail-on major`, the `minor` findings of the demo project no longer fail:

```bash
jccs stats --by rule --top 3 --fail-on major
```

The output looks like this:

```text
...
  failing          2           at or above major: these make jccs check fail
  to review        31          heuristic or manual checks: never fail, read them by hand
  score            29/100 (F)  of the recorded check, 100 is best

Density            40.82       failing findings per 1000 lines of code (lower is better)
Fixable            17 of 52 diagnostics have a safe fix; jccs check --fix applies them

Top rules                     failing  all
  C-F3     Number of columns        1    1
  C-H2     Include guard            1    1
  ... 14 rules without failing findings (--all-rows)

Next
  jccs explain C-F3       why the rule with most failing findings exists and how to fix it
  jccs check src/utils.c  the findings of the file with most failing findings
  jccs check --fix        apply the 17 safe fixes
  jccs history --graph    how these numbers changed over time
```

The score stays the one of the recorded check. With `--fail-on info`, the 31 `info` diagnostics of the demo project
still do not fail: they are review items, and the recorded check was not strict.

## Use the statistics in scripts

`--json` prints one JSON object instead of the text:

```bash
jccs stats --json --by rule --by directory --top 2
```

```json
{
  "schema_version": 3,
  "project": {
    "id": "c60d144727438d2d",
    "root": "/home/user/demo"
  },
  "source": "last",
  "run": {
    "id": 79,
    "started_at": "2026-12-15T15:15:06Z",
    "version": "3.6.1",
    "scope": "full",
    "selection": "b9ecb51c57430c50",
    "fail_on": "minor",
    "strict": false,
    "exit_code": 0,
    "score": 100,
    "grade": "A",
    "rulesets": {
      "c": "jccs:epitech",
      "make": "jccs:make"
    }
  },
  "fail_on": "minor",
  "totals": {
    "files": 1,
    "lines": 11,
    "diagnostics": 4,
    "counted": 0,
    "review": 4,
    "fatal": 0,
    "major": 0,
    "minor": 0,
    "info": 4,
    "suppressed": 2
  },
  "density": 0.0,
  "fixable": {
    "count": 0,
    "share": 0.0
  },
  "sections": {
    "rule": [
      {
        "name": "C-F1",
        "rule_id": "jccs:epitech/functions/coherence_of_functions",
        "title": "Coherence of functions",
        "counted": 0,
        "total": 1,
        "suppressed": 0
      },
      {
        "name": "C-G9",
        "rule_id": "jccs:epitech/global_scope/constant_values",
        "title": "Constant values",
        "counted": 0,
        "total": 1,
        "suppressed": 0
      }
    ],
    "directory": [
      {
        "name": "src",
        "counted": 0,
        "total": 4,
        "density": 0.0
      }
    ]
  },
  "truncated": {
    "rule": 3,
    "directory": 0
  }
}
```

| Field            | Content                                                                                      |
|------------------|----------------------------------------------------------------------------------------------|
| `schema_version` | `3` since 3.5.0 (`2` from 3.0.0 to 3.4.x)                                                    |
| `project`        | `id` (identifier of the project, as in `jccs history` and the snapshot name) and `root`      |
| `source`         | Always `last`: the statistics come from the last full check                                  |
| `run`            | The recorded check: history `id`, `started_at` (UTC), `version`, `scope`, `fail_on`, ...     |
| `fail_on`        | Level of the failing findings: the recorded one, or the `--fail-on` value                    |
| `totals`         | `files`, `lines`, `diagnostics`, `counted`, `review`, one count per severity, `suppressed`   |
| `density`        | Failing findings per 1000 lines; `null` when there is no line                                |
| `fixable`        | `count` of diagnostics with a safe fix, and their `share` from 0 to 1, with 4 decimals       |
| `sections`       | One list per selected section: `name`, `counted`, `total`, and more fields per section       |
| `truncated`      | For each selected section, the number of rows cut by `--top`                                 |

The `run` object also holds `selection` (signature of the rule selection), `strict`, `exit_code`, `score`, `grade`
and, since 3.0.0, `rulesets`. In the JSON output, a failing finding is `counted` and all diagnostics are `total`. Rule
rows add the qualified `rule_id`, `title` (`""` when the snapshot has no title) and `suppressed`; file and directory
rows add `density` (`null` when the file has no line). Directory rows name the files at the root `.`, where the text
shows `(root)`. Ruleset rows are `{"name": "jccs:epitech", "counted": 21, "total": 52}`.

The JSON output always keeps every row, as with `--all-rows`: rows without failing findings are never left out, so
`truncated` counts them too. Only the sections selected by `--by` are present. Without `--by`, every section is
present, except `ruleset` when the results come from a single ruleset.

Since 3.0.0, `rule_id` is a qualified ID, `run` holds `rulesets`, and the `ruleset` section is new. Since 3.5.0,
`schema_version` is `3`: `totals.suppressed` and the `suppressed` of each rule row are new.

## Troubleshooting

| Message or problem                                      | Cause and fix                                           |
|---------------------------------------------------------|---------------------------------------------------------|
| `No recorded check for '<root>'.`                       | No full recorded check yet: run `jccs check`            |
| `stats reads the recorded checks, and neither HOME ...` | No global folder: set `JCCS_GLOBAL_DIR` (absolute)      |
| `Cannot read the snapshot '<file>': ...`                | Broken snapshot: run `jccs check` to rewrite it         |
| `Snapshot '<file>' written by a newer jccs.`            | Update **JCCS**, or run `jccs check` again              |
| `warning: history snapshot not written: ...`            | `jccs check` cannot write it: the reason follows        |
| The numbers do not change after an edit                 | Expected: run a full `jccs check` to refresh them       |
| `Unexpected argument 'src' for 'stats'.`                | `jccs stats` takes no path: it shows the whole project  |
| `Unknown flag '--only' for 'stats'.`                    | Selection flags belong to `jccs check`                  |
| `Invalid value '0' for <n> of '--top': must be >= 1`    | `--top` needs at least `1`; leave it out for 10 rows    |
| `Invalid value 'owner' for <section> of '--by': ...`    | Use a section of the hint, such as `rule` or `ruleset`  |
| A section ends with `... <k> rules without failing ...` | Expected: add `--all-rows` to list those rows           |
| `No recorded check` right after an update to 3.0.0      | 2.x snapshots are not read: run `jccs check` again      |
| `Flags '--graph', '--json' cannot be used together.`    | Bars are text only: drop one of the two flags           |
| The exit code is `0` with findings                      | Expected: use `jccs check` to fail on findings          |
| Bars show `#` and `.`                                   | The output is not **UTF-8**: use a UTF-8 locale         |

The first four messages end with exit code `4`, the usage errors with exit code `2`. A missing snapshot prints this
hint:

```text
jccs: error: No recorded check for '/home/user/demo'.
hint: Run 'jccs check' on the whole project first (runs with --no-history, --ci or paths are not kept).
```

## See also

- [`jccs stats` reference](../reference/cli/stats.md): every flag of `jccs stats`
- [History](history.md): follow the failing findings and the score over time, and forget a project
- [Fixing](fixing.md): apply the safe fixes counted under Fixable
- [Score](score.md): how the score is computed, the badge and the CI gate
- [Exit codes](../reference/exit-codes.md): what each exit code means
