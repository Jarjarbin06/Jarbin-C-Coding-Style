# Follow your progress with the history

[Documentation](../README.md) › Guides › History

**JCCS** records a summary of each `jccs check` run, so you can see how the findings and the score of a project
change over time, and list every project you checked.

```text
jccs history  /home/user/demo  (full runs, newest first)

Date              Version  Scope  Files  Fatal  Major  Minor  Info  Counted  Supp.  Score  Delta  Commit
2026-12-15 16:15  3.7.0    full       1      0      0      0     4        0      2  100 A     -1  4c53290
2026-12-15 16:15  3.7.0    full       1      0      0      1     5        1      0  91 A       -  a8d7ef3
```

## Contents

- [How it works](#how-it-works)
- [See the runs of a project](#see-the-runs-of-a-project)
- [Draw a chart](#draw-a-chart)
- [Compare runs of other rulesets](#compare-runs-of-other-rulesets)
- [List every project](#list-every-project)
- [Forget a project](#forget-a-project)
- [See what changed since the last run](#see-what-changed-since-the-last-run)
- [Files of the global folder](#files-of-the-global-folder)
- [Turn the history off](#turn-the-history-off)
- [Use the history in scripts](#use-the-history-in-scripts)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## How it works

- Each `jccs check` adds one row to `~/.JCCS-global/history-3.sqlite`, a file of your home directory shared by every
  project. The folder is created by the first recorded run, readable by you only.
- A row holds counts, the score, the **JCCS** version, the time, the duration, the git branch and commit, and, since
  3.0.0, the ruleset of each language. It never holds source code nor finding messages.
- A run is **full** when it checks the whole project, and **partial** when it is limited by paths, `--changed-only`,
  `--stdin-filelist`, `--only` or `--include`. `jccs history` shows the full runs unless you ask for every run.
- These runs are not recorded: `--no-history`, `--ci`, `--stdin`, `--fix --diff`, `--no-suppressions`,
  `--no-addons` (or `JCCS_DISABLE_ADDONS`), and runs that end with an error.
- The runs of [`jccs watch`](watch.md) are never recorded, and never replace the snapshot below.
- Each project keeps its last 500 runs; older ones are removed.
- A recorded full run also replaces the project's snapshot, `~/.JCCS-global/projects-3/<id>.json`, which
  [`jccs stats`](statistics.md) and `jccs check --since-last` read. A partial run keeps the previous snapshot.
- Since 3.0.0, the history starts again: rule IDs changed, so 2.x runs cannot be compared with new ones. The 2.x
  `history.sqlite` and `projects/` stay in the global folder, and **JCCS** never reads them.

> [!NOTE]
> The history never changes the result of a check. When it cannot be written (full disk, broken file), `jccs check`
> prints a warning and gives the same exit code.

Until the project has a run recorded by **JCCS** 3.0.0, `jccs history` names the 2.x file when it exists:

```text
History starts again with JCCS 3.0.0 (rule IDs changed); 2.x runs are kept in /home/user/.JCCS-global/history.sqlite.
no history yet
```

## See the runs of a project

From any folder of the project:

```bash
jccs history
```

| Column  | Meaning                                                                   |
|---------|---------------------------------------------------------------------------|
| Date    | Start of the run, local time                                              |
| Scope   | `full` or `partial`                                                       |
| Fatal…  | Findings of each severity, shown or hidden by `--min-severity`            |
| Counted | Findings that count toward failure                                        |
| Supp.   | Findings an inline directive suppressed, outside the other counts         |
| Score   | Score from 0 to 100 and its grade, from A (best) to F                     |
| Delta   | Change of Counted since the previous row; `-` for other rulesets          |
| Commit  | First 7 characters of the git commit, `-` outside git                     |

A Delta of `-1` means one finding less. The oldest row has none. Since 3.5.0, Supp. counts the findings that
[inline directives](suppressing-findings.md) suppressed; it is `0` for the runs recorded before.

Choose the rows:

| Command                            | Shows                                              |
|------------------------------------|----------------------------------------------------|
| `jccs history --all-scopes`        | Partial runs too                                   |
| `jccs history --limit 50`          | The last 50 runs (default 20, `0` for all)         |
| `jccs history --since 7d`          | The runs of the last 7 days (`30m`, `12h`, `2w`)   |
| `jccs history --since 2026-11-01`  | The runs since that date, from midnight            |
| `jccs history -r ~/other-project`  | The runs of another project                        |

With `--all-scopes`, the Scope column shows the partial runs, here a run of `jccs check main.c`:

```bash
jccs history --all-scopes --limit 2
```

```text
jccs history  /home/user/demo  (all runs, newest first)

Date              Version  Scope    Files  Fatal  Major  Minor  Info  Counted  Supp.  Score  Delta  Commit
2026-12-22 09:35  3.7.0    partial      1      0      0      0     4        0      1  100 A     +0  457c383
2026-12-22 09:35  3.7.0    full         1      0      0      0     4        0      1  100 A      -  457c383
```

A value of `--since` that is neither a date nor a duration stops with exit code `2`:

```text
jccs: error: Invalid --since value '3x'.
hint: Give a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).
```

## Draw a chart

Since 3.9.0, the [HTML report](../reference/report-formats.md#html) of `jccs check --report html:<file>` draws the
findings per severity, the score and the findings of the five main rules over the last 50 full runs. In the
terminal, `--graph` draws one column per run, oldest on the left:

```bash
jccs history --graph
```

```text
counted  2 full runs  max 2  min 1  last 1
█▁
2026-12-10
```

`--metric` chooses what is drawn:

| `--metric`          | Draws                                                 |
|---------------------|-------------------------------------------------------|
| `counted` (default) | Findings that count toward failure                    |
| `score`             | The score                                             |
| `severity`          | One row per severity, on the same scale               |

```bash
jccs history --graph --metric severity
```

```text
severity  2 full runs  max 9  min 0
fatal  ▁▁
major  ▁▁
minor  ▃▂
info   ██
       2026-12-10
```

```bash
jccs history --graph --metric score
```

```text
score  2 full runs  max 100  min 91  last 100
▁█
2026-12-22
```

The chart is as wide as your terminal: with more runs than columns, it shows the newest ones. When the output is not
UTF-8, it uses ASCII characters instead of blocks.

## Compare runs of other rulesets

Since 3.0.0, each run records the [ruleset](selecting-rules.md) of each language. Runs with other rulesets check other
rules, so **JCCS** compares only runs with the same rulesets. After a run with `jccs check --ruleset linux`, the same
project gives:

```bash
jccs history
```

```text
jccs history  /home/user/demo  (full runs, newest first)

Date              Version  Scope  Files  Fatal  Major  Minor  Info  Counted  Supp.  Score  Delta  Commit
2026-12-22 09:34  3.7.0    full       1      0      0      0     7        0      0  100 A      -  457c383
2026-12-22 09:34  3.7.0    full       1      0      0      0     4        0      0  100 A     -1  457c383
2026-12-22 09:34  3.7.0    full       1      0      0      1     4        1      0  91 A       -  b92f878

Runs are compared only with the same rulesets (Delta -): c=linux; c=epitech, make=make.
```

- **Delta:** `-` when the previous row used other rulesets. The note under the table lists the rulesets of the rows,
  newest first.
- **Chart:** `jccs history --graph` draws only the runs with the rulesets of the newest run, and says how many it
  leaves out:

  ```text
  counted  1 full runs  max 0  min 0  last 0
  ▄
  2026-12-22
  2 run(s) with other rulesets left out; the chart shows the runs with c=linux.
  ```

- **Score:** the trend of [`jccs score`](score.md) also compares runs with the same rulesets only.
- **Addons:** when the rows used other [addon](addons.md) versions, a second note lists them, newest first. After a
  project enables the `python` addon, a run with it follows runs without addons:

  ```text
  Runs are compared only with the same rulesets (Delta -): c=epitech, make=make, python=pep8; c=epitech, make=make.

  Runs used other addons: python 1.4.0; none.
  ```

## List every project

```bash
jccs history --projects
```

```text
Path             Last run          Result  Score  Runs
/home/user/demo  2026-12-10 14:09  FAILED  91 A      2
```

Result and score come from the last full run. A project whose folder no longer exists is marked `(missing)`.

## Forget a project

Remove the runs of the current project:

```bash
jccs history --forget
```

**JCCS** asks for a confirmation; answer `y` or `yes`. Add `-y` to skip the question, for example in a script. Use
`--forget --all` to remove every project. The history file itself stays.

`--forget` also deletes the snapshot of the project, and `--forget --all` every snapshot: `jccs stats` then has
nothing to show until the next full `jccs check`.

```bash
jccs history --forget -y
```

```text
forgot 3 runs of /home/user/demo
```

## See what changed since the last run

Since 2.2.0, `jccs check --since-last` compares the run with the snapshot of the last recorded full run, and shows
only the findings that are new:

```bash
jccs check --since-last
```

The summary gets one more line before the result:

```text
New: 1  Fixed: 1
```

The snapshot is read before the analysis: the run compares with the previous one, then, when it is a recorded full
run, becomes the reference of the next one. Without a snapshot (first run, `--forget`, history off), every finding is
new and the line ends with `(no previous run)`. [Show only what changed](reports.md#show-only-what-changed) describes
the counts and the reports.

Since 3.5.0, a finding of the reference run that an [inline directive](suppressing-findings.md) now suppresses is
not counted as fixed but after `Suppressed:`, shown when it is not `0`. A finding whose directive is removed is new
again. Like `New` and `Fixed`, it counts only the findings at or above `--min-severity`:

```text
New: 0  Fixed: 0  Suppressed: 1
```

## Files of the global folder

The global folder is `~/.JCCS-global`, or `JCCS_GLOBAL_DIR` when it is set. It is shared by every project and
readable by you only (folders `0700`, files `0600`):

| Path                   | Content                                              | Written by    |
|------------------------|------------------------------------------------------|---------------|
| `history-3.sqlite`     | One row per recorded run: counts, score, git commit  | `jccs check`  |
| `projects-3/<id>.json` | Snapshot of the last full run of each project        | `jccs check`  |
| `config.ini`           | Settings of every project on your login              | You           |
| `backups/`             | Copies of `.JCCS/` saved by `jccs --clean-all`       | `--clean-all` |
| `history.sqlite`       | 2.x history, kept but never read since 3.0.0         | **JCCS** 2.x  |
| `projects/<id>.json`   | 2.x snapshots, kept but never read since 3.0.0       | **JCCS** 2.x  |

`<id>` is the project identifier shown by `jccs history --json`. A snapshot holds the rulesets of the run
(`run.rulesets`) and, for each diagnostic, its fingerprint, qualified rule ID, severity, path and line, whether it
counted, and whether it is a review item or has a safe fix, plus the lines of code of each file. It never holds source
code, finding messages nor columns. Delete the 2.x files when you no longer need them.

## Turn the history off

| For                         | Do                                                                                    |
|-----------------------------|---------------------------------------------------------------------------------------|
| One run                     | `jccs check --no-history`                                                             |
| One project                 | `history = false` in `[jccs]` of `.JCCS/jccs.ini`                                     |
| Every project on your login | `history = false` in `[jccs]` of `~/.JCCS-global/config.ini`; it wins over projects   |

Change the number of runs kept with `limit` in a `[history]` section, in either file (10 to 100000):

```ini
[history]
limit = 100
```

See [Configuration file](../reference/configuration-file.md#history) for both files.

## Use the history in scripts

`--json` prints the runs, or the projects with `--projects`:

```bash
jccs history --json --limit 1
```

The object holds `schema_version`, the `project` (`id`, `root`), the `scopes` listed and the `runs`, each with its
counts, score, `delta` and `git` branch and commit. Since 3.0.0, each run also has `rulesets` (and `addons` when
the run used any), and `delta` is `null` when the previous run used other rulesets:

```json
"rulesets": {
  "c": "jccs:linux"
}
```

Since 3.5.0, `schema_version` is `3` (`2` from 3.0.0 to 3.4.x): each run also has `suppressed`, the findings
inline directives suppressed, `0` for a run recorded before 3.5.0:

```json
"hidden": 4,
"suppressed": 2,
"score": 100,
```

Since 3.9.0, `schema_version` is `4`: each run also has `rules`, the findings of each rule, counted or not, by
qualified rule ID; it is `null` for a run recorded before 3.9.0. The history file moves to schema `5` at the first run
of 3.9.0: an older **JCCS** then stops reading it, with `History store written by a newer jccs`.

```json
"rules": {
  "jccs:epitech/global_scope/trailing_spaces": 1,
  "jccs:epitech/layout_inside_a_function_scope/spaces": 1
}
```

Set `JCCS_GLOBAL_DIR` to an absolute path to keep the history somewhere else than `~/.JCCS-global`, for example on a
machine whose home is read-only.

## Troubleshooting

| Message or problem                              | Cause and fix                                                                         |
|-------------------------------------------------|---------------------------------------------------------------------------------------|
| `no history yet`                                | No recorded run in this project: run `jccs check` without `--ci`                      |
| `warning: history not recorded: ...`            | The history file cannot be written: the reason follows. The check result is unchanged |
| `No history: neither JCCS_GLOBAL_DIR nor ...`   | Neither variable is set (exit code `4`): set `JCCS_GLOBAL_DIR` to an absolute path    |
| `Cannot read the history store ...`             | The store is damaged (exit code `4`): run `jccs doctor --fix`, or move the file aside |
| `warning: history snapshot not written: ...`    | The snapshot cannot be written: `jccs stats` keeps showing the previous full run      |
| `warning: global config ignored: ...`           | `~/.JCCS-global/config.ini` is invalid: fix the key named in the message              |
| `History store written by a newer jccs`         | A newer **JCCS** upgraded the file: update **JCCS**                                   |
| `--forget asks for a confirmation and needs ...`| No terminal to ask: add `-y`                                                          |
| Runs of a moved project are missing             | A project is identified by its folder: the moved folder starts a new history          |
| `History starts again with JCCS 3.0.0 ...`      | Runs of **JCCS** 2.x are not read: the next `jccs check` starts the new history       |
| Delta `-` on a run that changed                 | The previous row used other rulesets: runs are compared only with the same rulesets   |

## See also

- [`jccs history` reference](../reference/cli/history.md): every flag of `jccs history`
- [Shell prompt](../integrations/shell-prompt.md): show the last result in your prompt
- [Statistics](statistics.md): see which rules and files held the findings at the last full check
- [Score](score.md): read the score of the last check, show a badge, gate a pipeline
- [Environment variables](../reference/environment-variables.md): `JCCS_GLOBAL_DIR`
