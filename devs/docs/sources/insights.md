# insights

Code:    sources/insights/
Plans:   devs/plans/13-insights.md, devs/plans/14-watch-and-shell.md, devs/plans/05-configuration-system.md,
         devs/plans/17-terminal-ui.md, devs/plans/ui/07-insights.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md, devs/plans/25-inline-suppression.md, devs/plans/32-team-adoption.md,
         devs/plans/36-speed-and-review.md, devs/plans/37-hardening.md
Checked: 2026-12-23

Measures of a finished run: the coding-style score, the status file read by the shell prompt, the run history and
the last-full-run snapshot of the global directory, the statistics `jccs stats` builds from that snapshot, the
badge of `jccs score`, and the two filters of a finished check: the baseline of known findings and the findings of the
changed lines.

## 1. Responsibility

`sources/insights/` turns the result of a check run into small, stable values: a score from 0 to 100 with a letter
grade, the one-line status file `.JCCS/status`, one row per recorded run in the history store
`<global directory>/history-3.sqlite`, the snapshot of the last full run of each project in
`<global directory>/projects-3/<id>.json`, the statistics tables of `jccs stats` and the score of `jccs score`, both
built from that snapshot only, the SVG badge and shields.io object of a score, and the comparison of
`check --since-last` with that snapshot, the baseline file of `check --baseline` / `--baseline-write` and the
`--changed-lines` filter (sections 6.8 and 6.9). It also holds the JSON payloads and read helpers of `history`,
`stats` and `score`, shared by those commands and by the Insights tab of `jccs ui` (section 9).

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/environment.py`,
  `sources/errors/usage.py:UsageError` (`history_view.py:parse_since`), `sources/errors/config.py:ConfigError`
  (`baseline.py:read_baseline`), `sources/diagnostics/model.py:Diagnostic`,
  `sources/engine/outcome.py` (`counts_toward_failure`, `describe_outcome`),
  `sources/engine/api.py` (`CheckReport`, `SinceLast`, `BaselineSummary`, `ChangedLinesSummary`, `analysis_settings`,
  `effective_min_severity`), `sources/engine/incremental.py:PlanSigner`,
  `sources/outputs/report.py:write_atomically` (`baseline.py:write_baseline`),
  `sources/integrations/git/repository.py:ChangedLines` (`changed_lines.py`) and
  `sources/utils/git.py:git_run`; nothing else of `sources/`.
- It MUST NOT change a run: the score, the status and the history row are computed after the outcome and never feed
  the exit code. The baseline and the changed lines are the exception by design: they remove findings and compute
  the outcome again on the kept ones (sections 6.8 and 6.9).
- It MUST NOT create the JCCS directory; `write_status` writes into an existing `.JCCS/` only.
- Only `HistoryStore.open_writer` and `snapshot.py:write_snapshot` create the global directory; readers never
  create, write or migrate the store or a snapshot.
- Callers: `sources/subcommands/check/handler.py` (score, status, recording, snapshot, `read_snapshot` and
  `compare_since_last` for `--since-last`, `apply_baseline`, `read_baseline`, `write_baseline`,
  `apply_changed_lines`),
  `sources/subcommands/history/handler.py` (`history_view.py`, `forget_projects`),
  `sources/subcommands/stats/handler.py` and `render.py` (`read_snapshot`, statistics, `describe_run`,
  `stats_payload`), `sources/subcommands/score/handler.py` (`read_snapshot`, `snapshot_score`, `trend_reference`,
  `score_payload`, `badge.py`) and the UI backend (`sources/ui/backend/insights.py`, the same functions).

## 2. Files

| File               | Holds                                                                                                         |
|--------------------|---------------------------------------------------------------------------------------------------------------|
| `__init__.py`      | Empty                                                                                                         |
| `score.py`         | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`, `ScoreCounts`, `Score`, `grade_of`, `compute_score`  |
| `score.py`         | `count_diagnostics`, `count_code_lines`, `score_files`                                                        |
| `score.py`         | `LOCAL_DAY_FORMAT`, `trend_reference`, `other_rulesets`, `local_day`, `score_payload` (`jccs score`)          |
| `stats.py`         | `INTERNAL_RULESET`, `StatsRow`, `SectionStats`, `ProjectStats`                                                |
| `stats.py`         | `density`, `directory_of`, `rule_ruleset`, `rule_category`, `default_sections`, `build_stats`                 |
| `stats.py`         | `stats_payload` (`jccs stats --json`)                                                                         |
| `snapshot.py`      | `SnapshotDiagnostic`, `Snapshot`, `snapshot_path`, `build_snapshot`, `write_snapshot`, `read_snapshot`        |
| `snapshot.py`      | `delete_snapshots`, `snapshot_counts`, `snapshot_score`, `describe_run`                                       |
| `badge.py`         | `ADVANCES`, `text_width`, `badge_message`, `render_badge`, `shields_payload`                                  |
| `recorder.py`      | `STATUS_FILE_NAME`, `RunStatus`, `state_of`, `format_status`, `write_status`                                  |
| `recorder.py`      | `utc_timestamp`, `git_metadata`, `selection_signature`, `run_rulesets`, `build_run`                           |
| `store.py`         | `GLOBAL_DIRECTORY_NAME`, `global_directory`, `legacy_history_file`, `project_id`                              |
| `store.py`         | `store_error`, `STORE_CORRUPT_MARKERS`, `NO_GLOBAL_DIRECTORY`, `NO_GLOBAL_DIRECTORY_HINT` (plan 37)           |
| `store.py`         | `SCHEMA_VERSION`, `SCHEMA_STATEMENTS`, `MIGRATIONS`, `RunRecord`, `StoredRun`, `ProjectEntry`, `HistoryStore` |
| `store.py`         | `forget_projects` (`history --forget` without its prompt)                                                     |
| `history_view.py`  | `FULL_SCOPES`, `ALL_SCOPES`, `local_time`, `parse_since`, `load_runs`                                         |
| `history_view.py`  | `run_payload`, `comparable`, `rulesets_text`, `deltas`, `history_payload`, `forget_result` (`jccs history`)   |
| `since_last.py`    | `compare_since_last`: new and fixed diagnostics against a snapshot (`check --since-last`)                     |
| `baseline.py`      | `ENTRY_KEYS`, `RECOMPUTED_EXITS`, `hideable`, `baseline_document`, `render_baseline`, `write_baseline`        |
| `baseline.py`      | `read_baseline`, `apply_baseline` (`check --baseline`, `--baseline-write`, `[jccs] baseline`)                 |
| `changed_lines.py` | `project_changes`, `touches_change`, `apply_changed_lines` (`check --changed-lines`)                          |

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
| `LINES_PER_KLOC`   | `1000`                                    | Density is per thousand lines of code           |
| `DENSITY_SCALE`    | `10`                                      | Density that halves the score                   |
| `GRADE_THRESHOLDS` | A 90, B 80, C 70, D 60, E 50, else F      | Lowest score of each grade (`grade_of`)         |
| `MAXIMUM_SCORE`    | `100`                                     | Highest score; also the `--fail-under` bound    |

`LINES_PER_KLOC` lives in `sources/constants.py`, shared with the stats densities (section 7), and so does
`MAXIMUM_SCORE`, shared with `jccs score`; the other constants are in `score.py`. The weights are fixed (not
configurable) so that scores compare across projects (plan 13, `INS-11`).

### 3.2 Inputs

- `count_diagnostics(diagnostics, fail_on, strict_heuristics)` keeps the diagnostics for which
  `counts_toward_failure` is true, and counts review items apart from findings. Review items are counted only with
  strict heuristics, so `REVIEW_WEIGHT` applies only then.
- `count_code_lines(text)` counts lines with a character other than space, tab, form feed, vertical tab or carriage
  return; comment and preprocessor lines count (plan 13 §6.2). `snapshot.py:build_snapshot` uses it for the
  `files` object of the snapshot, which `stats.py:build_stats` sums.
- `score_files(diagnostics, texts, fail_on, strict_heuristics)` sums the lines of the given texts and calls
  `compute_score`. `sources/subcommands/check/handler.py:report_score` passes the text of every analysed file of the
  report.
- `snapshot.py:snapshot_counts(snapshot, fail_on, strict_heuristics)` gives the `ScoreCounts` of a snapshot for
  `jccs score`: when `fail_on` and strict heuristics are those of the recorded run it uses the recorded `counted`
  flags, else `SnapshotDiagnostic.counts`; counted review items go to `review`. `compute_score` with these counts and
  the sum of the snapshot `files` gives the recorded score back.

### 3.3 Badge

`badge.py:render_badge(score, grade)` writes the flat SVG badge of plan 13 §7.5: 20 px high (`BADGE_HEIGHT`), a
`#555` part with `BADGE_LABEL` (`coding style`, in `sources/constants.py`) and a part in the grade colour with
`badge_message` (`<score> <grade>`). Each part is `text_width + PART_PADDING` wide; `text_width` sums the static
Verdana 11 px table `ADVANCES` (`DEFAULT_ADVANCE` for other characters) and rounds up, so the same score always gives
the same bytes. The SVG has `role="img"`, `aria-label`, a `<title>`, a gradient overlay and shadowed texts; no
script, no external reference, no timestamp; texts are XML-escaped.

`shields_payload(score, grade)` is the shields.io endpoint object: `schemaVersion` `1` (the shields key, no
`schema_version`), `label`, `message`, and `color`, the shields name of `GRADE_COLOURS` (`brightgreen` to `red`). An
unknown grade takes the colours of `F`.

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

The only caller is `sources/subcommands/check/handler.py:write_run_status`, described in
`devs/docs/sources/subcommands.md` §4.1; `check` and each run of `watch` (`sources/watch/session.py:WatchSession.run`)
call it. The status file is listed in `.JCCS/.gitignore`
(`sources/constants.py:PROJECT_GITIGNORE`).

## 5. History store

### 5.1 Global directory

`store.py:global_directory(env)` resolves the per-user directory from the environment of `Services`:

1. `JCCS_GLOBAL_DIR` (`sources/constants.py:GLOBAL_DIRECTORY_VARIABLE`) when set and not empty. A relative value raises
   `HistoryStoreError` (exit `4`).
2. Else `$HOME/.JCCS-global` (`GLOBAL_DIRECTORY_NAME`).
3. Else `None`: no global directory, history is off. The callers say why with `NO_GLOBAL_DIRECTORY`
   (`neither JCCS_GLOBAL_DIR nor HOME is set, so JCCS has no global directory for the history`, plan 37 HARDEN-36):
   `check` warns `history not recorded: <NO_GLOBAL_DIRECTORY>` (`_record_history`), `jccs history` raises
   `HistoryStoreError` `No history: <NO_GLOBAL_DIRECTORY>.` (exit `4`) with `NO_GLOBAL_DIRECTORY_HINT`
   (`Set JCCS_GLOBAL_DIR to an absolute path.`).

```text
<global directory>/              0700, created by HistoryStore.open_writer only
  config.ini                     global config, read by configs.project.load_global_config
  history-3.sqlite               history store (HISTORY_FILE_NAME), 0600, plus -wal and -shm files
  projects-3/                    snapshots (SNAPSHOT_DIRECTORY_NAME), 0700
    <id>.json                    last full run of one project (section 6.5), 0600
  history.sqlite                 2.x store (LEGACY_HISTORY_FILE_NAME), kept, never opened
  projects/                      2.x snapshots (LEGACY_SNAPSHOT_DIRECTORY_NAME), kept, never read
```

JCCS 3.0.0 starts a new history (plan 22, SET-12): rule IDs became qualified, so 2.x rows and snapshots cannot be
compared with new ones. The 3.0.0 files have new names instead of a migration; the 2.x files stay on disk.
`store.py:legacy_history_file(directory)` returns `<global>/history.sqlite` when it exists, for the note of
`jccs history` (`devs/docs/sources/subcommands.md` §10.2); nothing opens it.

`store.py:project_id(root)` is the first 16 hexadecimal characters (`PROJECT_ID_LENGTH`) of the SHA-256 of the
resolved absolute root.

### 5.2 Schema

`SCHEMA_STATEMENTS` creates schema version `SCHEMA_VERSION` (`5`: `3` is plan 13 INS-25, `4` adds `runs.suppressed`,
plan 25 §7.6, `5` adds `runs.rules`, plan 36 POLISH-10; the 3.0.0 store file is new, so no 2.x file is ever migrated
to it):

| Table      | Columns                                                                                          |
|------------|--------------------------------------------------------------------------------------------------|
| `meta`     | `name`, `value`: `schema_version`, `created_by` (`jccs <version>`)                               |
| `projects` | `id` (project id), `root`, `name` (last component of the root), `first_seen`, `last_run`         |
| `runs`     | `id` (autoincrement, newer is greater), `project_id` (cascade on delete), then `RUN_COLUMNS`     |

`RUN_COLUMNS` are the fields of `RunRecord`, in table order: `started_at`, `version`, `scope`, `files`, `lines`,
`counted`, `review`, `fatal`, `major`, `minor`, `info`, `hidden`, `score`, `grade`, `exit_code`, `fail_on`, `strict`,
`duration_ms`, `git_branch`, `git_commit`, `selection`, `rulesets` (compact JSON object, default `'{}'`;
`RunRecord.ruleset_map` decodes it, `{}` when unreadable), `addons` (compact JSON object `{name: version}`, default
`'{}'`; `RunRecord.addon_map`), `suppressed` (integer, default `0`), `rules` (compact JSON object
`{qualified rule ID: count}`, default `''` meaning unknown; `RunRecord.rule_map` decodes it, None when `''` or
unreadable). `CHECK` constraints limit `scope` to `full` and
`partial`, `grade` to `A`..`F` and `exit_code` to `0` and `84`. Indexes: `runs_project_id (project_id, id DESC)` and
`runs_project_scope (project_id, scope, id DESC)`. Times are UTC ISO 8601 text with `Z`, second precision.

`MIGRATIONS` maps a version `n` to the statements that bring the schema to `n + 1`. Step `3` adds `runs.suppressed`
(`INTEGER NOT NULL DEFAULT 0`), so the runs recorded before plan 25 read `0`; step `4` adds `runs.rules`
(`TEXT NOT NULL DEFAULT ''`), so the runs recorded before 3.9.0 read "unknown", not "no finding" (`'{}'`). The 3.0.0 store
is created at schema `3`, so no earlier step exists. `LATE_COLUMNS` (`addons`) were added to schema `3` while 3.0.0
was developed: `open_writer` adds the missing ones to an existing store (`_add_late_columns`,
`ALTER TABLE runs ADD COLUMN`), and `_run_from_row` leaves a column the row lacks at its `RunRecord` default, so a
reader of such a store gives `'{}'`.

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
  `sources/configs/cleanup.py`): the directory is `0700` (`sources/constants.py:DIRECTORY_PRIVATE_MODE`, also
  checked and restored by `jccs doctor`), the database and its journal files `0600`.
- Connection: `busy_timeout` `2000` ms (`BUSY_TIMEOUT_MS`), `journal_mode = WAL`, `foreign_keys = ON`,
  `synchronous = NORMAL`, autocommit mode with explicit `BEGIN IMMEDIATE` transactions.
- A new database gets `auto_vacuum = INCREMENTAL`, then the schema and `meta` rows in one transaction.
- An existing database: a newer schema raises `HistoryStoreError` with the hint `Update JCCS.`; an older one runs
  every step of `MIGRATIONS` in one transaction; a missing step raises `HistoryStoreError`.
- `record` and `forget` run `PRAGMA incremental_vacuum(64)` (`VACUUM_PAGES`) after removing rows.
- `OSError` and `sqlite3.Error` become `HistoryStoreError` (exit `4`) naming the file, built by
  `store_error(verb, path, error)`: `Cannot use|read the history store '<path>': <error>.`. A corrupt store (a plain
  `sqlite3.DatabaseError`, or a message holding one of `STORE_CORRUPT_MARKERS`: `not a database`, `malformed`) gets
  the hint `Move '<path>' aside, or run jccs doctor --fix.` (plan 37, HARDEN-37).

`open_reader` sets the busy timeout and reads `meta.schema_version`; a missing or non-numeric version, an unreadable
or corrupt file, or a newer schema raise `HistoryStoreError`.

`store.py:forget_projects(directory, project, confirm)` is `history --forget` without its prompt, shared by the
command and the UI: it opens the store with `open_writer(create=False)` (no global directory or no store: `[]`),
selects one project or every project (`None`), calls `confirm` with the entries (never with an empty list; `False`
returns `None` and forgets nothing), runs `HistoryStore.forget`, closes the store, then `delete_snapshots` for the
forgotten projects.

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
| `fatal`, `major`, `minor`, `info`      | Unsuppressed diagnostics of each severity, counted or not, all severities      |
| `hidden`                               | Diagnostics removed by `--min-severity` (`CheckReport.hidden`)                 |
| `score`, `grade`                       | `report_score(report)`                                                         |
| `exit_code`                            | Exit code of the report, `0` or `84`, before `--exit-zero`                     |
| `fail_on`, `strict`                    | `CheckReport.fail_on`, `1` with strict heuristics                              |
| `duration_ms`                          | From the start of `run_check` to the recording step                            |
| `git_branch`, `git_commit`             | `git_metadata(report.root)`                                                    |
| `selection`                            | `selection_signature(...)`                                                     |
| `rulesets`                             | `run_rulesets(report)` as compact, key-sorted JSON: `{"c":"jccs:linux"}`       |
| `addons`                               | `run_addons(report)` as compact, key-sorted JSON: `{"python":"1.0.0"}`         |
| `suppressed`                           | `len(report.result.suppressed)`: diagnostics inline directives suppressed      |
| `rules`                                | Unsuppressed diagnostics by `rule_id`, compact key-sorted JSON (POLISH-10)     |

No message, path of a diagnostic or source text is stored. `recorder.py:run_rulesets(report)` reads
`CheckReport.plan.rulesets` (`{language: qualified set}`, sorted by language, `{}` for a plan built by hand) and keeps
the checked languages only (`CheckReport.languages.checked`). `run_addons(report)` is `AddonSet.versions` (`{}` for
a vanilla run).

### 6.2 Git metadata

`recorder.py:git_metadata(root)` runs one `git rev-parse HEAD --abbrev-ref HEAD` through
`sources/utils/git.py:git_run` with a timeout of 1 s (`GIT_METADATA_TIMEOUT`). The commit comes first because
`--abbrev-ref` applies to the arguments after it; the output is the full commit then the branch (`HEAD` when
detached). Any failure (no git, outside a work tree, no commit, timeout, unexpected output) gives `-` for both
(`UNKNOWN_GIT_FIELD`).

### 6.3 Selection signature

`recorder.py:selection_signature(report, only, include, exclude)` is the first 16 hexadecimal characters
(`SELECTION_SIGNATURE_LENGTH`) of the SHA-256 of a compact, key-sorted JSON object:

| Key         | Value                                                                                                     |
|-------------|-----------------------------------------------------------------------------------------------------------|
| `only`      | Sorted `--only` selectors                                                                                 |
| `include`   | Sorted include globs, config then flag                                                                    |
| `exclude`   | Sorted exclude globs, config then flag                                                                    |
| `overrides` | `[glob, enable, disable]` of each `[override:<glob>]` of the config                                       |
| `plan`      | `PlanSigner(report.plan, analysis_settings(config, checked_of(report))).plan_digest()` (`engine.md` §3.8) |

Two runs with the same signature ran the same rules with the same settings on the same file selection. Runs with
other rulesets run other rules, so their signatures differ too; the history, the trend and the graph compare the
`rulesets` column directly (`history_view.py:comparable`, section 6.7).

### 6.4 Recording step of check

`sources/subcommands/check/handler.py:_record_history` runs after the reports and the GitHub files, and is described
in `devs/docs/sources/subcommands.md` §4.1 step 11. It reads the effective settings with
`sources/configs/project.py:history_settings` (`devs/docs/sources/configs.md` §6.5), opens a writer, records the row
with the project id of the root, and closes the store. For a `full` run it then writes the snapshot (section 6.5)
with the run id `HistoryStore.record` returned. Every problem is a warning `history not recorded: <reason>`, also
without a global directory (section 5.1); the exit code never changes. A run of a
project whose addons are disabled (`AddonSet.disabled` with a non-empty `AddonSet.skipped`: `--no-addons` or
`JCCS_DISABLE_ADDONS` while `[addons] enable` names addons) is never recorded: it checks fewer languages, so it is
not comparable (plan 18 §6.1, ADD-16). Disabling addons in a project that enables none records as usual.

### 6.5 Snapshot

`snapshot.py` keeps the last full run of each project in `snapshot_path(global, id)`:
`<global directory>/projects-3/<id>.json` (`SNAPSHOT_DIRECTORY_NAME`). It is what `jccs stats` reads (section 7).

`build_snapshot(report, project, run_id, run, selection)` builds the document from the report before
`hide_below`, so it holds every diagnostic, whatever `--min-severity`, the suppressed ones
(`report.result.suppressed`) after the others:

| Key              | Value                                                                                                |
|------------------|------------------------------------------------------------------------------------------------------|
| `schema_version` | `SNAPSHOT_SCHEMA_VERSION` (`3`: suppressed diagnostics, plan 25 §7.6)                                |
| `project`        | `id` (project id), `root` (resolved root)                                                            |
| `run`            | `id` (history row), `started_at`, `version`, `scope`, `selection`, `fail_on`, `strict`, `exit_code`, |
|                  | `score`, `grade`, `rulesets` (`RunRecord.ruleset_map()`), `addons` (`RunRecord.addon_map()`, only    |
|                  | when not empty), from the `RunRecord`                                                                |
| `totals`         | `files`, `lines`, `counted`, `review`, `fatal`, `major`, `minor`, `info`, `suppressed`, from the     |
|                  | `RunRecord`                                                                                          |
| `files`          | Path of each analysed file in `report.project.files` to its `count_code_lines`                       |
| `rules`          | Qualified rule ID of each rule with a diagnostic to its catalog `title` (missing rules skipped)      |
| `diagnostics`    | One object per diagnostic: `fingerprint`, qualified `rule_id`, `code` (no check ID), `check` (check  |
|                  | ID or `null`), `severity`, `path`, `line`, `counted`, `detection`, `review`, `fixable`, `language`   |
|                  | (`diagnostic_language`: `""` for a file of kind `other`, else the language of the rule, else of the  |
|                  | file); `snapshot_entry` adds `suppressed`                                                            |
|                  | (`Suppression.kind`, `inline`) to a suppressed diagnostic only                                       |

`counted` is `counts_toward_failure(item, report.fail_on, report.strict_heuristics)`; `fixable` is `fix`
`FixApplicability.SAFE`. No message, column, source text or explanation is stored. The title (`rules`), the code
and the language of every rule with a diagnostic stay in the snapshot, so `stats` shows the rules of an addon
uninstalled since the check without loading any addon (plan 18 §11.6). `rules` and `run.rulesets` are
optional for readers: without `rules`, `read_snapshot` gives empty `Snapshot.titles`; without `run.rulesets`, the
trend of `jccs score` compares with runs without sets only. The folder name (`projects-3`) separates 3.0.0 snapshots
from 2.x ones. The reason and the text of a directive are never stored (plan 25, DIAG-11); a suppressed diagnostic
stays `counted: false`.

| Function                        | Behaviour                                                                                   |
|---------------------------------|---------------------------------------------------------------------------------------------|
| `write_snapshot(dir, id, doc)`  | Under `private_creation`: creates `projects-3/`, writes `.snapshot-*`, replaces the target  |
| `read_snapshot(dir, id)`        | No file: `None`; else a `Snapshot` with its `SnapshotDiagnostic` items and `titles`         |
| `delete_snapshots(dir, ids)`    | Removes the files of `ids`, or every `*.json` with `None`; ignores `OSError`                |
| `SnapshotDiagnostic.counts`     | Whether it counts with another `fail_on`, with the rules of `counts_toward_failure`         |

`write_snapshot` encodes the document with one `json.dumps` (the C encoder) and writes the text: `json.dump` streams
through the Python encoder, about 4 s on 134 000 findings (plan 36, POLISH-01).

- `write_snapshot` raises `HistoryStoreError` on `OSError`; `_record_history` turns it into the warning
  `history snapshot not written: <reason>`.
- `read_snapshot` raises `HistoryStoreError` (exit `4`) for a newer `schema_version` (hint `Update JCCS.`) and for an
  unreadable or malformed file (hint `Run jccs check again to rewrite it.`).
- `SnapshotDiagnostic.counts(fail_on, strict_heuristics)` mirrors `sources/engine/outcome.py:counts_toward_failure`:
  never a suppressed item, a manual item nor a `NEVER_COUNTED_CODES` code, a review item only with strict
  heuristics, else at or above `fail_on`.
- `store.py:forget_projects` calls `delete_snapshots` for the forgotten projects, after the store transaction.
- `snapshot_score(snapshot, strict)` is the score of `jccs score` and of the UI: `snapshot_counts` at the recorded
  `fail_on` and heuristics (`--strict`: `info` and strict heuristics), then `compute_score` with the summed `files`
  lines.
- `read_snapshot` fills `SnapshotDiagnostic.fingerprint` from `fingerprint`, `SnapshotDiagnostic.language` from
  `language` and `SnapshotDiagnostic.suppressed` from `suppressed` (`""` when the key is missing, as in a schema `2`
  snapshot).

### 6.6 Since last

`since_last.py:compare_since_last(shown, analysed, reference, partial, selection)` implements `check --since-last`
(plan 13 §5). `shown` is the report after `hide_below`, `analysed` the report before it; `reference` is the snapshot
read by `sources/subcommands/check/handler.py:read_reference` before the analysis (subcommands.md §4.6).

| Value                  | Computation                                                                                        |
|------------------------|----------------------------------------------------------------------------------------------------|
| New diagnostics        | Shown diagnostics whose fingerprint is not among those of the unsuppressed snapshot items          |
| `SinceLast.new`        | Number of new diagnostics; the returned report holds only them                                     |
| Gone items             | Unsuppressed snapshot items with a fingerprint, at or above `shown.min_severity`, absent from the  |
|                        | diagnostics of `analysed`                                                                          |
| `SinceLast.suppressed` | Gone items whose fingerprint is in `analysed.result.suppressed` (plan 25 §7.6)                     |
| `SinceLast.fixed`      | Gone items minus `SinceLast.suppressed`                                                            |
| Partial run            | Gone items are only snapshot items whose path is in `analysed.result.files_analyzed`               |
| `SinceLast.reference`  | `{id, started_at, version, selection_changed}` from `Snapshot.run`; `selection_changed` compares   |
|                        | `run.selection` with the `selection_signature` of the current run (section 6.3); `addons_changed`  |
|                        | (`true`, only when it holds) when `Snapshot.run["addons"]` differs from `AddonSet.versions` of the |
|                        | analysed report (plan 18 §10.5); the text report then ends its `New/Fixed` line with a note        |

Without a snapshot, `reference` is None, every shown diagnostic is new and `fixed` and `suppressed` are `0`. A finding
whose directive was removed is not among the unsuppressed snapshot items, so it is new. The text report adds `
Suppressed: <n>` to its `New/Fixed` line when `suppressed` is not `0` (`devs/docs/sources/outputs.md`). The function
returns a new `CheckReport` (`dataclasses.replace`); the outcome and the exit code are unchanged. A reference run with
other rulesets has another selection signature, so `selection_changed` is true and the check prints its selection note.

### 6.7 Comparable runs

Runs are compared only when they used the same set for each language (plan 22 §9):

| Reader                                 | Rule                                                                                     |
|----------------------------------------|------------------------------------------------------------------------------------------|
| `history_view.py:comparable(a, b)`     | `a.record.ruleset_map() == b.record.ruleset_map()`                                       |
| `history_view.py:deltas(runs)`         | `None` (Delta `-`) when the next older listed run is not comparable                      |
| `history_view.py:rulesets_text(run)`   | `c=linux` (set without package, by language), `none` for a run without sets              |
| `history_view.py:addons_text(run)`     | `python 1.0.0, ...` (sorted by name), `none` for a vanilla run; `history` prints         |
|                                        | `Runs used other addons: <texts>.` under the table when the listed runs differ           |
| `score.py:trend_reference`             | Candidates need the same selection and the same `rulesets` as `Snapshot.run["rulesets"]` |
| `score.py:other_rulesets`              | True when another full run of the project used other rulesets; `False` without a store   |
| `subcommands/history/handler.py` graph | Draws only the runs comparable with the newest listed run                                |

Rows written without sets (`'{}'`) compare equal to each other only. The addons of a run do not change whether
runs are comparable: they only add the notes of `history` and `check --since-last`. `run_payload` (`history --json`)
adds `addons` only for a run with addons, and always `rules` (`RunRecord.rule_map`, null for a run recorded before
3.9.0; `HISTORY_SCHEMA_VERSION` `4`).

### 6.8 Baseline

`baseline.py` implements the baseline of plan 32 (TEAM-01). A baseline file lists the known findings of a project;
a run with it hides them, so only the new findings are shown, counted and fail the run.

`hideable(report, item)` decides which findings a baseline may hold and hide: never a review item, a finding without
fingerprint, an internal `jccs/*` diagnostic (`INTERNAL_CODE_PREFIX`), a `fatal` finding, or a finding of a rule whose
catalog entry says `suppressible = False`. Suppressed findings are in `report.result.suppressed`, not in
`report.result.diagnostics`, so they never reach the file.

File (`BASELINE_SCHEMA_VERSION` `1`, `devs/docs/schemas.md`):

| Key              | Value                                                                                        |
|------------------|----------------------------------------------------------------------------------------------|
| `schema_version` | `BASELINE_SCHEMA_VERSION`                                                                    |
| `jccs_version`   | `PROGRAM_VERSION` of the writer                                                              |
| `created`        | UTC time of the write, `YYYY-MM-DDTHH:MM:SSZ`                                                |
| `findings`       | One object per hideable finding: `fingerprint`, `rule` (qualified ID), `path` (`ENTRY_KEYS`) |

| Function                                         | Behaviour                                                                |
|--------------------------------------------------|--------------------------------------------------------------------------|
| `baseline_document(report)`                      | The content, entries sorted by path, rule, then fingerprint              |
| `render_baseline(document)`                      | JSON text with one entry per line, so a diff of the file is readable     |
| `write_baseline(path, report)`                   | `write_atomically`; `OSError` becomes `ProjectEnvironmentError` (exit 4) |
| `read_baseline(path, shown)`                     | `(fingerprint, rule, path)` per entry; a missing, unreadable or invalid  |
|                                                  | file, an unknown `schema_version` or a file larger than                  |
|                                                  | `BASELINE_MAX_BYTES` (128 MiB, HARDEN-47) raises `ConfigError` (exit 3)  |
| `apply_baseline(report, entries, path, partial)` | Hides one finding per entry with its fingerprint; sets                   |
|                                                  | `CheckReport.baseline` (`BaselineSummary`)                               |

`apply_baseline` counts the entries per fingerprint (`collections.Counter`): two identical entries hide two findings,
a third identical finding is new. The entries left over are `BaselineSummary.fixed`; on a partial run
(`run_scope` is not `full`), only the left-over entries of an analysed file and of a rule of the plan count as fixed.
When it hid a finding and the exit code is in `RECOMPUTED_EXITS` (`OK`, `FINDINGS`), it computes the outcome again
with `describe_outcome` on the kept findings; a crash or a time budget cut keeps its own exit code.

The check handler calls it in `baseline_report` (subcommands.md §4.1): the flag path is relative to the working
directory, the `[jccs] baseline` key relative to the project root (`configs.md`), and nothing applies while
`--baseline-write` writes a new file. `write_baseline_file` writes the report before the filters (`recorded`), so a
`--fix --baseline-write` run prunes the fixed findings.

### 6.9 Changed lines

`changed_lines.py` implements `check --changed-lines <ref|:staged>` (plan 32, TEAM-02). The lines come from
`sources/integrations/git/repository.py:changed_lines` (`integrations.md`), relative to the work tree root.

| Function                                    | Behaviour                                                                  |
|---------------------------------------------|----------------------------------------------------------------------------|
| `project_changes(report, changes)`          | Lines and new files relative to the project root; files outside the        |
|                                             | project are dropped (the project may be a subfolder of the work tree)      |
| `touches_change(item, lines, new_files)`    | True when the file is new, or when the span `line` to `end_line` overlaps  |
|                                             | a changed line                                                             |
| `apply_changed_lines(report, changes, ref)` | Keeps the findings that touch a change; sets `CheckReport.changed_lines`   |
|                                             | (`ChangedLinesSummary`: `ref`, `files`, `lines`, `hidden`)                 |

`ChangedLinesSummary.files` counts the analysed files with a changed line or new; `lines` sums their changed lines,
every line of a new file (`_line_count`). The outcome is computed again as in `apply_baseline`, with the same
`RECOMPUTED_EXITS`. The file selection itself is `--changed-only` with the same ref: `read_options` passes
`changed_files` of the ref as `restrict_to` (subcommands.md §4.1).

## 7. Statistics

### 7.1 Model

`stats.py:build_stats(snapshot, sections, top, min_severity, fail_on, failing_only)` turns a `Snapshot` (section
6.5) into a `ProjectStats` for `jccs stats` (plan 13 §6 and §8). It never analyses files and never reads the history
store. `fail_on` is `--fail-on`, or `None` for the threshold of the recorded run (`run["fail_on"]`). `failing_only`
(the text output without `--all-rows`) keeps only the rows with a counted finding in the rule, file, category and
directory sections.

| Symbol         | Holds                                                                                              |
|----------------|----------------------------------------------------------------------------------------------------|
| `ProjectStats` | Root, files, lines, diagnostics, counted, review, per severity, `fail_on`, density, fixable, rows, |
|                | `run` (the `run` object of the snapshot), `top_rule`, `top_file`, `suppressed`                     |
| `SectionStats` | One `StatsSection`, its kept rows, `dropped` (rows cut by `--top`), `clean` (rows left out by      |
|                | `failing_only`)                                                                                    |
| `StatsRow`     | Name, counted, total, density (files and directories), rule ID, `title` and `suppressed` (rules)   |

`ProjectStats.fixable_share` is `fixable / diagnostics`, `0` without diagnostics. `top_rule` and `top_file` are the
rule code and the path with the most counted findings over every diagnostic of the snapshot (the `_rows` order,
whatever `sections`, `top` and `min_severity`), `None` when nothing counts; the `Next` block of the text uses them.
`StatsRow.title` is `Snapshot.titles[rule_id]`, `""` when the snapshot has no title for it.

### 7.2 Measures

| Measure   | Source                                                                                                   |
|-----------|----------------------------------------------------------------------------------------------------------|
| `files`   | Entries of the snapshot `files` object                                                                   |
| `lines`   | Sum of the snapshot `files` values                                                                       |
| `counted` | Recorded `counted` at the recorded threshold; `SnapshotDiagnostic.counts(fail_on, strict)` otherwise     |
| `review`  | Diagnostics with `review` that do not count, plus manual ones                                            |
| `fixable` | Diagnostics recorded `fixable`                                                                           |
| `density` | `density(counted, lines)`: `counted * LINES_PER_KLOC / lines`, two decimals, `None` when `lines` is `0`  |
| directory | `directory_of(path)`: first component of the relative path, `STATS_ROOT_DIRECTORY` (`.`) for a root file |

The totals (`diagnostics`, `counted`, `review`, `severities`, `fixable`, `density`) count every unsuppressed
diagnostic of the snapshot; `ProjectStats.suppressed` counts the suppressed ones (plan 25 §9.3). The section tables
count only the unsuppressed diagnostics at or above
`sources/engine/api.py:effective_min_severity(min_severity, fail_on)`, with the effective threshold.

### 7.3 Sections

| `StatsSection` | Group key of a diagnostic                                                                   | Density                |
|----------------|---------------------------------------------------------------------------------------------|------------------------|
| `RULE`         | `code` (rule code), its `rule_id` and title                                                 | -                      |
| `FILE`         | `path`                                                                                      | lines of the file      |
| `CATEGORY`     | `rule_category(rule_id)`                                                                    | -                      |
| `RULESET`      | `rule_ruleset(rule_id)`                                                                     | -                      |
| `LANGUAGE`     | `diagnostic_language(item)`: its language, `unknown` (`UNKNOWN_LANGUAGE`) when not recorded | -                      |
| `DIRECTORY`    | `directory_of(path)`                                                                        | lines of the directory |
| `SEVERITY`     | `severity`                                                                                  | -                      |

- `rule_category` is the folder after the set (`functions` for `jccs:epitech/functions/number_of_lines`), the first
  folder of a `project:<category>/<name>` ID, and the first component of an internal `jccs/*` code.
- `rule_ruleset` is `<package>:<set>` (`jccs:epitech`), `project` (`PROJECT_PACKAGE`) for a custom rule, and
  `internal` (`INTERNAL_RULESET`) for an internal `jccs/*` code, which has no package.
- Without `--by`, the handler passes `default_sections(snapshot)`: every section, `RULESET` only when the snapshot
  diagnostics come from more than one set, `LANGUAGE` only when the snapshot run has `addons` and its diagnostics
  belong to more than one language (vanilla output unchanged).
- Sections are built in `StatsSection` order, whatever the order and repeats of `sections`.
- `_rows` sorts by counted (descending), total (descending), then name. With `failing_only`, the rows with `counted`
  `0` are removed first and `clean` counts them. Then `top` keeps the first rows and `dropped` counts the others.
- `RULE` rows come from `_rule_rows`: the `_rows` of the shown diagnostics, each with `StatsRow.suppressed` (the
  suppressed diagnostics of its code at or above the effective minimum severity), then one row per code whose
  diagnostics are all suppressed (`0`/`0`, by suppressed count descending, then code). `failing_only` removes those
  rows too.
- `SEVERITY` is never cut nor filtered by `failing_only`: one row per level of `SEVERITY_ORDER`, `0`/`0` for a
  level without diagnostic.

The text and `--graph` renderings live in `sources/subcommands/stats/render.py` (`devs/docs/sources/subcommands.md`
§12). `stats.py:stats_payload(stats, project_id)` builds the `--json` object (`STATS_SCHEMA_VERSION`); rows of the
`STATS_DENSITY_SECTIONS` (`FILE`, `DIRECTORY`) carry a `density`, rows of `RULE` a `rule_id`, a `title` and
`suppressed`, and `totals` always holds `suppressed` (`STATS_SCHEMA_VERSION` `3`, plan 25).

## 8. Data flow

```text
subcommands.check.handler.run_check
  -> engine.api.check_project                                CheckReport
  -> (subcommands.check.fixing.run_fixes)                    post-fix CheckReport
  -> subcommands.check.handler.baseline_report               --baseline, [jccs] baseline
       -> insights.baseline.read_baseline                    entries, ConfigError
       -> insights.baseline.apply_baseline                   CheckReport.baseline
  -> subcommands.check.handler.changed_lines_report          --changed-lines
       -> integrations.git.repository.changed_lines          ChangedLines
       -> insights.changed_lines.apply_changed_lines         CheckReport.changed_lines
  -> subcommands.check.handler.write_run_status              skipped with --ci, --diff, --stdin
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
  -> subcommands.check.handler._record_history               report before the baseline and hide_below
       -> insights.store.global_directory                    None: stop silently
       -> configs.project.load_global_config                 <global directory>/config.ini
       -> configs.project.history_settings                   (enabled, limit)
       -> insights.recorder.selection_signature
            -> engine.incremental.PlanSigner.plan_digest
       -> insights.recorder.build_run                        RunRecord
            -> insights.recorder.git_metadata -> utils.git.git_run
            -> insights.recorder.run_rulesets                rulesets column
       -> insights.store.HistoryStore.open_writer
       -> insights.store.HistoryStore.record                 <global directory>/history-3.sqlite, run id
       -> insights.snapshot.build_snapshot                   full runs only
            -> insights.score.count_code_lines
            -> engine.outcome.counts_toward_failure
       -> insights.snapshot.write_snapshot                   <global directory>/projects-3/<id>.json
  -> subcommands.check.handler.write_baseline_file           --baseline-write, report before the filters
       -> insights.baseline.write_baseline                   baseline file, exit 0

integrations.shell.status.read_segment  <- .JCCS/status  (jccs prompt --status, shell snippets)
subcommands.history.handler.run_history <- insights.history_view.load_runs -> HistoryStore.open_reader
                                        <- insights.store.legacy_history_file (restart note)
                                        <- insights.history_view.deltas, comparable, rulesets_text
                                        <- insights.history_view.history_payload (--json)
                                        <- insights.store.forget_projects (--forget)
                                           -> HistoryStore.open_writer(create=False).forget
                                           -> insights.snapshot.delete_snapshots

subcommands.score.handler.run_score
  -> configs.project.find_project_root                       root
  -> insights.store.global_directory                         None: HistoryStoreError
  -> insights.snapshot.read_snapshot                         Snapshot, None: HistoryStoreError
  -> insights.snapshot.snapshot_score                        Score
       -> insights.snapshot.snapshot_counts                  ScoreCounts (recomputed with --strict)
       -> insights.score.compute_score
  -> insights.score.trend_reference                          HistoryStore.open_reader, None without store
  -> insights.score.other_rulesets                           no reference, no --strict: Trend note
  -> insights.badge.shields_payload / insights.score.score_payload / render_score
  -> insights.badge.render_badge -> outputs.report.write_atomically   --badge

subcommands.stats.handler.run_stats
  -> configs.project.find_project_root                       root
  -> insights.store.global_directory                         None: HistoryStoreError
  -> insights.snapshot.read_snapshot                         Snapshot, None: HistoryStoreError
  -> insights.stats.default_sections                         without --by
  -> insights.stats.build_stats                              ProjectStats
       -> insights.snapshot.SnapshotDiagnostic.counts        --fail-on other than the recorded one
       -> engine.api.effective_min_severity                  section tables
  -> subcommands.stats.render.render_stats                   text or --graph bars
  -> subcommands.stats.render.render_stats_json              --json
       -> insights.stats.stats_payload
```

## 9. Extension points

| Change                    | Where                                                                                                                             |
|---------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| Another status field      | Append it in `RunStatus` and `format_status`, after the six fields; readers ignore it                                             |
| Another writer of status  | Build a `RunStatus` and call `write_status`, as `write_run_status` does                                                           |
| Score weights or grades   | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`; a change of plan 13 §7.1                                                 |
| Badge colours or label    | `sources/constants.py:GRADE_COLOURS`, `BADGE_LABEL`; widths from `ADVANCES`                                                       |
| A history column          | `RunRecord`, `build_run`, a `MIGRATIONS` step from `3` and `SCHEMA_VERSION`; `SCHEMA_STATEMENTS` too                              |
| Another history reader    | `HistoryStore.open_reader`; never `open_writer` for reading                                                                       |
| A JSON field of a command | `history_view.py:history_payload`, `stats.py:stats_payload` or `score.py:score_payload`; the command and the UI share it          |
| Another stats section     | `StatsSection` value, a branch of `build_stats`, `STATS_SECTION_TITLES` and `STATS_SECTION_NOUNS` (constants), `default_sections` |
| A snapshot field          | `build_snapshot`, `read_snapshot`, `SnapshotDiagnostic`; `SNAPSHOT_SCHEMA_VERSION` if not                                         |
|                           | backward compatible                                                                                                               |

## 10. Invariants and limits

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
LIMIT:     `open_reader` does not migrate: an older schema is read as is, and `_run_from_row` leaves a column it
lacks at its `RunRecord` default (`suppressed` `0`; `JT_ENGINE_JCCS_SuppressionInsights:JT_store_migration_3_to_4`).
INVARIANT: 3.0.0 never opens the 2.x `history.sqlite` nor reads `projects/`: it writes `history-3.sqlite` and
`projects-3/` (`HISTORY_FILE_NAME`, `SNAPSHOT_DIRECTORY_NAME`;
`JT_APPLICATION_JCCS_History:JT_history_restart_and_rulesets`).
INVARIANT: a Delta, a score trend and a history chart only compare runs with the same `rulesets`
(`history_view.py:comparable`, `score.py:trend_reference`; `JT_ENGINE_JCCS_Insights:JT_store_rulesets`,
`JT_APPLICATION_JCCS_Score:JT_score_trend_rulesets`).
LIMIT:     the 2.x files stay in the global directory until the user deletes them; `history --forget` does not
touch them (`delete_snapshots` works in `projects-3/` only).
LIMIT:     the timestamps come from `time.time()`; there is no clock seam in `Services` (plan 01).
INVARIANT: a check run by `jccs ui` writes the status file and the history like `jccs check`: the UI calls
`sources/subcommands/check/handler.py:run_check` (`sources/ui/backend/check.py`).
INVARIANT: `--since-last` never changes the exit code, the status or the history row: `compare_since_last` runs on
the shown report after they are decided (`JT_APPLICATION_JCCS_Display:JT_since_last`).
LIMIT:     `--since-last` reads the snapshot before the analysis; with the history off it compares with the last
snapshot written while it was on.
INVARIANT: only a recorded `full` run writes a snapshot; a partial run, `--no-history`, `--ci` and `--stdin` keep
the previous one, and `history --forget` removes it (`JT_APPLICATION_JCCS_Stats:JT_stats_snapshot`).
INVARIANT: a snapshot holds no message, column or source text (`snapshot.py:build_snapshot`;
`JT_APPLICATION_JCCS_Stats:JT_stats_snapshot`).
INVARIANT: a snapshot is replaced atomically, in a `0700` folder with a `0600` file (`snapshot.py:write_snapshot`).
INVARIANT: `stats` never analyses: a file changed since the last check does not change its output
(`JT_APPLICATION_JCCS_Stats:JT_stats_text`).
INVARIANT: `stats` writes nothing: no `.JCCS/`, no history row, no snapshot
(`sources/subcommands/stats/handler.py:run_stats`).
INVARIANT: the stats totals count every unsuppressed diagnostic; only the section tables follow `--min-severity`
(`stats.py:build_stats`; `JT_APPLICATION_JCCS_Stats:JT_stats_thresholds_and_refusals`).
INVARIANT: a suppressed diagnostic is in no severity column, total, density or score; only `runs.suppressed`, the
snapshot `totals.suppressed` and the stats `suppressed` count it
(`JT_ENGINE_JCCS_SuppressionInsights:JT_stats_suppressed_counts`).
INVARIANT: a reference finding now suppressed counts in `suppressed`, never in `fixed`, for `--since-last`, `watch`
and the UI (`JT_APPLICATION_JCCS_SuppressionInsights:JT_since_last_suppressed`, `JT_watch_suppressed_between_runs`).
INVARIANT: a snapshot keeps the kind of a suppression, never its reason nor the directive text
(`JT_APPLICATION_JCCS_SuppressionInsights:JT_history_and_snapshot_record_suppressed`).
LIMIT:     a `--no-suppressions` run is not recorded, so `history`, `stats` and `--since-last` never see the raw counts.
INVARIANT: `SnapshotDiagnostic.counts` gives the recorded `counted` at the recorded threshold, as
`counts_toward_failure` does (`JT_APPLICATION_JCCS_Stats:JT_stats_thresholds_and_refusals`).
LIMIT:     an analysed file whose text is not in `report.project.files` is missing from the snapshot `files`, so it
counts no line in the stats densities.
LIMIT:     a snapshot describes the project at its last full check; `stats` does not see later edits.
LIMIT:     a failed snapshot write keeps the previous snapshot, older than the newest history row.
INVARIANT: the badge of a score and grade is byte-identical on every run: static widths, no timestamp
(`JT_APPLICATION_JCCS_Score:JT_score_badge`).
INVARIANT: without `--strict`, `snapshot_counts` and `compute_score` give the score the check recorded
(`JT_APPLICATION_JCCS_Score:JT_score_text`).
LIMIT:     `ADVANCES` covers letters, digits, space and `()-./:` only; another character is `DEFAULT_ADVANCE` wide.
INVARIANT: `forget_projects` never creates the global directory nor the store (`open_writer(create=False)`).
INVARIANT: a run of a project whose addons are disabled writes no history row and no snapshot
(`JT_APPLICATION_JCCS_AddonReports:JT_reports_history_addons`).
INVARIANT: a vanilla run writes `addons = '{}'`, no `run.addons` in its snapshot, and `history --json`, `stats` and
`stats --json` print nothing about addons for it (`JT_APPLICATION_JCCS_History`, `JT_APPLICATION_JCCS_Stats`).
LIMIT:     `jccs ui` lists the stats sections of `sources/constants.py:STATS_SECTIONS`, without
`language`.
INVARIANT: the JSON of `history`, `stats` and `score` and the copies of the Insights tab of `jccs ui` come from the
same payload functions (`history_payload`, `stats_payload`, `score_payload`).
INVARIANT: a baseline hides exactly one finding per entry with its fingerprint, and only hideable findings
           (`baseline.py:apply_baseline`, `hideable`; `JT_APPLICATION_JCCS_Baseline`).
INVARIANT: the history row and the snapshot are not changed by a baseline nor by `--changed-lines`: `_record_history`
           records the report before `baseline_report` (`recorded`).
LIMIT:     the status file is written after the two filters (`write_run_status`), so the prompt counts new findings.
INVARIANT: `--changed-lines` never hides a finding whose span overlaps a changed line, nor a finding of a new file
           (`changed_lines.py:touches_change`; `JT_APPLICATION_JCCS_ChangedLines`).
LIMIT:     a finding whose normalised line text changed is new for the baseline (its fingerprint changed), except a
           file-level finding (line 1, column 1, no span), whose fingerprint hashes `FILE_LEVEL_TEXT` instead of line 1
           (`sources/diagnostics/fingerprint.py:file_level`, plan 37 HARDEN-19,
           `JT_APPLICATION_JCCS_Hardening:JT_hardening_file_level_fingerprints`).
LIMIT:     `--changed-lines` does not see a finding caused by a change elsewhere when its own span is unchanged.
LIMIT:     `--baseline-write` writes nothing for a run that crashed or hit its time budget (exit `1` or `5` kept).
