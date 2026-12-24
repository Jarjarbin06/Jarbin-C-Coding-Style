# Score a project

[Documentation](../README.md) › Guides › Score

Turn the last full check of a project into one number from 0 to 100 and a grade from A to F, with `jccs score`
(since 2.2.0). Use it to follow a project at a glance, to show a badge in a README, or to gate a pipeline on a minimum
score.

## Contents

- [How it works](#how-it-works)
- [See the score](#see-the-score)
- [How the score is computed](#how-the-score-is-computed)
- [Refresh the score](#refresh-the-score)
- [Count review items with strict](#count-review-items-with-strict)
- [Follow the trend](#follow-the-trend)
- [Add a badge to a README](#add-a-badge-to-a-readme)
- [Publish a shields.io endpoint](#publish-a-shieldsio-endpoint)
- [Gate a pipeline on the score](#gate-a-pipeline-on-the-score)
- [Use the score in scripts](#use-the-score-in-scripts)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## How it works

- `jccs score` never analyses a file: checks belong to `jccs check`. It reads the snapshot of the last **full**
  `jccs check` of the project, the same one as [`jccs stats`](statistics.md).
- Without `--strict`, the score is the one the recorded check computed: `jccs history` and `jccs stats` show the same
  value.
- It writes nothing, except the badge file you ask for with `--badge`: no history row, no `.JCCS/status`, no
  snapshot.
- It takes no path and none of the selection flags of `jccs check`. `-r <path>` names the project, from any of its
  folders.
- The exit code is `0`, or `84` when the score is below [`--fail-under`](#gate-a-pipeline-on-the-score).

## See the score

From any folder of the project, after a full `jccs check`:

```bash
jccs check
jccs score
```

The output of `jccs score` looks like this:

```text
jccs score  /home/user/demo  (last check 2026-12-22 09:38, jccs 3.8.0)

Score    63/100 (D)                 100 is best; A from 90, B 80, C 70, D 60, E 50, F below
Density  6.0 per kLOC               weighted failing findings: fatal 10, major 3, minor 1
Counted  fatal 0  major 1  minor 3  failing findings (fail on minor)
Lines    42                         non-blank lines of code
Trend    +25 since 2026-12-22       score then: 38
```

The header names the project root, the local time of the scored check and the **JCCS** version that ran it. Each
line ends with what its value means:

| Line      | Content                                                                                 |
|-----------|-----------------------------------------------------------------------------------------|
| `Score`   | Score out of 100 and its grade                                                          |
| `Density` | Weighted failing findings per 1000 lines of code, with 1 decimal                        |
| `Counted` | Failing findings of each severity; `review` is added with `--strict`                    |
| `Lines`   | Non-blank lines of the analysed files, at the time of the check                         |
| `Trend`   | Change since a reference check and its score; `-` when earlier runs used other rulesets |

## How the score is computed

The score uses the failing findings of the check, the ones that make `jccs check` fail (at or above `fail_on`):

```text
weighted = 10 * fatal + 3 * major + 1 * minor (+ 0.5 * review with --strict)
kLOC     = lines of code / 1000, at least 1
density  = weighted / kLOC
score    = 100 / (1 + density / 10), rounded half up
```

| Grade | Score      |
|-------|------------|
| `A`   | 90 to 100  |
| `B`   | 80 to 89   |
| `C`   | 70 to 79   |
| `D`   | 60 to 69   |
| `E`   | 50 to 59   |
| `F`   | below 50   |

- **Weights:** a `fatal` finding weighs 10, a `major` 3, a `minor` 1, an `info` finding 0. They are fixed, so scores
  compare across projects.
- **kLOC:** a project under 1000 lines counts as 1000 lines. A small project is not punished harder for each
  finding than a large one.
- **Density 10 halves the score:** 10 weighted points per 1000 lines give 50. No failing finding gives 100.
- **Review items:** they weigh 0, unless you add [`--strict`](#count-review-items-with-strict).

In the example, 1 `major` and 3 `minor` findings give `weighted = 3 + 3 = 6`. The 42 lines count as 1 kLOC, so the
density is 6 and the score is `100 / 1.6 = 62.5`, rounded half up to `63`: grade `D`.

> [!NOTE]
> The score follows the project `fail_on`. With `fail_on = major` in `.JCCS/jccs.ini`, `minor` findings do not
> fail the check, so they do not lower the score.

## Refresh the score

Each recorded full `jccs check` replaces the snapshot, and so the score. A check limited by paths, `--only` or
`--include`, and a check run with `--no-history`, `--ci`, `--stdin` or `--fix --diff` keeps the previous one. The full
table is in [Keep the statistics up to date](statistics.md#keep-the-statistics-up-to-date).

After an edit, run a full check again, then the score:

```bash
jccs check --fix
jccs score
```

Until the next recorded full check, `jccs score` shows the same value, even after you edit the sources.

## Count review items with strict

`--strict` scores the snapshot as `jccs check --strict` would: every severity fails, and each heuristic review item
weighs 0.5. Manual review items never count.

```bash
jccs score --strict
```

The output looks like this:

```text
jccs score  /home/user/demo  (last check 2026-12-22 09:38, jccs 3.8.0)

Score    54/100 (E)                           100 is best; A from 90, B 80, C 70, D 60, E 50, F below
Density  8.5 per kLOC                         weighted failing findings: fatal 10, major 3, minor 1, review 0.5
Counted  fatal 0  major 1  minor 3  review 5  strict: every severity and review items count
Lines    42                                   non-blank lines of code
```

The 5 heuristic review items add `2.5` to the weighted sum: `100 / (1 + 8.5 / 10) = 54.1`, rounded to `54`. No new
check runs: the counts are recomputed from the snapshot.

> [!NOTE]
> `--strict` shows no trend: the history keeps the normal score of each check, not the strict one, so the two
> cannot be compared.

## Follow the trend

The `Trend` line compares the score with a reference check of the same project, chosen in the
[history](history.md):

1. The newest recorded full check started before today (local time), with the same rule selection and rulesets.
2. Otherwise, the oldest recorded full check of today, with the same rule selection and rulesets.
3. Never the scored check itself.

Without such a check, or without a readable history, the `Trend` line is left out. The rule selection is the
`--only`, `--include`, `--exclude` and `--override` values with the project configuration: a check with another
selection is never a reference. The delta is signed: `+25`, `-2`, `+0`.

Since 3.0.0, a check with other [rulesets](selecting-rules.md) is never a reference either: its rules and codes
differ. When every earlier check used other rulesets, the `Trend` line says so. After
`jccs check --ruleset linux`, the demo project gives:

```bash
jccs score
```

```text
jccs score  /home/user/demo  (last check 2026-12-22 09:39, jccs 3.8.0)

Score    56/100 (E)                 100 is best; A from 90, B 80, C 70, D 60, E 50, F below
Density  8.0 per kLOC               weighted failing findings: fatal 10, major 3, minor 1
Counted  fatal 0  major 2  minor 2  failing findings (fail on minor)
Lines    43                         non-blank lines of code
Trend    -                          not compared: the earlier runs used other rulesets
```

The JSON output then has `"trend": null`.

## Add a badge to a README

`--badge <path>` also writes the score as an SVG badge, after the text. Missing parent folders are created, and the
file is replaced in one step:

```bash
jccs score --badge docs/coding-style.svg
```

The badge reads `coding style` on grey, then the score and grade (`63 D`) on the grade colour:

| Grade | Colour    |
|-------|-----------|
| `A`   | `#4c1`    |
| `B`   | `#97ca00` |
| `C`   | `#a4a61d` |
| `D`   | `#dfb317` |
| `E`   | `#fe7d37` |
| `F`   | `#e05d44` |

The file holds no script, no external reference and no date: the same score always gives the same bytes, so
committing it again changes nothing until the score changes. Show it in the project `README.md`:

```markdown
![Coding style score](docs/coding-style.svg)
```

> [!NOTE]
> `jccs check` checks the badge too: it adds one line of code and a manual review item (`C-O1`). Add it to
> `exclude` in `.JCCS/jccs.ini` (`exclude = docs/coding-style.svg`) to leave it out.

Changing `exclude` changes the rule selection: the next checks start a new [trend](#follow-the-trend).

## Publish a shields.io endpoint

`--shields` prints the [shields.io endpoint](https://shields.io/badges/endpoint-badge) JSON instead of the text:

```bash
jccs score --shields > coding-style.json
```

The file holds:

```json
{"schemaVersion": 1, "label": "coding style", "message": "63 D", "color": "yellow"}
```

The colour names are `brightgreen` (A), `green` (B), `yellowgreen` (C), `yellow` (D), `orange` (E) and `red` (F).
Publish the file at a public URL, for example with your CI pages or as a pipeline artifact. Then show the badge,
where `<url>` is the URL of the JSON file, URL-encoded:

```markdown
![Coding style score](https://img.shields.io/endpoint?url=<url>)
```

`--shields` cannot be used with `--json` (exit code `2`). `--badge` works with both.

## Gate a pipeline on the score

`--fail-under <n>` exits with exit code `84` when the score is below `<n>`, from `0` to `100`. The output is printed
first, and the badge is written, either way:

```bash
jccs score --fail-under 80
echo $?
```

With the demo project, the output ends with:

```text
Trend    +25 since 2026-12-22       score then: 38
84
```

`jccs score` needs a recorded check, and `jccs check --ci` is never recorded. In a pipeline, record the check with
[`--exit-zero`](../reference/cli/check.md#--exit-zero), so that findings alone do not stop the job, then gate on the
score:

```bash
jccs check --exit-zero --no-color --report json:jccs.json
jccs score --fail-under 80 --badge coding-style.svg
```

- `--exit-zero` turns exit code `84` into `0` only. A crash (`1`), a bad command line (`2`), an invalid configuration
  (`3`) or an environment problem (`4`) still stops the job.
- The history lives in `~/.JCCS-global`, or in `JCCS_GLOBAL_DIR`. A fresh CI job starts with an empty history: the
  score is there, the trend is not.
- `jccs check --ci` stays the gate on findings. To run both gates, run `jccs check --ci` in its own step.

> [!WARNING]
> With this recipe, a project above the score passes even with failing findings. Keep `jccs check --ci` as the gate
> when every finding must block a merge.

## Use the score in scripts

`--json` prints one JSON object instead of the text:

```bash
jccs score --json
```

```json
{
  "schema_version": 2,
  "project": {
    "id": "7cc4e1a241d36c2c",
    "root": "/home/user/demo"
  },
  "source": "last",
  "run": {
    "id": 27,
    "started_at": "2026-12-22T08:38:28Z",
    "version": "3.10.0",
    "scope": "full",
    "selection": "b9ecb51c57430c50",
    "fail_on": "minor",
    "strict": false,
    "exit_code": 84,
    "score": 63,
    "grade": "D",
    "rulesets": {
      "c": "jccs:epitech",
      "make": "jccs:make"
    }
  },
  "score": 63,
  "grade": "D",
  "weighted": 6.0,
  "lines": 42,
  "density": 6.0,
  "strict": false,
  "counts": {
    "fatal": 0,
    "major": 1,
    "minor": 3,
    "review": 0
  },
  "trend": {
    "delta": 25,
    "reference_run": 25,
    "since": "2026-12-22T08:38:27Z"
  },
  "fail_under": null,
  "passed": true
}
```

| Field            | Content                                                                                   |
|------------------|-------------------------------------------------------------------------------------------|
| `schema_version` | Always `2`                                                                                |
| `project`        | `id` (identifier of the project, as in `jccs history`) and `root`                         |
| `source`         | Always `last`: the score comes from the last full check                                   |
| `run`            | The scored check, as in `jccs stats --json`: history `id`, `started_at` (UTC), `rulesets` |
| `score`, `grade` | The score from 0 to 100 and its grade                                                     |
| `weighted`       | Weighted sum of the failing findings                                                      |
| `lines`          | Lines of code                                                                             |
| `density`        | Weighted failing findings per kLOC, with 3 decimals                                       |
| `strict`         | Whether `--strict` was given                                                              |
| `counts`         | Failing findings per severity, and `review` (heuristic review items, `0` without strict)  |
| `trend`          | `delta`, `reference_run` (history id) and `since` (UTC start of the reference), or `null` |
| `fail_under`     | The `--fail-under` value, or `null`                                                       |
| `passed`         | `false` only when `--fail-under` is given and the score is below it                       |

With `--strict`, `run.score` stays the recorded score, while `score` is the strict one. `trend` is `null` without a
reference check, with `--strict`, and when every earlier check used other rulesets.

Since 3.0.0, `schema_version` is `2`: `run` holds the `rulesets` of the check, and `trend` only compares checks
that used the same rulesets.

## Troubleshooting

| Message or problem                                        | Cause and fix                                            |
|-----------------------------------------------------------|----------------------------------------------------------|
| `No recorded check for '<root>'.`                         | No recorded full check yet: run `jccs check`             |
| `score reads the recorded checks, and neither HOME ...`   | No global folder: set `JCCS_GLOBAL_DIR` (absolute)       |
| `JCCS_GLOBAL_DIR must be an absolute path (got 'rel').`   | Use an absolute path in `JCCS_GLOBAL_DIR`                |
| `Cannot read the snapshot '<file>': ...`                  | Broken snapshot: run `jccs check` to rewrite it          |
| `Cannot write '<file>': Permission denied.`               | The badge path is not writable: choose another path      |
| The score does not change after an edit                   | Expected: run a full `jccs check` to refresh it          |
| `Flags '--json', '--shields' cannot be used together.`    | Choose one output: drop one of the two flags             |
| `--fail-under must be between 0 and 100 (got 101).`       | Use a value from `0` to `100`                            |
| `Unexpected argument 'src' for 'score'.`                  | `jccs score` takes no path: it scores the whole project  |
| `Unknown flag '--only' for 'score'.`                      | Selection flags belong to `jccs check`                   |
| `Unknown flag '--last' for 'score'.`                      | Not needed: `jccs score` always scores the last check    |
| No `Trend` line                                           | No reference check yet, or another rule selection        |
| `not compared: the earlier runs used other rulesets`      | Expected: earlier checks used other rulesets             |
| `No recorded check` right after an update to 3.0.0        | 2.x history is not read: run `jccs check` again          |

The global folder, snapshot and badge messages end with exit code `4`, the usage errors with exit code `2`. A missing
snapshot prints this hint:

```text
jccs: error: No recorded check for '/home/user/demo'.
hint: Run 'jccs check' on the whole project first (runs with --no-history, --ci or paths are not kept).
```

When the badge cannot be written, the score is printed before the error.

## See also

- [`jccs score` reference](../reference/cli/score.md): every flag of `jccs score`
- [Statistics](statistics.md): see which rules and files lower the score
- [History](history.md): follow the score of every recorded check over time
- [Other CI](../integrations/ci-other.md): install and run **JCCS** in a pipeline
- [Exit codes](../reference/exit-codes.md): what each exit code means
