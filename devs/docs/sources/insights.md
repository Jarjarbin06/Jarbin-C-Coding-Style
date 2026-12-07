# insights

Code:    sources/insights/
Plans:   devs/plans/13-insights.md, devs/plans/14-watch-and-shell.md, devs/plans/05-configuration-system.md
Checked: 2026-12-07

Measures of a finished run: the coding-style score, the status file read by the shell prompt, and the run history
of the global directory.

## 1. Responsibility

`sources/insights/` turns the result of a check run into small, stable values: a score from 0 to 100 with a letter
grade, the one-line status file `.JCCS/status`, and one row per recorded run in the history store
`<global directory>/history.sqlite`.

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/environment.py`,
  `sources/diagnostics/model.py:Diagnostic`, `sources/engine/outcome.py:counts_toward_failure`,
  `sources/engine/api.py` (`CheckReport`, `analysis_settings`), `sources/engine/incremental.py:PlanSigner` and
  `sources/utils/git.py:git_run`; nothing else of `sources/`.
- It MUST NOT change a run: the score, the status and the history row are computed after the outcome and never feed
  the exit code.
- It MUST NOT create the JCCS directory; `write_status` writes into an existing `.JCCS/` only.
- Only `HistoryStore.open_writer` creates the global directory and the store; readers never create, write or migrate
  them.
- Callers: `sources/subcommands/check/handler.py` (score, status, recording) and
  `sources/subcommands/history/handler.py` (reading and forgetting).

## 2. Files

| File          | Holds                                                                                                         |
|---------------|---------------------------------------------------------------------------------------------------------------|
| `__init__.py` | Empty                                                                                                         |
| `score.py`    | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`, `ScoreCounts`, `Score`, `grade_of`, `compute_score`  |
| `score.py`    | `count_diagnostics`, `count_code_lines`, `score_files`                                                        |
| `recorder.py` | `STATUS_FILE_NAME`, `RunStatus`, `state_of`, `format_status`, `write_status`                                  |
| `recorder.py` | `utc_timestamp`, `git_metadata`, `selection_signature`, `build_run`                                           |
| `store.py`    | `GLOBAL_DIRECTORY_VARIABLE`, `GLOBAL_DIRECTORY_NAME`, `global_directory`, `project_id`                        |
| `store.py`    | `SCHEMA_VERSION`, `SCHEMA_STATEMENTS`, `MIGRATIONS`, `RunRecord`, `StoredRun`, `ProjectEntry`, `HistoryStore` |

## 3. Score

### 3.1 Formula

`score.py:compute_score(counts, lines)` implements plan 13 §7.1 with `fractions.Fraction`, so every platform gives
the same value:

```text
weighted = 10 * fatal + 3 * major + 1 * minor + 0 * info + 1/2 * review
units    = max(1, lines / 1000)
density  = weighted / units
score    = floor(100 / (1 + density / 10) + 1/2)        rounded half up, 0 to 100
```

| Constant           | Value                                     | Meaning                                         |
|--------------------|-------------------------------------------|-------------------------------------------------|
| `SEVERITY_WEIGHTS` | fatal 10, major 3, minor 1, info 0        | Weight of one counted finding                   |
| `REVIEW_WEIGHT`    | `1/2`                                     | Weight of one counted review item               |
| `LINES_PER_UNIT`   | `1000`                                    | Density is per thousand lines of code           |
| `DENSITY_SCALE`    | `10`                                      | Density that halves the score                   |
| `GRADE_THRESHOLDS` | A 90, B 80, C 70, D 60, E 50, else F      | Lowest score of each grade (`grade_of`)         |

The weights are fixed (not configurable) so that scores compare across projects (plan 13, `INS-11`).

### 3.2 Inputs

- `count_diagnostics(diagnostics, fail_on, strict_heuristics)` keeps the diagnostics for which
  `counts_toward_failure` is true, and counts review items apart from findings. Review items are counted only with
  strict heuristics, so `REVIEW_WEIGHT` applies only then.
- `count_code_lines(text)` counts lines with a character other than space, tab, form feed, vertical tab or carriage
  return; comment and preprocessor lines count (plan 13 §6.2).
- `score_files(diagnostics, texts, fail_on, strict_heuristics)` sums the lines of the given texts and calls
  `compute_score`. `sources/subcommands/check/handler.py:report_score` passes the text of every analysed file of the
  report.

## 4. Status file

### 4.1 Format

One ASCII line in `<root>/.JCCS/status` (`STATUS_FILE_NAME`), fields separated by one space, ended by a line feed:

```text
<state> <counted> <review> <score> <epoch> <scope>
pass 0 2 100 1796371200 full
fail 7 0 83 1796371200 partial
error - - - 1796371200 full
```

| Field     | Source                                                                             |
|-----------|------------------------------------------------------------------------------------|
| `state`   | `state_of(exit_code)`: `OK` is `pass`, `FINDINGS` is `fail`, any other is `error`  |
| `counted` | `Outcome.counted` of the report                                                    |
| `review`  | Review items among all diagnostics of the run                                      |
| `score`   | `report_score(report).value`                                                       |
| `epoch`   | End of the run, Unix seconds                                                       |
| `scope`   | `sources/enums.py:RunScope`, from `sources/subcommands/check/handler.py:run_scope` |

An error writes `-` (`MISSING_FIELD`) for `counted`, `review` and `score` (`format_status`). Readers ignore fields
after the sixth, so later versions MAY append fields (`sources/integrations/shell/status.py:parse_status`).

`run_scope` is `partial` when the run has path operands, `--changed-only` or `--stdin-filelist` files
(`CheckOptions.restrict_to`), `--only` or `--include`; `full` otherwise.

### 4.2 Writers

`recorder.py:write_status(directory, status)`:

1. Returns `False` when `directory` (`<root>/.JCCS`) does not exist.
2. Writes the line to a temporary file `.status.*.tmp` in the same directory (`tempfile.mkstemp`).
3. Replaces `status` with `os.replace`, so a reader sees the old or the new line, never a partial one.
4. On `OSError`, removes the temporary file and returns `False`; the caller ignores the result.

The only caller is `sources/subcommands/check/handler.py:_write_run_status`, described in
`devs/docs/sources/subcommands.md` §4.1. The status file is listed in `.JCCS/.gitignore`
(`sources/constants.py:PROJECT_GITIGNORE`).

## 5. History store

### 5.1 Global directory

`store.py:global_directory(env)` resolves the per-user directory from the environment of `Services`:

1. `JCCS_GLOBAL_DIR` (`GLOBAL_DIRECTORY_VARIABLE`) when set and not empty. A relative value raises
   `HistoryStoreError` (exit `4`).
2. Else `$HOME/.JCCS-global` (`GLOBAL_DIRECTORY_NAME`).
3. Else `None`: no global directory, history is off and nothing is printed.

```text
<global directory>/              0700, created by HistoryStore.open_writer only
  config.ini                     global config, read by configs.project.load_global_config
  history.sqlite                 history store (HISTORY_FILE_NAME), 0600, plus -wal and -shm files
```

`store.py:project_id(root)` is the first 16 hexadecimal characters (`PROJECT_ID_LENGTH`) of the SHA-256 of the
resolved absolute root.

### 5.2 Schema

`SCHEMA_STATEMENTS` creates schema version `SCHEMA_VERSION` (`1`):

| Table      | Columns                                                                                          |
|------------|--------------------------------------------------------------------------------------------------|
| `meta`     | `name`, `value`: `schema_version`, `created_by` (`jccs <version>`)                               |
| `projects` | `id` (project id), `root`, `name` (last component of the root), `first_seen`, `last_run`         |
| `runs`     | `id` (autoincrement, newer is greater), `project_id` (cascade on delete), then `RUN_COLUMNS`     |

`RUN_COLUMNS` are the fields of `RunRecord`, in table order: `started_at`, `version`, `scope`, `files`, `lines`,
`counted`, `review`, `fatal`, `major`, `minor`, `info`, `hidden`, `score`, `grade`, `exit_code`, `fail_on`,
`strict`, `duration_ms`, `git_branch`, `git_commit`, `selection`. `CHECK` constraints limit `scope` to `full` and
`partial`, `grade` to `A`..`F` and `exit_code` to `0` and `84`. Indexes: `runs_project_id (project_id, id DESC)` and
`runs_project_scope (project_id, scope, id DESC)`. Times are UTC ISO 8601 text with `Z`, second precision.

`MIGRATIONS` maps a version `n` to the statements that bring the schema to `n + 1`; it is empty.

### 5.3 HistoryStore

| Member                     | Behaviour                                                                                         |
|----------------------------|---------------------------------------------------------------------------------------------------|
| `open_writer(dir, create)` | `create=False` and no file: `None`; else creates the directory and the file, configures, migrates |
| `open_reader(dir)`         | No file: `None`; else opens `file:...?mode=ro` (URI), checks the schema version                   |
| `record(id, root, run, n)` | Upserts the project, inserts the run, keeps the newest `n` runs of the project, one transaction   |
| `runs(id, ...)`            | Runs newest first; full runs only unless `all_scopes`; `since` (UTC text) and `limit` (0 = all)   |
| `projects(limit)`          | `ProjectEntry` per project, newest `last_run` first, with its run count and newest full run       |
| `project(id)`              | One `ProjectEntry`, or `None`                                                                     |
| `forget(id)`               | Deletes one project and its runs, or every project with `None`; returns `ForgottenProject` items  |
| `close()`                  | Closes the connection                                                                             |

Writer details (`open_writer`, `_configure`, `_create_schema`, `_migrate`):

- Creation runs under umask `077` (`CREATION_UMASK`, `private_creation`, also used by the backups of
  `sources/configs/cleanup.py`): the directory is `0700` (`DIRECTORY_MODE`), the database and its journal files `0600`.
- Connection: `busy_timeout` `2000` ms (`BUSY_TIMEOUT_MS`), `journal_mode = WAL`, `foreign_keys = ON`,
  `synchronous = NORMAL`, autocommit mode with explicit `BEGIN IMMEDIATE` transactions.
- A new database gets `auto_vacuum = INCREMENTAL`, then the schema and `meta` rows in one transaction.
- An existing database: a newer schema raises `HistoryStoreError` with the hint `Update JCCS.`; an older one runs
  every step of `MIGRATIONS` in one transaction; a missing step raises `HistoryStoreError`.
- `record` and `forget` run `PRAGMA incremental_vacuum(64)` (`VACUUM_PAGES`) after removing rows.
- `OSError` and `sqlite3.Error` become `HistoryStoreError` (exit `4`) naming the file.

`open_reader` sets the busy timeout and reads `meta.schema_version`; a missing or non-numeric version, an unreadable
or corrupt file, or a newer schema raise `HistoryStoreError`.

## 6. Recording

### 6.1 Row of a run

`recorder.py:build_run(report, score, scope, hidden, started, duration_ms, selection)` builds a `RunRecord`:

| Column                                 | Source                                                                         |
|----------------------------------------|--------------------------------------------------------------------------------|
| `started_at`                           | `utc_timestamp(started)`: start of `run_check`, UTC, second precision          |
| `version`                              | `PROGRAM_VERSION`                                                              |
| `scope`                                | `run_scope(options)` (section 4.1)                                             |
| `files`, `lines`                       | Analysed files; `Score.lines` (non-blank lines)                                |
| `counted`, `review`                    | `Outcome.counted`; review items among all diagnostics                          |
| `fatal`, `major`, `minor`, `info`      | Every diagnostic of each severity, counted or not, before `--min-severity`     |
| `hidden`                               | Diagnostics removed by `--min-severity` (`CheckReport.hidden`)                 |
| `score`, `grade`                       | `report_score(report)`                                                         |
| `exit_code`                            | Exit code of the report, `0` or `84`, before `--exit-zero`                     |
| `fail_on`, `strict`                    | `CheckReport.fail_on`, `1` with strict heuristics                              |
| `duration_ms`                          | From the start of `run_check` to the recording step                            |
| `git_branch`, `git_commit`             | `git_metadata(report.root)`                                                    |
| `selection`                            | `selection_signature(...)`                                                     |

No message, path of a diagnostic or source text is stored.

### 6.2 Git metadata

`recorder.py:git_metadata(root)` runs one `git rev-parse HEAD --abbrev-ref HEAD` through
`sources/utils/git.py:git_run` with a timeout of 1 s (`GIT_METADATA_TIMEOUT`). The commit comes first because
`--abbrev-ref` applies to the arguments after it; the output is the full commit then the branch (`HEAD` when
detached). Any failure (no git, outside a work tree, no commit, timeout, unexpected output) gives `-` for both
(`UNKNOWN_GIT_FIELD`).

### 6.3 Selection signature

`recorder.py:selection_signature(report, only, include, exclude)` is the first 16 hexadecimal characters
(`SELECTION_SIGNATURE_LENGTH`) of the SHA-256 of a compact, key-sorted JSON object:

| Key         | Value                                                                                      |
|-------------|--------------------------------------------------------------------------------------------|
| `only`      | Sorted `--only` selectors                                                                  |
| `include`   | Sorted include globs, config then flag                                                     |
| `exclude`   | Sorted exclude globs, config then flag                                                     |
| `overrides` | `[glob, enable, disable]` of each `[override:<glob>]` of the config                        |
| `plan`      | `PlanSigner(report.plan, analysis_settings(config)).plan_digest()` (`engine.md` §3.8)      |

Two runs with the same signature ran the same rules with the same settings on the same file selection.

### 6.4 Recording step of check

`sources/subcommands/check/handler.py:_record_history` runs after the reports and the GitHub files, and is described
in `devs/docs/sources/subcommands.md` §4.1 step 11. It reads the effective settings with
`sources/configs/project.py:history_settings` (`devs/docs/sources/configs.md` §6.5), opens a writer, records the row
with the project id of the root, and closes the store. Every problem is a warning; the exit code never changes.

## 7. Data flow

```text
subcommands.check.handler.run_check
  -> engine.api.check_project                                CheckReport
  -> (subcommands.check.fixing.run_fixes)                    post-fix CheckReport
  -> subcommands.check.handler._write_run_status             skipped with --ci, --diff, --stdin
       -> subcommands.check.handler.run_scope                RunScope
       -> subcommands.check.handler.report_score
            -> insights.score.score_files
                 -> insights.score.count_diagnostics         ScoreCounts
                 -> insights.score.count_code_lines
                 -> insights.score.compute_score             Score
       -> insights.recorder.state_of                         RunState
       -> insights.recorder.write_status                     <root>/.JCCS/status
  -> engine.api.hide_below                                   --min-severity (after the status)
  -> outputs, --report, GitHub files
  -> subcommands.check.handler._record_history               report before hide_below
       -> insights.store.global_directory                    None: stop silently
       -> configs.project.load_global_config                 <global directory>/config.ini
       -> configs.project.history_settings                   (enabled, limit)
       -> insights.recorder.selection_signature
            -> engine.incremental.PlanSigner.plan_digest
       -> insights.recorder.build_run                        RunRecord
            -> insights.recorder.git_metadata -> utils.git.git_run
       -> insights.store.HistoryStore.open_writer
       -> insights.store.HistoryStore.record                 <global directory>/history.sqlite

integrations.shell.status.read_segment  <- .JCCS/status  (jccs prompt --status, shell snippets)
subcommands.history.handler.run_history <- HistoryStore.open_reader (list, graph, projects)
                                        <- HistoryStore.open_writer(create=False).forget (--forget)
```

## 8. Extension points

| Change                   | Where                                                                                       |
|--------------------------|---------------------------------------------------------------------------------------------|
| Another status field     | Append it in `RunStatus` and `format_status`, after the six fields; readers ignore it       |
| Another writer of status | Build a `RunStatus` and call `write_status`, as `_write_run_status` does                    |
| Score weights or grades  | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`; a change of plan 13 §7.1           |
| A history column         | `RunRecord`, `build_run`, a `MIGRATIONS` step and `SCHEMA_VERSION`; `SCHEMA_STATEMENTS` too |
| Another history reader   | `HistoryStore.open_reader`; never `open_writer` for reading                                 |

## 9. Invariants and limits

INVARIANT: the status line holds only a state, numbers, an epoch and a scope, never a path or source text
(`recorder.py:format_status`; tested by `JT_ENGINE_JCCS_Insights:JT_status_line`).
INVARIANT: `write_status` never creates `.JCCS/` and replaces the file atomically
(`JT_ENGINE_JCCS_Insights:JT_status_write`).
INVARIANT: the exit code of `check` never depends on the score, the status or the history: all are computed from a
finished report, and history problems are warnings (`sources/subcommands/check/handler.py:_record_history`,
`JT_APPLICATION_JCCS_History:JT_history_settings`).
INVARIANT: the score is exact and platform-independent: fractions, rounding half up
(`JT_ENGINE_JCCS_Insights:JT_score_formula_vectors`).
INVARIANT: a history row holds counts, times, versions, git branch and commit and a signature, never a message or
source text (`store.py:RunRecord`, `recorder.py:build_run`).
INVARIANT: readers never write: `open_reader` opens the file read-only and never creates nor migrates it; `history`
never creates the store (`JT_APPLICATION_JCCS_History:JT_history_listing`, `JT_history_forget`).
INVARIANT: the global directory is `0700` and the store `0600` (`JT_ENGINE_JCCS_Insights:JT_store_write_read`).
INVARIANT: recording, pruning and forgetting are each one `BEGIN IMMEDIATE` transaction (`HistoryStore.record`,
`HistoryStore.forget`).
LIMIT:     a `partial` run scores only the analysed files; its score is not the score of the project.
LIMIT:     `--min-severity` does not change the status: it is written before `hide_below`.
LIMIT:     no status is written for a usage error (exit `2`), an error raised before `check_project` or by `--fix`,
or `--rollback` (`sources/subcommands/check/handler.py:run_check`).
LIMIT:     a moved or renamed project gets a new project id; its old runs stay under the old root until forgotten.
LIMIT:     `open_reader` does not migrate: an older schema is read as is, which holds while `MIGRATIONS` is empty.
LIMIT:     the timestamps come from `time.time()`; there is no clock seam in `Services` (plan 01).
TODO:      `jccs watch` and the terminal UI also write the status file (plan 14 §5.1, plan 17 `UI-06`).
TODO:      the last-full-result snapshot `projects/<id>.json` is deferred until `--since-last`, `stats --last` or
`score --last` reads it (plan 13 §4.4).
TODO:      `--since-last`, `jccs score`, `stats` and the badge (plan 13).
