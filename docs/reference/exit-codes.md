# Exit codes

[Documentation](../README.md) › Reference › Exit codes

Every exit code of `jccs`, which command returns it, and the flags of `jccs check` that change it. Use this page to
write scripts and CI jobs that react to the result of a run.

## Contents

- [Codes](#codes)
- [Codes by command](#codes-by-command)
- [When `jccs check` fails](#when-jccs-check-fails)
- [Flags that change the code](#flags-that-change-the-code)
- [Causes of each error code](#causes-of-each-error-code)
- [See also](#see-also)

## Codes

| Exit code | Meaning                                       |
|----------:|-----------------------------------------------|
| `0`       | No failing finding                            |
| `84`      | Findings at or above the threshold            |
| `1`       | A check or a frontend crashed                 |
| `2`       | Bad command line                              |
| `3`       | Invalid configuration                         |
| `4`       | Environment problem (git, network, files)     |
| `5`       | Time budget of `--timeout` exceeded           |
| `10`      | `jccs update --check`: an update is available |
| `130`     | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>)    |

- `0` also means success for the commands that do not check code.
- `84` is the failure code of the **Epitech** convention. `jccs check` also returns it, since 2.2.0, when a severity
  has more findings than its [`[limits]`](configuration-file.md#limits). `jccs test` returns it when a test fails.
- `1` is also returned for an internal error of **JCCS**. The message suggests setting `JCCS_DEBUG=1` to print the
  traceback: see [Environment variables](environment-variables.md).
- `4` is also returned, since 3.6.0, by any command when a **Python** module of a dependency is missing: the
  installation is incomplete. See [A Python module is missing](../troubleshooting.md#a-python-module-is-missing).
- `3` covers both the configuration file and rule files.
- `4` is also returned, since 3.9.2, by `jccs check` when a check needs more memory than its budget
  (`[jccs] max_memory`, `--max-memory`): see [When `jccs check` fails](#when-jccs-check-fails).
- `5` is returned since 3.6.0 by `jccs check --timeout` when the run reaches its time budget: see
  [When `jccs check` fails](#when-jccs-check-fails).

A script reads the code from `$?`, right after the command:

```bash
jccs check --ci --super-silent
echo "exit code: $?"
```

For a project with two `minor` findings, the output is:

```text
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
exit code: 84
```

## Codes by command

| Command                                | `0` | `84` | `1` | `2` | `3` | `4` | `5` | `10` | `130` |
|----------------------------------------|-----|------|-----|-----|-----|-----|-----|------|-------|
| [`jccs check`](cli/check.md)           | ✓   | ✓    | ✓   | ✓   | ✓   | ✓   | ✓   | ✗    | ✓     |
| [`jccs format`](cli/format.md)         | ✓   | ✓    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✓     |
| [`jccs watch`](cli/watch.md)           | ✓   | ✗    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✗     |
| [`jccs rule`](cli/rule.md)             | ✓   | ✗    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✓     |
| [`jccs info`](cli/info.md)             | ✓   | ✗    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✓     |
| [`jccs update`](cli/update.md)         | ✓   | ✗    | ✓   | ✓   | ✗   | ✓   | ✗   | ✓    | ✓     |
| [`jccs test`](cli/test.md)             | ✓   | ✓    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✓     |
| [`jccs history`](cli/history.md)       | ✓   | ✗    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✓     |
| [`jccs prompt`](cli/prompt.md)         | ✓   | ✗    | ✓   | ✓   | ✗   | ✗   | ✗   | ✗    | ✓     |
| [`jccs explain`](cli/explain.md)       | ✓   | ✗    | ✓   | ✓   | ✗   | ✗   | ✗   | ✗    | ✓     |
| [`jccs stats`](cli/stats.md)           | ✓   | ✗    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✓     |
| [`jccs score`](cli/score.md)           | ✓   | ✓    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✓     |
| [`jccs doctor`](cli/doctor.md)         | ✓   | ✗    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✓     |
| [`jccs init`](cli/init.md)             | ✓   | ✗    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✓     |
| [`jccs ui`](cli/ui.md)                 | ✓   | ✗    | ✓   | ✓   | ✗   | ✓   | ✗   | ✗    | ✗     |
| [`jccs addons`](cli/addons.md)         | ✓   | ✗    | ✓   | ✓   | ✓   | ✗   | ✗   | ✗    | ✓     |
| [`jccs`](cli/global.md) (global flags) | ✓   | ✗    | ✓   | ✓   | ✓   | ✓   | ✗   | ✗    | ✓     |

- `jccs info` returns `3` when `--config-path` reads an invalid configuration, and `4` when `--check-env` finds a
  failing check.
- `jccs rule --validate` returns `3` when the rule file is invalid or one of its examples fails.
- `jccs --paths` returns `3` when the configuration file is invalid.
- `jccs --clean`, `--clean-all`, `--restore` and `--clean-backups` return `4` when a file cannot be removed, backed up
  or restored, or when the last three find no global directory (neither `HOME` nor `JCCS_GLOBAL_DIR`).
- `jccs history` returns `4` when the history file `~/.JCCS-global/history-3.sqlite` is unreadable, corrupt, or written
  by a newer **JCCS**, when `JCCS_GLOBAL_DIR` is not absolute, or, since 3.9.1, when there is no global directory
  (neither `HOME` nor `JCCS_GLOBAL_DIR`).
- `jccs explain` returns `2` for an unknown code, a category name, a 2.x rule ID, an unknown check of a known rule, or a
  `--config` path without a configuration file. An invalid configuration or custom rule only prints a warning: the
  built-in values are shown and the exit code is `0`.
- `jccs stats` returns `0` whatever the findings: it never fails on them, and it never analyses files. It returns `2`
  for `--top 0`, an unknown `--by` section, `--graph` with `--json`, a path or a flag it does not take, and `4` when
  there is no global directory (neither `HOME` nor `JCCS_GLOBAL_DIR`), when the project has no recorded full
  `jccs check`, or when the snapshot `~/.JCCS-global/projects-3/<id>.json` is unreadable.
- `jccs score` returns `84` only when the score is below `--fail-under`, never because of findings alone. It returns
  `2` for `--json` with `--shields`, a `--fail-under` value outside `0` to `100`, a path or a flag it does not take,
  and `4` when there is no global directory, when the project has no recorded full `jccs check`, when the snapshot is
  unreadable, or when the `--badge` file cannot be written (the score is printed first). It never returns `3`.
- `jccs doctor` returns `4` when at least one check is an `error`, after the repairs with `--fix`; warnings never
  change the code. An invalid configuration is reported as a check, so it never returns `3`. It returns `2` for `-y`
  without `--fix`, an unknown `--only` group, a `-r` path that is not a directory, and `--fix` without a terminal and
  without `-y`.
- `jccs watch` returns `0` when you stop it with `q` + <kbd>Enter</kbd>, <kbd>Ctrl</kbd>+<kbd>C</kbd> or `SIGTERM`,
  never `84` or `130`: the result of each run is in its output, `.JCCS/status` and `JCCS_EXIT`. It returns `2` for a
  flag it does not take (`--fix`, `--ci`, `-o`...), `-f junit|sarif|github`, `--group-by` or `--top` with `-f json`
  and no text `--report`, `--notify-on` without notifications and an empty `--on-change`, `3` for an invalid
  configuration at start and `4` for a missing root at start. A problem after the start is shown as a run and never
  stops it. See [Watch a project](../guides/watch.md#exit-codes).
- `jccs init` returns `2` for an unknown preset name or a missing preset file, a `-r` path that is not a directory,
  `--preset` on an edited `.JCCS/jccs.ini` without `--force`, and three invalid answers to a wizard question. It
  returns `3` when the preset is invalid or written for **JCCS** 2.x (`schema = 1`), and `4` for `--hooks git` outside a
  git work tree, a hook or completion file it did not write (without `--force`), a `.pre-commit-config.yaml` it cannot
  edit, `--install-completion` without a supported shell, and a write error. See
  [Set up a project](../guides/init.md#exit-codes).
- `jccs ui` returns `0` when you quit it, whatever the results of the checks it ran, and `1` after a crash, with the
  traceback in `~/.JCCS-global/logs/ui-<time>.log`. It returns `2` without a terminal, with `TERM` unset or `dumb`,
  for a `PATH` that is not a directory or more than one `PATH`, `--screen` without a project, and an unknown
  `--theme`, and `4` when **Textual** is missing or cannot be imported or the `--config` path has no file. An
  invalid configuration opens the UI on **Project** > **Configuration**, so it never returns `3`. See
  [Use the terminal UI](../guides/ui.md#exit-codes).
- `jccs addons` returns `3` when `--check` finds an addon that does not load, when `--show` names an `invalid` addon,
  and when the project configuration is invalid. A missing addon is a state of its listing, never an error. It
  returns `2` for a name that is not installed, a name without `--check`, and `--show` or `--check` with addons
  turned off. See [Use addons](../guides/addons.md#exit-codes).
- `jccs format` (since 3.10.0) returns `84` only with `--check` or `--diff` when a file would change, never because of
  findings: it never fails on the findings it cannot fix. It returns `1` when the format does not settle after 10
  passes (a bug of **JCCS**; the files are written anyway), `2` for `--select` of a rule without a layout fix and for
  `--stdin` with paths, `--diff` or `-p`, and `4` when a file cannot be written. Otherwise it returns the codes of
  `jccs check`. See [Format a project](../guides/formatting.md#exit-codes).
- Since 3.0.0, `jccs check` and `jccs rule` return `4` when an addon of `[addons] enable` is not installed or not in
  its version range, and `jccs check` returns `4` when no language is left to check because addons are turned off.
  An addon that does not load returns `3`. `jccs explain` prints a warning and shows the built-in values instead, and
  `jccs watch` shows the error as a run.

## When `jccs check` fails

`jccs check` counts the findings that reach the threshold, then compares the count with the tolerance:

| Diagnostic                                               | Counts toward failure                                              |
|----------------------------------------------------------|--------------------------------------------------------------------|
| Finding with severity at or above `fail_on`              | Yes                                                                |
| Finding below `fail_on`                                  | No                                                                 |
| Heuristic review item                                    | Only with `--strict` or `strict_heuristics`, at or above `fail_on` |
| Manual review item                                       | No                                                                 |
| `jccs/file-skipped`, `jccs/fix-rejected`, `jccs/timeout` | No                                                                 |

The run returns `84` when the count is greater than `max_errors`, else `0`. A crash of one check returns `1`, whatever
the count; the other checks still run and the report is written. Severities rank `info`, `minor`, `major`, `fatal`.

Since 3.6.0, a run that reaches the time budget of [`--timeout`](cli/check.md#--timeout) returns `5`, whatever the
count, unless a check crashed (`1`). The files it did not check get one `jccs/timeout` line each, the findings of the
files it checked are kept, and the result line names the budget:

```text
Result: TIMEOUT (time budget of 30 s exceeded: 2 file(s) not analysed; 0 finding(s) >= minor in the files analysed)
```

Since 3.9.2, a run with a memory budget ([`--max-memory`](cli/check.md#--max-memory) or
[`max_memory`](configuration-file.md#jccs)) returns `4`, whatever the count, when a file alone needs more than the
budget, or when the run reaches 95 % of it. It writes no report, no fix and no history entry:

```text
jccs: error: src/big.c needs about 181 MB, more than [jccs] max_memory = 256 MB.
hint: Raise max_memory (or --max-memory), exclude the file, or lower [jccs] max_file_size.
```

Since 3.8.0, a finding that a [baseline](../guides/adopting.md#hide-the-known-findings) hides, or that
[`--changed-lines`](cli/check.md#--changed-lines) leaves out, is not counted. `jccs check --baseline-write` returns
`0` once the file is written; a run that crashed (`1`) or reached `--timeout` (`5`) writes no file and keeps its code:

```text
jccs: baseline not written: time budget of 0.001 s exceeded: 1 file(s) not analysed; 0 finding(s) >= minor in the files analysed
```

Since 2.2.0, a project with a [`[limits]`](configuration-file.md#limits) section is also compared with them: the
findings of every severity are counted with the rules above, whatever `fail_on`, and one severity over its limit
returns `84`, even when the count is within `max_errors`. Since 3.9.1, a run with another `--ruleset` than the
configuration file ignores the limits, with a warning. See [Compare with grader limits](../guides/limits.md).

`fail_on` and `max_errors` come from the [configuration file](configuration-file.md#jccs), or from the flags below.
The result line gives the numbers used:

```text
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

With limits, the result line adds the verdict. Here `fail_on` alone would pass, and the limits fail the run:

```text
Result: FAILED (0 finding(s) >= fatal within max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 5/0, minor 12/3))
```

## Flags that change the code

| Flag                                                       | Effect on the exit code                                                                      |
|------------------------------------------------------------|----------------------------------------------------------------------------------------------|
| [`--fail-on <level>`](cli/check.md#--fail-on)              | Replaces `fail_on`: lowest severity that counts; the limits still count every severity       |
| [`--strict`](cli/check.md#--strict)                        | Threshold `info`, heuristic review items count; refused with another `--fail-on` (exit `2`)  |
| [`--max-errors <n>`](cli/check.md#--max-errors)            | Replaces `max_errors`: `84` only when more than `<n>` findings count                         |
| [`--exit-zero`](cli/check.md#--exit-zero)                  | Turns `84` into `0`, from findings or limits; `1`, `2`, `3`, `4` and `5` are kept            |
| [`--timeout <seconds>`](cli/check.md#--timeout)            | `5` when the run reaches the budget before it checked every file; refused with `--fix`       |
| [`--fix`](cli/check.md#--fix)                              | The code reflects the findings left after the fix; a file that cannot be rewritten gives `4` |
| [`--diff`](cli/check.md#--diff)                            | With `--fix`: the code of the analysis before the fix                                        |
| [`--rollback`](cli/check.md#--rollback)                    | `0` when every file is restored, `4` when a file edited since the fix is kept                |
| [`--interactive`](cli/check.md#--interactive)              | With `--fix`: `130` after <kbd>Ctrl</kbd>+<kbd>C</kbd>; `2` without a terminal               |
| [`--baseline <path>`](cli/check.md#--baseline)             | Known findings never count; `3` when the file is missing or invalid                          |
| [`--baseline-write <path>`](cli/check.md#--baseline-write) | `0` when the file is written, whatever the findings                                          |
| [`--changed-lines <ref>`](cli/check.md#--changed-lines)    | Only findings on changed lines count; `4` for an unknown ref or outside git                  |
| [`--max-memory <size>`](cli/check.md#--max-memory)         | `4` when the run needs more memory than the budget; `2` for a value that is not a size       |

Since 2.1.0, [`--min-severity`](cli/check.md#--min-severity) hides diagnostics below a severity from the output and
the reports, but never changes the exit code. Since 3.3.0, it also hides the diagnostics that count toward failure,
and the totals line names them: `Hidden: 37 below major (7 counted)`.

Since 2.2.0, [`--since-last`](cli/check.md#--since-last), [`--group-by`](cli/check.md#--group-by) and
[`--top`](cli/check.md#--top) change what is shown, never the exit code. With `--fix --interactive`,
<kbd>Ctrl</kbd>+<kbd>C</kbd> keeps the files fixed before it and returns `130`; the history and `.JCCS/status` are
not written.

`--exit-zero` changes only the process exit code: `run.exit_code` in the JSON report and `exitCode` in SARIF still
say `84`. See [Report formats](report-formats.md#run).

## Causes of each error code

| Exit code | Typical causes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
|----------:|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|       `1` | A rule check raised an error during the analysis (`jccs/internal-error`); the frontend of a language raised on a file (`jccs/analysis-error`); the settings validator of an addon raised something else than a configuration error; an unexpected error in **JCCS**; `jccs format` that does not settle after 10 passes (3.10.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|       `2` | Unknown command or flag, missing or invalid flag value, conflicting flags (such as `--baseline` with `--baseline-write`), flag not available in this version, unknown `--report` extension, 2.x rule ID or unknown ruleset in a flag, unknown `--report` format prefix (3.9.1), bad `-S` / `--override` value or argument (3.9.1), `-r` naming a file (3.9.1), NUL bytes in `--stdin-filelist` without `--null` (3.9.1), `--max-memory` value that is not a size or below `256M` (3.9.2), `jccs format --select` of a rule without a layout fix (3.10.0)                                                                                                                                                                                                                                          |
|       `3` | Invalid `jccs.ini` (unknown key, wrong value such as `cache = maybe`, older **JCCS** than `min_jccs_version`, schema `1` or `2` of **JCCS** 2.x, 2.x rule ID, unknown ruleset), invalid rule file, custom rule code without the `custom_prefix`, unknown selector, no active rule, invalid or 2.x preset, invalid `[addons]` or `[addon:<name>]`, unknown language, addon that does not load (manifest, API version, conflict between addons), addon setting or project file the addon refuses, unreadable project file of an addon language, baseline file missing, not valid JSON or of a newer schema (3.8.0), `jccs.ini` that is not UTF-8 text, not readable or not a regular file (3.9.1), `max_memory` that is not a size or below `256M` in `jccs.ini` or the global `config.ini` (3.9.2) |
|       `4` | `--root` directory missing, `--config` path without a file, file that cannot be read or written, unknown git ref or no git work tree for `--changed-only` or `--changed-lines`, git or network failure, a `jccs doctor` check in `error`, enabled addon not installed or out of range, no language left to check, a missing module of a dependency (broken installation), log that cannot be created or written (`--no-log` avoids it), standard output closed or full (3.9.1), a target that is not a regular file or cannot be read (3.9.1), a check that needs more memory than `max_memory` or `--max-memory` (3.9.2)                                                                                                                                                                         |
|       `5` | `jccs check --timeout` reached its time budget before it checked every file, or before the checks that span the file set                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
|     `130` | <kbd>Ctrl</kbd>+<kbd>C</kbd> during any command, except `jccs watch` (`0`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

Every error writes `jccs: error: <message>` on standard error, often followed by a `hint:` line.

## See also

- [Configuration file](configuration-file.md): `fail_on`, `max_errors` and `strict_heuristics`
- [`jccs check`](cli/check.md): every flag of the command
- [Report formats](report-formats.md): the exit code and reason inside each report
- [Troubleshooting](../troubleshooting.md): what to do for each error
