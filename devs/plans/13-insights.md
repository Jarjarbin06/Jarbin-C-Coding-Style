# 13: Insights

Code:    sources/insights/store.py, sources/insights/recorder.py, sources/insights/score.py, sources/insights/stats.py,
         sources/insights/snapshot.py, sources/insights/badge.py, sources/insights/since_last.py,
         sources/insights/history_view.py, sources/subcommands/stats/, sources/subcommands/score/handler.py,
         sources/subcommands/history/handler.py, sources/subcommands/check/handler.py,
         sources/outputs/terminal/layout.py
Plans:   01-core-architecture.md, 02-cli-specification.md, 05-configuration-system.md, 06-diagnostic-system.md,
         08-output-and-reporting.md, 09-performance.md, 14-watch-and-shell.md, 17-terminal-ui.md,
         18-addon-system.md, 21-extension-registries.md, 22-rulesets.md, 25-inline-suppression.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  INS-

How JCCS keeps a per-user record of check runs and derives `check --since-last`, `stats`, `score` and `history` from it.

## 1. Purpose and scope

In scope:

- The global directory `~/.JCCS-global/`: location, layout, permissions, creation, concurrency, corruption, privacy.
- `history-3.sqlite`: schema, migrations, retention.
- Run recording by `check`: which runs record, the `full` / `partial` scope, the selection signature, the
  `projects-3/<id>.json` snapshot, the hand-off of the `.JCCS/status` file to plan 14.
- `check --since-last` and `check --no-history`.
- The subcommands `stats`, `score` and `history`: metrics, formula, output, flags, interactions, exit codes.

Out of scope:

- `~/.JCCS-global/config.ini` keys and precedence (plan 05); this plan only places the file in the directory.
- Rendering of `--since-last` in each output format (plan 08); this plan fixes the data it renders.
- The status file format and the prompt snippets (plan 14 §5); this plan only says when `check` writes the file.
- The `ui` screens that read the store (plan 17).
- `doctor` checks of the store (plan 16); this plan defines what "corrupt" means for them.

## 2. Global directory

### 2.1 Location

1. If the environment variable `JCCS_GLOBAL_DIR` is set and not empty, it is the global directory. It MUST be an
   absolute path; a relative value makes the store unusable (warning `JCCS_GLOBAL_DIR must be an absolute path` for
   `check`, exit 4 for `history`).
2. Otherwise the directory is `$HOME/.JCCS-global/`.
3. When `HOME` is unset or empty and `JCCS_GLOBAL_DIR` is not set, there is no global directory: history is off,
   silently. `check` does not record and prints no warning; `history` shows `no history yet` (INS-20).
4. The path is resolved by `sources/insights/store.py:global_directory` from the process environment and never cached
   on disk.

`JCCS_GLOBAL_DIR` exists for tests (every JarTest that touches the store sets it to a temporary directory), CI, and
users with a read-only home.

### 2.2 Layout

| Path                          | Format       | Mode   | Holds                                                                | Owner plan |
|-------------------------------|--------------|--------|----------------------------------------------------------------------|------------|
| `config.ini`                  | INI          | `0600` | User defaults (`[jccs]`, `[history]`, `[watch]`, `[ui]`, `[addons]`) | 05         |
| `history-3.sqlite`            | SQLite       | `0600` | Project registry and run summaries (§3)                              | 13         |
| `history-3.sqlite-wal`        | SQLite       | `0600` | Write-ahead log, managed by SQLite                                   | 13         |
| `history-3.sqlite-shm`        | SQLite       | `0600` | WAL index, managed by SQLite                                         | 13         |
| `projects-3/<id>.json`        | JSON         | `0600` | Last full result of one project (§4.4)                               | 13         |
| `history.sqlite`, `projects/` | SQLite, JSON | -      | Store of JCCS 2.x, kept and never read (§3.3)                        | 22         |
| `logs/`                       | text         | `0700` | Logs of commands that have no project (`doctor --fix`, `ui`)         | 16, 17     |

`<id>` is the first 16 hexadecimal characters of the SHA-256 of the resolved absolute project root, encoded in UTF-8
with `surrogateescape` (`sources/insights/store.py:project_id`). The same root always gives the same id; a moved or
renamed project gets a new id (§11, LIMIT).

### 2.3 Creation and permissions

- The directory is created on first need with mode `0700`; files are created with mode `0600` (the writer sets
  `os.umask(0o077)` around creation and restores it).
- First need means a write: a `check` run that records (§4.1), `history --forget` (only when the store exists),
  `doctor --fix` (plan 16), `ui` when it adds a project (plan 17).
- These MUST NOT create the directory: `explain`, `prompt`, `history` without `--forget`, `stats`, `score`, `watch`,
  `doctor` without `--fix`, a `check` that does not record.
- An existing directory with other permissions is used as is; `check` never runs `chmod` on it. `doctor` reports a
  mode wider than `0700` as a warning; since 3.6.0 `doctor --fix` makes a read-only store of the user writable again
  (`chmod u+w`, the `-wal` and `-shm` files included, plan 16).
- `projects-3/` is created with the first snapshot, with mode `0700` (§4.4).

### 2.4 Concurrency

- Several `check` processes MAY run at the same time on one machine (terminal, editor, git hook).
- `history-3.sqlite` is opened with `PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 2000`,
  `PRAGMA foreign_keys = ON`, `PRAGMA synchronous = NORMAL`. Writes use one `BEGIN IMMEDIATE` transaction per run.
- When `PRAGMA journal_mode = WAL` does not return `wal` (file systems without shared memory, such as some NFS
  mounts), the store keeps the returned mode and works with a rollback journal.
- A lock held longer than 2 s makes the write fail: warning, run not recorded, exit code unchanged.
- JSON files are written atomically: write `<name>.<pid>.tmp` in the same directory, `fsync`, `os.replace` to the
  final name. Readers never see a partial file. Two writers of the same snapshot: the last `os.replace` wins.
- Readers open the database with the URI `file:<path>?mode=ro` and never start a write transaction.

### 2.5 Corruption and unreadable store

The store is unusable when any of these holds:

- The directory cannot be created or is not writable (for writers), or not readable (for readers).
- Opening the database or running a statement raises `sqlite3.DatabaseError` (includes "file is not a database").
- `meta.schema_version` is missing, not an integer, or greater than the version this JCCS knows (§3.3).
- A snapshot is not valid JSON, has no `schema_version`, or has a greater `schema_version` (snapshot only).

Effects:

| Command                        | Unusable store                                                             |
|--------------------------------|----------------------------------------------------------------------------|
| `check` (recording)            | Warning on stderr, run not recorded, exit code unchanged                   |
| `check --since-last`           | Notice on stderr, behaves as "no previous run" (§5.3), exit code unchanged |
| `stats`, `score` (snapshot)    | Exit 4 with the reason                                                     |
| `score` (trend only)           | Trend omitted, no message, exit code unchanged                             |
| `history`                      | Exit 4 with the reason                                                     |
| `doctor`                       | Error in the `global` group; `--fix` moves a corrupt file aside (plan 16)  |

The warning text is `jccs: warning: history not recorded: <reason>`. It is printed unless `--super-silent` or
`--extreme-silent` is given, and always written to the run log. JCCS never deletes, truncates or repairs a corrupt
file itself; `doctor --fix` renames it to `<name>.corrupt-<YYYYMMDDTHHMMSSZ>`.

### 2.6 Privacy

The store MAY hold: absolute project roots, project-relative POSIX file paths, counts, scores, fingerprints, rule ids,
display codes, severities, line numbers, JCCS versions, git branch names and commit hashes, timestamps, durations.

The store MUST NOT hold: source text, diagnostic messages (they quote identifiers from the source), file contents or
hashes of whole files, environment variables, command lines, user names other than those inside a path.

Fingerprints are one-way hashes of a normalised line (plan 06 §6); they do not reveal the line.

`history --forget` removes one project and `history --forget --all` removes every project (§9.4). The store is
never sent anywhere; no command reads it over the network.

## 3. The history database

### 3.1 Schema

```sql
CREATE TABLE meta (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- rows: ('schema_version', '4'), ('created_by', 'jccs 3.6.0')

CREATE TABLE projects (
    id         TEXT PRIMARY KEY,             -- 16 hex chars, section 2.2
    root       TEXT NOT NULL,                -- resolved absolute root
    name       TEXT NOT NULL,                -- last component of root
    first_seen TEXT NOT NULL,                -- UTC ISO 8601, e.g. 2026-12-04T13:02:11Z
    last_run   TEXT NOT NULL                 -- started_at of the newest row
);

CREATE TABLE runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT    NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    started_at  TEXT    NOT NULL,            -- UTC ISO 8601 with Z
    version     TEXT    NOT NULL,            -- jccs version
    scope       TEXT    NOT NULL CHECK (scope IN ('full', 'partial')),
    files       INTEGER NOT NULL,            -- files analysed
    lines       INTEGER NOT NULL,            -- non-blank lines of the analysed files
    counted     INTEGER NOT NULL,            -- diagnostics counting toward failure
    review      INTEGER NOT NULL,            -- review items (heuristic not counted, manual)
    fatal       INTEGER NOT NULL,            -- per severity: every diagnostic after baseline
    major       INTEGER NOT NULL,
    minor       INTEGER NOT NULL,
    info        INTEGER NOT NULL,
    hidden      INTEGER NOT NULL,            -- hidden by --min-severity
    score       INTEGER NOT NULL,            -- 0..100, section 7
    grade       TEXT    NOT NULL CHECK (grade IN ('A', 'B', 'C', 'D', 'E', 'F')),
    exit_code   INTEGER NOT NULL CHECK (exit_code IN (0, 84)),  -- outcome before --exit-zero
    fail_on     TEXT    NOT NULL,            -- info | minor | major | fatal
    strict      INTEGER NOT NULL,            -- strict heuristics, 0 or 1
    duration_ms INTEGER NOT NULL,
    git_branch  TEXT    NOT NULL DEFAULT '-',
    git_commit  TEXT    NOT NULL DEFAULT '-', -- full hash, or '-'
    selection   TEXT    NOT NULL,            -- selection signature, 16 hex chars, section 4.3
    rulesets    TEXT    NOT NULL DEFAULT '{}', -- {language: qualified set}, plan 22 section 9 (schema 3)
    addons      TEXT    NOT NULL DEFAULT '{}', -- {name: version} of the enabled addons, INS-25 (schema 3)
    suppressed  INTEGER NOT NULL DEFAULT 0     -- inline-suppressed diagnostics, plan 25 section 7.6 (schema 4)
);

CREATE INDEX runs_project_id ON runs (project_id, id DESC);
CREATE INDEX runs_project_scope ON runs (project_id, scope, id DESC);
```

Rules:

- `runs.id` orders runs. `started_at` is for display and `--since`; two runs MAY share a second.
- `exit_code` is the outcome of the analysis (plan 01 §outcome): `0` or `84`. With `--exit-zero`, the row holds `84`
  when the outcome failed; the process exit code is not stored.
- The per-severity columns count every diagnostic after baseline filtering, counted or not, before `--min-severity`.
  `counted + review` is not their sum: an `info` diagnostic below `fail_on` is neither counted nor a review item.
- `lines` is stored so that density and score of old rows can be shown without the source (§6.2).
- 3.5.0 (25-inline-suppression.md §7.6): the per-severity columns, `counted` and `review` exclude inline-suppressed
  diagnostics; a `suppressed` column counts them (store schema 4), snapshots mark them `suppressed` (snapshot
  schema 3), `--since-last` reports them as a third number, `suppressed`, never as `fixed`; `--no-suppressions` runs
  are not recorded.

### 3.2 Statements

| Operation      | Statement (parameters `?`)                                                                                                                            |
|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| Upsert project | `INSERT INTO projects VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET root = excluded.root, name = excluded.name, last_run = excluded.last_run` |
| Insert run     | `INSERT INTO runs (...) VALUES (...)`, `lastrowid` is the run id                                                                                      |
| Prune          | `DELETE FROM runs WHERE project_id = ? AND id NOT IN (SELECT id FROM runs WHERE project_id = ? ORDER BY id DESC LIMIT ?)`                             |
| Last full run  | `SELECT * FROM runs WHERE project_id = ? AND scope = 'full' ORDER BY id DESC LIMIT 1`                                                                 |
| History page   | `SELECT * FROM runs WHERE project_id = ? [AND scope = 'full'] [AND started_at >= ?] ORDER BY id DESC [LIMIT ?]`                                       |
| Registry       | `SELECT p.*, r.* FROM projects p LEFT JOIN runs r ON r.id = (SELECT max(id) FROM runs WHERE project_id = p.id AND scope = 'full')`                    |
| Forget one     | `DELETE FROM projects WHERE id = ?` (cascade removes its runs)                                                                                        |
| Forget all     | `DELETE FROM projects`                                                                                                                                |

The upsert, the insert and the prune of one run are in the same `BEGIN IMMEDIATE` transaction.

### 3.3 Migrations

- `meta.schema_version` is an integer. 2.2.0 created version `1` in `history.sqlite`; `history-3.sqlite` starts at
  version `3` (3.0.0) and is at `sources/constants.py:SCHEMA_VERSION` `4` since 3.5.0.
- `sources/insights/store.py:MIGRATIONS` maps a version `n` to the statements that bring it to `n + 1` (`3` to `4`
  adds `runs.suppressed`, `0` for older runs). Migrations are forward-only and never drop a column that holds data.
- A writer that opens a store with an older version applies every missing step in one `BEGIN IMMEDIATE` transaction,
  then sets `schema_version`. A failure rolls back; the store stays at its version and the run is not recorded.
- A reader never migrates. Readers MUST read every version of the store file, from `3` to the current one.
- A store with a newer version than known: writers do not record (warning
  `history store written by a newer jccs (schema N)`), readers exit 4 with the same text.
- A new database is created with the full current schema, not by replaying migrations.
- 3.0.0 (INS-25, changed by plan 22 SET-12): the history starts again. Rule IDs change in 3.0.0, so 2.x rows are not
  comparable: 3.0.0 writes a new store file `history-3.sqlite` (store schema 3, created with `runs.addons`, the JSON
  object `{name: version}` of the enabled addons, `runs.languages` and `runs.rulesets`), leaves `history.sqlite` of
  2.x untouched and never reads it; snapshots move to `projects-3/` the same way. `history` says once per project
  that the history restarted and where the 2.x file is. Runs under `--no-addons` or `JCCS_DISABLE_ADDONS` are not
  recorded (ADD-16). `runs.languages` is not built (§12 TODO).

### 3.4 Retention

- The limit is the `[history] limit` key: project `.JCCS/jccs.ini` > global `config.ini` > built-in `500`
  (plan 05). Range 10 to 100000; out of range is a config error raised by the config loader (exit 3 in the
  project file; in the global file, a warning and the global file ignored for the run).
- Each insert prunes the rows of the same project beyond the limit, oldest first, in the insert transaction.
- Full and partial rows share the limit.
- A project with no row left is still in `projects` until `history --forget`.
- The database file never shrinks by itself; `PRAGMA auto_vacuum = INCREMENTAL` is set at creation and the recorder
  runs `PRAGMA incremental_vacuum(64)` after a prune that removed rows.

## 4. Run recording

### 4.1 Which runs record

A `check` run records one row when every condition holds:

1. The analysis completed with outcome `0` or `84` (also with `--exit-zero`, also under `--extreme-silent`).
2. None of `--no-history`, `--ci`, `--stdin`, `--diff`, `--rollback`, `--no-suppressions` is given.
3. A global directory exists (§2.1): without `JCCS_GLOBAL_DIR` and without `HOME`, the run does not record and
   nothing is printed.
4. Both configs allow it: global `config.ini` `[jccs] history` is not `false` and project `jccs.ini`
   `[jccs] history` is not `false` (default `true` in both). A global `history = false` is a personal privacy
   choice and always disables recording, whatever the project says (plan 05). An invalid global `config.ini` is
   ignored for the run with a warning (plan 05); recording then follows the project key alone.
5. The store is usable (§2.5).
6. No addon the project enables is disabled for the run (`--no-addons`, `JCCS_DISABLE_ADDONS`; ADD-16).

`--diff` is `--fix --diff`. `--fix` without `--diff` records the diagnostics left after the fixes. Runs that end with
exit 1, 2, 3, 4, 5 (`--timeout`, since 3.6.0) or 130 never record. `watch` iterations and `ui` analyses never record
(plan 14 §2.12, plan 17); `stats` and `score` never analyse (INS-22, INS-24).

### 4.2 Scope

- `scope = full` when the run has no positional PATH, no `--changed-only`, no `--stdin-filelist`, no `--only` and no
  `--include`.
- Otherwise `scope = partial`.
- `-e/--exclude`, `-c/--config`, `--fail-on`, `--strict`, `--max-errors`, `--min-severity`, display and report flags
  do not change the scope. Exclusions and config are part of the selection signature instead.

### 4.3 Selection signature

`sources/insights/recorder.py:selection_signature` returns the first 16 hexadecimal characters of the SHA-256 of the
JSON text (sorted keys, no spaces) of:

```json
{"only": ["<sorted selectors>"], "include": ["<sorted globs>"], "exclude": ["<sorted globs>"],
 "overrides": [["<glob>", ["<enable>"], ["<disable>"]]], "plan": "<plan digest>"}
```

`include` and `exclude` hold the globs of the config followed by those of the flags. `overrides` lists the
`[override:<glob>]` sections. The plan digest is `sources/engine/incremental.py:PlanSigner.plan_digest`: the SHA-256 of
the analysis settings and of the text of every check of the plan (rule, arguments, effective severity, custom rule file
hash); a check without a stable text stands as `fresh:<rule id>:<position>`. Two runs with the same signature analysed
the same rules with the same settings on the same file selection; `score` trend (§7.4) compares only runs with the same
signature.

### 4.4 Snapshot `projects-3/<id>.json`

Implemented in 2.2.0 (INS-19) by `sources/insights/snapshot.py`. Its readers are `stats` (§8, INS-22), `score`
(§7, INS-24) and `check --since-last` (§5, INS-10), which reads `SnapshotDiagnostic.fingerprint`.

Written only by recording `full` runs, after the row is committed (`build_snapshot`, `write_snapshot`). It holds every
diagnostic after baseline filtering, before `--min-severity`:

```json
{
  "schema_version": 3,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "run": {
    "id": 412,
    "started_at": "2026-12-04T13:02:11Z",
    "version": "3.6.0",
    "scope": "full",
    "selection": "a41c09be77d2f310",
    "fail_on": "minor",
    "strict": false,
    "exit_code": 84,
    "score": 56,
    "grade": "E",
    "rulesets": {"c": "jccs:epitech"}
  },
  "totals": {"files": 42, "lines": 6214, "counted": 37, "review": 5,
             "fatal": 0, "major": 6, "minor": 36, "info": 4, "suppressed": 0},
  "files": {"src/parser.c": 312, "src/main.c": 48},
  "rules": {"jccs:epitech/layout_inside_a_function_scope/spaces": "Spaces"},
  "diagnostics": [
    {"fingerprint": "9f2c41d07a8e3b5566c1f0e2d9a4b871",
     "rule_id": "jccs:epitech/layout_inside_a_function_scope/spaces", "code": "C-L3", "check": "binary_operator",
     "severity": "minor", "path": "src/parser.c", "line": 88, "counted": true, "detection": "automatic",
     "review": false, "fixable": true, "language": "c"}
  ]
}
```

- `diagnostics` is sorted like the report (plan 06 §8). `code` is the rule code without check id (`C-L3`); `check`
  is the check id (`binary_operator`), or `null`.
- `files` maps each analysed file to its lines of code (§6.2). It and `check` extend the field list of the
  specification, so that `stats` computes the densities of files and directories without the source.
- `detection`, `review` and `fixable` (safe fix available) extend it too; they let `stats --fail-on` and
  `score --strict` recompute counts without the source (INS-09).
- `rules` maps the rule id of each rule with a diagnostic to its catalog title, so that `stats` names rules by code
  and title (§8.1). Readers treat it as optional: without it, `stats` shows the rule id.
- No `message`, no `column`, no excerpt (§2.6).
- A failed snapshot write leaves the committed row and the previous snapshot; warning
  `history snapshot not written: <reason>`.
- `history --forget` deletes the snapshot with the project (`sources/insights/snapshot.py:delete_snapshots`).
- A snapshot with a greater `schema_version`, or that is not a valid snapshot, makes its readers exit 4 (§2.5).
- 3.0.0 (INS-25, plan 22), snapshot schema 2: `run.rulesets` (`{language: qualified set}`), `run.addons`
  (`{name: version}`, only for a run with addons), `language` on each diagnostic (the language of its rule, else of
  its file), qualified rule ids (`python:naming/class_name`, REG-02). The snapshot is self-sufficient: `stats` and
  `score` load no addon and still name the rules of an addon uninstalled since the check (plan 18 §11.6), from the
  `code` and `language` of each diagnostic. A diagnostic recorded without `language` counts as `unknown`.
- INS-25 also decides `run.languages`, a `languages` object mapping each analysed file to its language (files of no
  language left out), and for each rule of `rules` an object `{title, code, language}` when the run has addons; they
  are not written (§12 TODO).
- 3.5.0 (plan 25 §7.6), snapshot schema 3: `totals.suppressed`; suppressed diagnostics are kept with `suppressed` set
  to the kind of their suppression; reasons and directive texts are never stored.

### 4.5 Recorder sequence

`sources/subcommands/check/handler.py:run_check` writes `.JCCS/status` (§4.6) through `write_run_status` before
`--min-severity` is applied; this step does not depend on the history conditions. After the reports are written and
before the exit code is returned, it calls `_record_history` once:

1. Return when §4.1 says the run does not record.
2. Build the row (`sources/insights/recorder.py:build_run`): counts, `lines` (§6.2), score and grade (§7), git branch
   and commit (§4.7), signature (§4.3).
3. Open the store (`sources/insights/store.py:HistoryStore.open_writer`; create it if needed, §2.3), migrate if
   needed (§3.3).
4. `BEGIN IMMEDIATE`; upsert project; insert run; prune (§3.4); `COMMIT` (`HistoryStore.record`).
5. Close the store.
6. When `scope = full`: write the snapshot (§4.4) with the run id returned by step 4.
7. Any failure in steps 2 to 5: roll back, warning `history not recorded: <reason>`, return. A failure in step 6
   keeps the row: warning `history snapshot not written: <reason>`. The exit code is never changed.

A `--since-last` run reads its reference before step 1 (§5.2), so the snapshot it compares with is the previous one.

Budget: steps 3 to 6 SHOULD take under 30 ms for 10 000 diagnostics on a local disk (one transaction, one JSON
write). No JarTest measures it (§12 TODO).

### 4.6 Status file hand-off

`check` writes `<root>/.JCCS/status` for every `check` that completes an analysis of files on disk, any scope,
`--no-history` and `history = false` included; it is a project file, not history. Exceptions: `--stdin`, `--diff`,
`--rollback`, `--ci` (CI workspaces gain no file). The state is `pass` (outcome 0), `fail` (outcome 84, also with
`--exit-zero`) or `error` (exit 1, 3, 4 or 5 once the root and `.JCCS` are known). The line format, the atomic write
and the readers are defined in plan 14 §5.1; `watch` iterations and `ui` runs (plan 17) write the same file through
the same function (`sources/insights/recorder.py:write_status`), which never creates `.JCCS/`: a project without it
gets no status. `.JCCS/status` is git-ignored: `init` and its `.gitignore` upgrade add it (plan 16).

### 4.7 Git metadata

- One subprocess `git rev-parse HEAD --abbrev-ref HEAD` (`sources/utils/git.py:git_run`) with a 1 s timeout gives
  the full commit hash (first line) and the branch (second line). The commit comes first because `--abbrev-ref`
  applies to the arguments after it: `--abbrev-ref HEAD HEAD` would print the branch twice. Detached head stores
  branch `HEAD`.
- Not a work tree, no commit yet, git missing, timeout, error or any output other than two lines: both fields are
  `-`. Recording never fails because of git (`sources/insights/recorder.py:git_metadata`).

## 5. Since-last

Implemented in 2.2.0 (INS-10): `sources/insights/since_last.py:compare_since_last`, called by
`sources/subcommands/check/handler.py:since_last_report` after `--min-severity`; the reference is read by
`read_reference` before the analysis; the result is `CheckReport.since_last` (`sources/engine/api.py:SinceLast`).
Both notices are prefixed `jccs: note: ` and are not printed under `--super-silent` or `--extreme-silent`.

### 5.1 Flags

`check --since-last` filters the display; `check --no-history` disables recording. Their combinations with other
`check` flags are K22 to K26 and K29 of plan 02 §4.1 (`--stdin`, `--diff`, `--rollback` refused; `--no-history`,
`--baseline`, `--min-severity`, `--fix` allowed).

### 5.2 Reference run

- The reference is the snapshot `projects-3/<id>.json` of the project root, read once before the analysis.
- It is the last recorded `full` run, whatever its selection signature, `fail_on` or JCCS version.
- When its `run.selection` differs from the current signature, a notice is printed on stderr:
  `note: the previous run used a different rule selection; new and fixed may include rule changes`.
- No snapshot, unreadable snapshot or unusable store: notice `no previous run: every finding is new`.

### 5.3 Algorithm

```text
input:  D_all   diagnostics after baseline (before --min-severity)
        D_shown diagnostics after outcome and --min-severity (the display list)
        min     effective minimum severity (sources/engine/api.py:effective_min_severity)
        A       files analysed now (RunResult.files_analyzed)
        partial current run scope is partial
        R       reference diagnostics, or none

if R is none:
    new   = D_shown
    fixed = 0
else:
    ref_all = { r.fingerprint for r in R }
    now_all = { d.fingerprint for d in D_all }
    new     = [ d for d in D_shown if d.fingerprint not in ref_all ]
    fixed   = count of r in R where rank(r.severity) >= rank(min)
                              and r.fingerprint not in now_all
                              and (not partial or r.path in A)
display list = new (keeps report order)
```

- A diagnostic whose severity changed through config keeps its fingerprint: it is not new.
- In a full run, the findings of a deleted file count as fixed. In a partial run, only analysed paths count.
- Counted and review items are treated alike; `new` and `fixed` count both.
- The exit code is computed on every diagnostic, before the filter, and is unchanged by it.
- The JSON `summary` totals count only the shown (new) diagnostics; `summary.since_last` holds `new` and `fixed`
  (plan 08 renders the text summary).

### 5.4 Output data

- Text summary line: `New: 3  Fixed: 1` (plan 08 renders it), followed by `(no previous run)` when R is none. Since
  3.5.0 `Suppressed: <n>` follows when findings of the reference are now suppressed (plan 25 §7.6); when the
  reference run had other addons or addon versions, the note is `(the previous run had other addons)` (INS-27).
- JSON: `summary.since_last = {"reference_run": {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version":
  "2.2.0", "selection_changed": false} | null, "new": 3, "fixed": 1}`; `diagnostics` holds the new ones only.
  `reference_run.addons_changed` is `true` when the addons differ, absent otherwise (INS-27).
- Other formats render only the new diagnostics; their placement of the counts is plan 08's.

### 5.5 First run

With no reference every shown diagnostic is new, `fixed` is `0`, `reference_run` is `null`. The run then records as
usual, so the second run has a reference.

## 6. Shared measures

### 6.1 No analysis outside check

`stats` and `score` never analyse: they read the snapshot of the last full `check` (§4.4, INS-22, INS-24). They load
no configuration, use no cache, create neither `.JCCS/` nor the global directory, and record nothing. Analysis
belongs to `check`. (Until 2026-12-08 this section specified a `score` that ran `check_project` itself, with the
project selection flags; that design is dropped.)

### 6.2 Lines of code

- Lines of code are the non-blank lines of the analysed files: lines with at least one character that is not
  space, tab, form feed, vertical tab or carriage return. Comment and preprocessor lines count.
- Computed from the decoded text already loaded by the engine (`sources/insights/score.py:count_code_lines`); files
  skipped as binary or oversized count 0.
- The snapshot keeps the lines of each analysed file (`files`, §4.4); `stats` sums them instead of reading files.

### 6.3 Counted, review, fixable

- Counted: `sources/engine/outcome.py:counts_toward_failure` with the run's `fail_on` and strict heuristics.
- Review item: a diagnostic with `review = True` that is not counted, or a manual one.
- Fixable: `fix = safe` (`sources/enums.py:FixApplicability.SAFE`).
- From a snapshot (`stats`, `score`) the same values come from `counted`, `review`, `detection` and
  `fixable`; when `--fail-on` or `--strict` differs from the recorded run, counted is recomputed from `severity`,
  `detection` and `review` with the rules of `counts_toward_failure` (manual never counts, heuristic only with strict;
  `sources/insights/snapshot.py:SnapshotDiagnostic.counts`).

## 7. Score

`score` shows the score of the last full `check` of the project, read from its snapshot (§4.4), with its trend, an
optional SVG badge and an optional shields.io endpoint object. Like `stats`, it never analyses files and never loads a
configuration (INS-24, user decision 2026-12-08): analysis belongs to `check`. Implemented in 2.2.0 by
`sources/subcommands/score/handler.py` and `sources/insights/badge.py`. A project checked only with paths, `--only`,
`--include`, `--no-history` or `--ci` has no snapshot, so `score` exits 4 (SC4).

### 7.1 Formula (normative)

```text
weighted = 10 * fatal + 3 * major + 1 * minor              over counted diagnostics only
           + 0.5 * review                                  only with --strict (else review weighs 0)
info weighs 0, always
kloc     = max(1, lines / 1000)
density  = weighted / kloc
score    = floor(100 / (1 + density / 10) + 0.5)           round half up, never Python round()
grade    = A >= 90, B >= 80, C >= 70, D >= 60, E >= 50, F < 50
```

- With `--strict` (`fail_on = info`, strict heuristics), heuristic review items are counted by the outcome; for the
  score they weigh `0.5` each whatever their severity, instead of their severity weight.
- Arithmetic uses `fractions.Fraction` so the result is identical on every platform; only the final value is an
  integer (`sources/insights/score.py:compute_score`).
- Weights are constants of `sources/insights/score.py`, not configuration keys (INS-11).

### 7.2 Worked examples

| fatal | major | minor | review | strict | lines | weighted | kloc  | density | 100/(1+d/10) | score | grade |
|-------|-------|-------|--------|--------|-------|----------|-------|---------|--------------|-------|-------|
| 0     | 0     | 0     | 0      | no     | 2400  | 0        | 2.4   | 0       | 100          | 100   | A     |
| 0     | 0     | 3     | 0      | no     | 4000  | 3        | 4     | 0.75    | 93.02        | 93    | A     |
| 0     | 1     | 2     | 0      | no     | 2400  | 5        | 2.4   | 2.083   | 82.76        | 83    | B     |
| 0     | 2     | 4     | 0      | no     | 5000  | 10       | 5     | 2       | 83.33        | 83    | B     |
| 0     | 1     | 2     | 4      | yes    | 2400  | 7        | 2.4   | 2.917   | 77.42        | 77    | C     |
| 0     | 2     | 6     | 0      | no     | 2000  | 12       | 2     | 6       | 62.5         | 63    | D     |
| 0     | 3     | 5     | 0      | no     | 2000  | 14       | 2     | 7       | 58.82        | 59    | E     |
| 0     | 6     | 31    | 0      | no     | 6214  | 49       | 6.214 | 7.885   | 55.91        | 56    | E     |
| 0     | 0     | 12    | 0      | no     | 600   | 12       | 1     | 12      | 45.45        | 45    | F     |
| 1     | 4     | 10    | 0      | no     | 1500  | 32       | 1.5   | 21.33   | 31.91        | 32    | F     |

The `62.5 -> 63` row fixes the rounding mode: half up, not the half-to-even of Python `round`. These rows are the
test vectors of `tests/JT/ENGINE/JT_ENGINE_JCCS_Insights.py:JT_score_formula_vectors`.

### 7.3 Output

`score` scores the snapshot of the last full `check` (§4.4). Without `--strict`, `fail_on` and strict heuristics are
those of the recorded run, so the counts are the recorded `counted` flags and the score equals the `score` of the
recorded run. With `--strict` the counts are recomputed (§6.3,
`sources/insights/snapshot.py:snapshot_counts`). Lines of code are the sum of the snapshot `files`.

Text on stdout, one header and one line per value, each with a dim note that says what it means:

```text
jccs score  /home/user/demo  (last check 2026-12-08 11:36, jccs 2.1.0)

Score    59/100 (E)                 100 is best; A from 90, B 80, C 70, D 60, E 50, F below
Density  7.0 per kLOC               weighted failing findings: fatal 10, major 3, minor 1
Counted  fatal 0  major 1  minor 4  failing findings (fail on minor)
Lines    39                         non-blank lines of code
Trend    +25 since 2026-12-08       score then: 34
```

- The header names the root and the recorded run (`sources/insights/snapshot.py:describe_run`, shared with `stats`).
- `Density` is `weighted / kloc` with one decimal; with `--strict` its note adds `review 0.5`.
- `Counted` lists the counted findings per severity; with `--strict` it adds `review <n>` and the note becomes
  `strict: every severity and review items count`.
- `Trend` is shown when a reference exists (§7.4): signed delta (`+4`, `-2`, `+0`), the local date of the reference
  run, and its score as the note. No reference: no `Trend` line.

JSON (`--json`):

```json
{
  "schema_version": 2,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "source": "last",
  "run": {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version": "3.6.0", "scope": "full",
          "selection": "7d9e890c3e462076", "fail_on": "minor", "strict": false, "exit_code": 84,
          "score": 56, "grade": "E", "rulesets": {"c": "jccs:epitech"}},
  "score": 56,
  "grade": "E",
  "weighted": 49,
  "lines": 6214,
  "density": 7.885,
  "strict": false,
  "counts": {"fatal": 0, "major": 6, "minor": 31, "review": 0},
  "trend": {"delta": 4, "reference_run": 398, "since": "2026-11-30T09:12:40Z"},
  "fail_under": null,
  "passed": true
}
```

`source` is always `last` (kept for a future source); `run` is the `run` object of the snapshot, as in `stats --json`
(§8.3); `trend` is `null` without a reference; `weighted` and `density` are numbers
(`density` rounded to 3 decimals); `passed` is `false` only when `--fail-under` is given and not met. Schema 2
(3.0.0): `run` carries the rulesets and addons of the snapshot (§4.4).

### 7.4 Trend reference

The reference is the newest `full` row of the project with the same selection signature and the same rulesets (plan
22 §9) whose `started_at` is before the start of the current local day. When none exists, the oldest `full` row of
the current day with the same signature and rulesets. The scored run (the snapshot run) is never the reference. When
none exists, no trend; when earlier full runs used other rulesets, the `Trend` line reads
`not compared: the earlier runs used other rulesets`. A missing or unusable store gives no trend and no error
(`sources/insights/score.py:trend_reference`). The delta compares with the recorded `score` of the reference, also
under `--strict` (§12 LIMIT).

### 7.5 Badge

`--badge <path>` writes an SVG file atomically (§2.4), flat style, 20 px high, two parts:

```text
+--------------------+---------+
|    coding style    |  56 E   |
+--------------------+---------+
  #555 background      grade colour, white text 11 px Verdana/DejaVu Sans/sans-serif
```

| Grade | Badge colour | Shields colour name |
|-------|--------------|---------------------|
| `A`   | `#4c1`       | `brightgreen`       |
| `B`   | `#97ca00`    | `green`             |
| `C`   | `#a4a61d`    | `yellowgreen`       |
| `D`   | `#dfb317`    | `yellow`            |
| `E`   | `#fe7d37`    | `orange`            |
| `F`   | `#e05d44`    | `red`               |

- Each part is `10 + text width` pixels wide; text width sums a static table of Verdana 11 px advance widths for
  printable ASCII in `sources/insights/badge.py`, so the output is byte-identical for the same score and grade.
- The SVG holds a `<title>coding style: 56 E</title>`, two `<rect>`, a light gradient overlay, the texts with a 1 px
  shadow (`fill-opacity .3`), `role="img"` and `aria-label`. No script, no external reference, no timestamp.
- Missing parent folders are created. An unwritable path: exit 4, after the output is printed.

### 7.6 Shields endpoint

`--shields` prints on stdout, instead of the text:

```json
{"schemaVersion": 1, "label": "coding style", "message": "56 E", "color": "orange"}
```

This is the shields.io endpoint format; its `schemaVersion` key is shields', so the object has no `schema_version`
(INS-12). Users publish it as a file (CI artifact, pages) and point `https://img.shields.io/endpoint?url=...` at it.

### 7.7 Flags and exit codes

| Flag           | Value        | Default | Meaning                                                      |
|----------------|--------------|---------|--------------------------------------------------------------|
| `-r`, `--root` | `<path>`     | `.`     | Project whose last recorded full check is scored (discovery) |
| `--json`       | -            | off     | JSON object of §7.3                                          |
| `--badge`      | `<path>`     | -       | Also write the SVG badge (§7.5)                              |
| `--shields`    | -            | off     | Print the shields endpoint JSON instead of the text (§7.6)   |
| `--fail-under` | `<n>` 0..100 | -       | Exit 84 when score < n                                       |
| `--strict`     | -            | off     | `fail_on = info`, strict heuristics, review items weigh 0.5  |

`score` has no operands and none of the project selection set of `check` (`[PATH ...]`, `-c`, `-e`, `--include`,
`-R/--only`, `--cache`, `--no-cache`), nor `--last`: it always scores the last recorded full check (INS-24).

| ID   | Rule                                                                                      | Result                                                       |
|------|-------------------------------------------------------------------------------------------|--------------------------------------------------------------|
| SC1  | `--json` with `--shields`                                                                 | exit 2                                                       |
| SC2  | `--fail-under` not an integer in 0..100                                                   | exit 2                                                       |
| SC3  | `[PATH ...]`, `-c`, `-e`, `--include`, `-R/--only`, `--cache`, `--no-cache`, `--last`     | exit 2 (unknown to `score`)                                  |
| SC4  | No snapshot for the project (never checked in full, or only partial or unrecorded runs)   | exit 4 ("No recorded check for '<root>'.", run `check`)      |
| SC5  | No global directory (no `JCCS_GLOBAL_DIR`, no `HOME`), relative `JCCS_GLOBAL_DIR`, or an  | exit 4                                                       |
|      | unreadable or newer snapshot                                                              |                                                              |
| SC6  | `--badge` with `--shields`                                                                | allowed: both outputs                                        |
| SC7  | `--badge` with `--json`                                                                   | allowed                                                      |
| SC8  | `--badge` path not writable                                                               | exit 4 (output printed first); missing folders are created   |
| SC9  | `--strict`                                                                                | allowed: recomputed from the snapshot (§6.3)                 |
| SC10 | `--fail-under` with `--shields` or `--json`                                               | allowed: exit 84 when not met                                |
| SC11 | Unusable history store                                                                    | allowed: no trend, no message                                |
| SC12 | `-r` inside the project                                                                   | allowed: the project root is discovered from that folder     |

Exit codes: 0 shown, 84 `--fail-under` not met, 2 usage, 4 environment, 1 internal, 130 Ctrl-C; never 3 (no
configuration is loaded). `score` writes only the `--badge` file and never records history.

## 8. Stats

`stats` shows the statistics of the last full `check` of the project, read from its snapshot (§4.4). It never
analyses files, never loads a configuration and writes nothing (INS-22): analysis belongs to `check`. A file edited
after that check does not change the output until the next recorded full `check`. A project checked only with paths,
`--only`, `--include`, `--no-history` or `--ci` has no snapshot, so `stats` exits 4 (ST2).

### 8.1 Sections and metrics

| Section     | `--by`      | Rows                                                                    | Columns                |
|-------------|-------------|-------------------------------------------------------------------------|------------------------|
| Totals      | always      | files, lines of code, diagnostics, failing, to review, score            | value, explanation     |
| Density     | always      | failing findings per 1000 lines of code                                 | value, explanation     |
| Fixable     | always      | diagnostics with a safe fix, of all diagnostics                         | count, `--fix` hint    |
| Top rules   | `rule`      | rule code without check id (snapshot `code`), rule title                | failing, all           |
| Top files   | `file`      | project-relative path                                                   | failing, all, per kLOC |
| Categories  | `category`  | category of the rule id (`functions`, `layout_inside_a_function_scope`) | failing, all           |
| Rulesets    | `ruleset`   | qualified ruleset of the rule (`jccs:epitech`), plan 22 §7 (3.0.0)      | failing, all           |
| Languages   | `language`  | language of the rule, else of the file (`c`, `make`, `python`) (3.0.0)  | failing, all, per kLOC |
| Directories | `directory` | first path component, `(root)` for files at the root (`.` in JSON)      | failing, all, per kLOC |
| Severities  | `severity`  | fatal, major, minor, info                                               | failing, all, note     |
| Next        | always      | commands to run next (text only)                                        | command, explanation   |

- `failing` is the counted findings (`counted` in JSON): at or above the effective `fail_on`, the ones that make
  `check` fail. `to review` is the review items that do not count, plus manual items. `all` is every diagnostic of
  the row (`total` in JSON). The score line is the `score` and `grade` of the recorded run, shown when both exist.
- Density is `counted / (lines / 1000)` with two decimals; `n/a` when lines is 0. It is the raw density, not the
  weighted one of the score. `1000` is `sources/constants.py:LINES_PER_KLOC`, shared with the score.
- The rule title comes from the snapshot `rules` object (§4.4); the rule id replaces it when the snapshot has none.
- A Severities row below the effective `fail_on` carries the note `below <fail_on>: never fails`.
- Files and lines of code come from the snapshot `files` object; the diagnostics from its `diagnostics` list.
- Diagnostics entering the tables are those at or above the effective `--min-severity`; Totals always count all.
- Rows are ordered by counted (descending), then total (descending), then name (ascending). In the text without
  `--all-rows`, the rows of Top rules, Top files, Categories and Directories without any failing finding are left
  out and summarised as `... K <rows> without failing findings (--all-rows)`; JSON always keeps them. Each table then
  keeps `--top` rows (default 10) and prints `... K more (--top)` when rows were dropped. Severities are never cut nor
  filtered and keep the fixed order fatal, major, minor, info.
- Next lists `jccs explain <rule>` and `jccs check <file>` for the rule and the file with most failing findings over
  the whole snapshot (whatever `--by`, `--top`, `--min-severity`), when a finding fails; `jccs check --fix` when a
  safe fix exists; always `jccs history --graph`.
- Without `--by`, every section is printed; with `--by`, Totals, Density, Fixable, the named sections and Next, in the
  order of the table whatever the order of the flags. A repeated value is kept once.
- Languages (3.0.0, INS-26): printed without `--by` only for a run with addons whose findings belong to more than
  one language, so that the output of a C-only project stays the 2.2.0 one (ADD-13); `--by language` always prints
  it. Rows are ordered like the other sections; findings without a language are counted under `unknown`. Rule rows of
  addon rules show the qualified id. The per-kLOC column needs the per-file languages of INS-25 (§12 TODO).
- Rulesets (3.0.0, plan 22 §7): printed without `--by` only when the findings come from more than one ruleset;
  `--by ruleset` always prints it.
- Since 3.5.0 (plan 25 §9.3) Totals add a `suppressed` line when inline directives suppressed findings, and Top rules
  a `suppressed` column; suppressed findings are in no other count.

### 8.2 Text output

```text
jccs stats  /home/user/demo  (last check 2026-12-08 10:51, jccs 2.1.0)

Totals
  files            4
  lines of code    36          non-blank lines
  diagnostics      42          fatal 0  major 1  minor 16  info 25
  failing          17          at or above minor: these make jccs check fail
  to review        25          heuristic or manual checks: never fail, read them by hand
  score            34/100 (F)  of the recorded check, 100 is best

Density            472.22      failing findings per 1000 lines of code (lower is better)
Fixable            12 of 42 diagnostics have a safe fix; jccs check --fix applies them

Top rules                    failing  all
  C-L6     Blank lines             4    4
  C-L3     Spaces                  3    3
  C-F2     Naming functions        2    7
  ... 6 more (--top)
  ... 6 rules without failing findings (--all-rows)

Top files      failing  all  per kLOC
  src/utils.c       11   23   1000.00
  src/utils.h        3    7   3000.00
  src/main.c         2    6    142.86
  ... 1 more (--top)

Next
  jccs explain C-L6       why the rule with most failing findings exists and how to fix it
  jccs check src/utils.c  the findings of the file with most failing findings
  jccs check --fix        apply the 12 safe fixes
  jccs history --graph    how these numbers changed over time
```

This is `jccs stats --by file --by rule --top 3` on a demo project. The header names the recorded run: its
`started_at` in local time (`sources/constants.py:LOCAL_TIME_FORMAT`) and the JCCS version that recorded it. A
section without rows prints `none` under its title.

### 8.3 JSON output

```json
{
  "schema_version": 3,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "source": "last",
  "run": {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version": "3.6.0", "scope": "full",
          "selection": "a41c09be77d2f310", "fail_on": "minor", "strict": false, "exit_code": 84,
          "score": 56, "grade": "E", "rulesets": {"c": "jccs:epitech"}},
  "fail_on": "minor",
  "totals": {"files": 42, "lines": 6214, "diagnostics": 46, "counted": 37, "review": 5,
             "fatal": 0, "major": 6, "minor": 36, "info": 4, "suppressed": 0},
  "density": 5.95,
  "fixable": {"count": 14, "share": 0.3043},
  "sections": {
    "rule": [{"name": "C-L3", "rule_id": "jccs:epitech/layout_inside_a_function_scope/spaces", "title": "Spaces",
              "counted": 12, "total": 12, "suppressed": 0}],
    "file": [{"name": "src/parser.c", "counted": 15, "total": 17, "density": 10.42}],
    "category": [], "directory": [], "severity": []
  },
  "truncated": {"rule": 7, "file": 20, "category": 0, "directory": 0, "severity": 0}
}
```

`source` is always `last` and `run` is the snapshot `run` object. `fail_on` is the effective threshold (`--fail-on`,
else the recorded one). Sections not selected with `--by` are absent. `density` is `null` when lines is 0. Rule
rows carry `title` (`""` without one in the snapshot). JSON keeps every row, as `--all-rows` does for the text, so
`truncated` counts the rows without failing findings too; the root directory row is `.`. Schema 2 (3.0.0) adds the
qualified rule ids, the rulesets and addons of `run`, and the `ruleset` and `language` sections; schema 3 (3.5.0)
adds `totals.suppressed` and `suppressed` on rule rows (plan 25 §9.3).

### 8.4 Flags and exit codes

| Flag             | Value                                                          | Default   | Meaning                                       |
|------------------|----------------------------------------------------------------|-----------|-----------------------------------------------|
| `-r`, `--root`   | `<dir>`                                                        | discovery | Project whose last recorded check is shown    |
| `--by`           | `rule\|file\|category\|ruleset\|language\|directory\|severity` | all       | Sections to print; repeatable                 |
| `--top`          | `<n>` int >= 1                                                 | `10`      | Rows per section                              |
| `--all-rows`     | -                                                              | off       | Also list rows without failing findings       |
| `--graph`        | -                                                              | off       | Bars instead of tables (§8.5)                 |
| `--json`         | -                                                              | off       | JSON of §8.3                                  |
| `--fail-on`      | severity                                                       | recorded  | What counts (default: the recorded `fail_on`) |
| `--min-severity` | severity                                                       | `info`    | What enters the section tables                |

`stats` has no operands and none of the project selection set of `check` (`[PATH ...]`, `-c`, `-e`, `--include`,
`-R/--only`, `--cache`, `--no-cache`), nor `--last`: it always reads the last recorded full check.

| ID   | Rule                                                                                   | Result                                                   |
|------|----------------------------------------------------------------------------------------|----------------------------------------------------------|
| ST1  | `[PATH ...]`, `-c`, `-e`, `--include`, `-R/--only`, `--cache`, `--no-cache`, `--last`  | exit 2 (unknown to `stats`)                              |
| ST2  | No snapshot for the project                                                            | exit 4 ("No recorded check for '<root>'.", run `check`)  |
| ST3  | Snapshot unreadable, malformed or with a newer `schema_version`                        | exit 4                                                   |
| ST4  | `--top` < 1                                                                            | exit 2                                                   |
| ST5  | `--by` unknown value                                                                   | exit 2                                                   |
| ST6  | `--by` repeated value                                                                  | allowed: kept once                                       |
| ST7  | `--fail-on` other than the recorded `fail_on`                                          | allowed: counted recomputed (§6.3)                       |
| ST8  | `--min-severity` above `--fail-on`                                                     | allowed: the tables hide every finding below it (3.3.0)  |
| ST9  | Removed: `stats` has no cache flags (ST1)                                              | -                                                        |
| ST10 | Removed: `stats` loads no configuration, so never exit 3                               | -                                                        |
| ST11 | `--graph` with `--json`                                                                | exit 2                                                   |
| ST12 | `--graph` with `--by`, `--top`, `--min-severity`                                       | allowed: same rows, drawn as bars                        |
| ST13 | No global directory (no `JCCS_GLOBAL_DIR`, no `HOME`), or a relative `JCCS_GLOBAL_DIR` | exit 4                                                   |
| ST14 | `--all-rows` with `--json`                                                             | allowed: no effect, JSON always keeps every row          |
| ST15 | `--all-rows` with `--top`, `--graph`                                                   | allowed: rows without failing findings, then `--top` cut |

Exit codes: 0 shown (stats never fail on findings), 2 usage, 4 environment, 1 internal, 130 Ctrl-C. Never 3 (no
configuration is loaded) nor 84.

### 8.5 Graph

`--graph` (no value) draws each selected section as horizontal bars instead of a table (INS-21); the title line,
Totals, Density, Fixable and Next are printed as in §8.2. The rows, their order, `--top`, `--all-rows` and the
left-out lines are those of the table. `jccs stats --graph --by file --by severity` on the demo project of §8.2,
100 columns wide (header and Next left out):

```text
Bars: █ failing  ░ not failing, scaled on the largest row of each section

Top files
  src/utils.c        ███████████████████░░░░░░░░░░░░░░░░░░░░░  11 of 23  1000.00 per kLOC
  src/utils.h        █████░░░░░░░                                3 of 7  3000.00 per kLOC
  src/main.c         ███░░░░░░░                                  2 of 6  142.86 per kLOC
  tests/test_main.c  ██░░░░░░░░                                  1 of 6  100.00 per kLOC

Severities
  fatal                                              0 of 0
  major  ██                                          1 of 1
  minor  ██████████████████████████                16 of 16
  info   ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   0 of 25  below minor: never fails
```

- One bar per row: the counted part in `█`, then the rest of the total in `░`. One dim legend line comes before
  the sections.
- Bars are scaled on the largest total of the section: a row of `t` total and `c` counted gets `round(t * w / max)`
  cells, of which `round(c * w / max)` are counted; a non-zero count never rounds to 0 cells.
- The bar width `w` is `min(STATS_BAR_WIDTH, terminal room)`: `STATS_BAR_WIDTH` is 40; the room is the terminal width
  (`COLUMNS`, else the terminal size, else 80) minus the indent, the label, the numbers and the gaps; never below 10.
- Each bar ends with `<counted> of <total>`, right-aligned; Top files and Directories add the density as
  `<d> per kLOC` (`n/a` without lines); Severities rows add their note.
- The counted part of a Severities row takes the colour of its severity; `--no-color` and `NO_COLOR` remove it.
- ASCII fallback, when the encoding of stdout is not UTF-8: `#` for counted, `.` for the rest (as `history --graph`,
  §9.2).
- `--graph` conflicts with `--json` (ST11): the JSON of §8.3 carries the same numbers.

## 9. History

### 9.1 Listing

`jccs history` lists the runs of the current project (root from `-r`, else discovery like `check`), newest first,
`full` runs only unless `--all-scopes`:

```text
jccs history  /home/user/minishell  (full runs, newest first)

Date              Version  Scope  Files  Fatal  Major  Minor  Info  Counted  Supp.  Score  Delta  Commit
2026-12-04 14:02  3.6.0    full      42      0      6     36     4       37      0  56 E      -3  1a2b3c4
2026-12-03 18:40  3.6.0    full      41      0      7     37     4       40      0  53 E      +2  9e8d7c6
2026-12-01 10:05  3.6.0    full      40      0      7     35     4       38      0  54 E       -  -
```

- Dates are local time, minute precision. Commit is the 7 first characters, `-` without git.
- `Supp.` is the number of findings inline directives suppressed (plan 25 §9.3, since 3.5.0).
- Delta is `counted - counted of the next older listed row`; `-` for the oldest listed row and when the two rows used
  other rulesets (plan 22 §9). Signed, `+0` when equal.
- A note under the table names the rulesets when the listed runs used several, and the addons when they used other
  addons or addon versions (INS-27).
- `--all-scopes` adds partial rows; their delta compares with the next older listed row of any scope.
- No store or no row for the project: `no history yet` on stdout, exit 0.

### 9.2 Graph

`--graph` (no value) prints a chart instead of the table. `--metric <counted|score|severity>` (default `counted`)
chooses the series and requires `--graph` (INS-18):

```text
counted  12 full runs  max 48  min 37  last 37
▇█▆▅▅▄▄▃▃▂▂▁
2026-11-20       2026-12-04
```

- One column per run, oldest left. Width is `COLUMNS` when it is a positive integer, else the terminal width
  (`shutil.get_terminal_size`), else 80; when there
  are more runs than columns, the newest runs that fit are shown. `--limit` caps the runs; with `--graph` the
  default limit is the width instead of 20.
- Levels: `▁▂▃▄▅▆▇█`. Level of a value v is `floor((v - min) * 7 / (max - min) + 1/2)`, index 0 to 7; when
  `max = min` every column is `▄`.
- ASCII fallback, when the encoding of stdout is not UTF-8: `_.-:=+*#`, same indexes.
- `--metric score` plots the score with the same rules. `--metric severity` prints four labelled rows (`fatal`,
  `major`, `minor`, `info`) sharing one scale (min and max over the four series).
- The x axis line holds the date of the first run left-aligned and of the last run right-aligned; when the chart is
  narrower than both dates plus one space, only the last date is printed.
- Runs with other rulesets than the newest one are left out, and a note under the chart says how many (plan 22 §9).
- No colour in the chart; `--no-color` has no effect on it.

### 9.3 Projects registry

`--projects` lists every project of the store, most recent run first:

```text
Path                              Last run          Result  Score  Runs
/home/user/minishell              2026-12-04 14:02  FAILED  56 E    214
/home/user/old/my_ls (missing)    2026-10-12 09:30  PASSED  100 A    33
```

Result and score come from the last `full` run (`-` when the project has only partial runs). `(missing)` marks a root
that no longer exists. `--limit` applies (default 20, `0` = all).

### 9.4 Forget

- `--forget` removes the current project: its `projects` row, its runs and its snapshot (§4.4). The root does not
  need to exist; `-r` names it.
- `--forget --all` removes every project and every snapshot; the database file and `config.ini` stay. A project
  removed from disk can be forgotten with `-r <old root>`.
- Confirmation on a TTY (stdin and stdout): `Forget 214 runs of /home/user/minishell? [y/N] ` or
  `Forget 7 projects (512 runs)? [y/N] `. Only `y` or `yes` (case-insensitive) confirms; anything else prints
  `nothing forgotten`, exit 0.
- `-y/--yes` skips the confirmation. Without TTY and without `-y`: exit 2.
- Unknown project or no store: `nothing to forget`, exit 0; the store is not created.
- Output after success: `forgot 214 runs of /home/user/minishell`; with `--json`:
  `{"schema_version": 3, "forgotten": [{"id": "...", "root": "...", "runs": 214}]}`.

### 9.5 JSON

```json
{
  "schema_version": 3,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "scopes": ["full"],
  "runs": [
    {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version": "3.6.0", "scope": "full", "files": 42,
     "lines": 6214, "fatal": 0, "major": 6, "minor": 36, "info": 4, "counted": 37, "review": 5, "hidden": 0,
     "suppressed": 0, "score": 56, "grade": "E", "exit_code": 84, "delta": -3, "duration_ms": 412,
     "git": {"branch": "main", "commit": "1a2b3c4d5e6f..."}, "selection": "a41c09be77d2f310",
     "rulesets": {"c": "jccs:epitech"}}
  ]
}
```

With `--projects`: `{"schema_version": 3, "projects": [{"id", "root", "missing", "last_run", "result", "score",
"grade", "runs"}]}`. No store or no row: the same object with `"runs": []` (or `"projects": []`), exit 0. Schema 2
(3.0.0) adds `rulesets` and, for a run with addons, `addons` to each run; schema 3 (3.5.0) adds `suppressed`.

### 9.6 Flags and exit codes

| Flag           | Value                         | Default   | Meaning                                                               |
|----------------|-------------------------------|-----------|-----------------------------------------------------------------------|
| `-r`, `--root` | `<dir>`                       | discovery | Project                                                               |
| `--limit`      | `<n>` int >= 0                | `20`      | Rows; `0` = all; width with `--graph`                                 |
| `--since`      | `<YYYY-MM-DD>` or `<n>[mhdw]` | -         | Rows started at or after (local date midnight, or now minus duration) |
| `--all-scopes` | -                             | off       | Include partial runs                                                  |
| `--graph`      | -                             | off       | Chart instead of table                                                |
| `--metric`     | `counted\|score\|severity`    | `counted` | Series of `--graph`; requires `--graph`                               |
| `--projects`   | -                             | off       | Registry of every project                                             |
| `--forget`     | -                             | off       | Remove the current project                                            |
| `--all`        | -                             | off       | With `--forget`: every project                                        |
| `-y`, `--yes`  | -                             | off       | No confirmation for `--forget`                                        |
| `--json`       | -                             | off       | JSON of §9.5                                                          |

| ID  | Rule                                                                          | Result                                 |
|-----|-------------------------------------------------------------------------------|----------------------------------------|
| H1  | `--graph` with `--json`                                                       | exit 2                                 |
| H2  | `--forget` with `--graph`, `--projects`, `--limit`, `--since`, `--all-scopes` | exit 2                                 |
| H3  | `--forget` without a TTY on stdin and stdout and without `-y`                 | exit 2                                 |
| H4  | `--all` without `--forget`                                                    | exit 2                                 |
| H5  | `-y` without `--forget`                                                       | exit 2                                 |
| H6  | `--forget --all` with `-r`                                                    | exit 2 ("--all forgets every project") |
| H7  | `--projects` with `--graph`, `--since`, `--all-scopes`                        | exit 2                                 |
| H8  | `--limit` < 0, `--since` unparsable, `--metric` unknown value                 | exit 2                                 |
| H9  | Store unreadable or newer schema                                              | exit 4                                 |
| H10 | No store, or no row for the project                                           | "no history yet", exit 0               |
| H11 | `--forget` with `--json`                                                      | allowed: JSON result                   |
| H12 | `--metric` without `--graph`                                                  | exit 2                                 |

`history` reads the store but never analyses: it creates neither `.JCCS/` nor the global directory (`--forget` only
deletes). Exit codes: 0, 2, 4, 1 internal, 130 Ctrl-C.

## 10. Data flow

```text
jccs check
  sources/subcommands/check/handler.py:run_check
     | (since-last: read projects-3/<id>.json before analysis)
     v
  sources/engine/api.py:check_project -> CheckReport
     |
     v
  outputs (stdout, --report)            --since-last filter (section 5.3)
     |
     v
  sources/subcommands/check/handler.py:write_run_status, then _record_history
     |-> write_status ----------> <root>/.JCCS/status ----> prompt snippets (plan 14)
     |                                  ^                    ui, prompt --status
     |                                  |
     |      sources/watch/loop.py ------+  (each watch iteration, never history)
     |
     |-> sources/insights/store.py:HistoryStore.record
     |      |
     |      v
     |   ~/.JCCS-global/history-3.sqlite -> history, history --graph/--projects
     |                                   -> score trend, ui Projects/History
     |
     +-> write_snapshot (full runs) ----------> ~/.JCCS-global/projects-3/<id>.json
                                                 |
                                                 +-> stats, score (read only, no analysis)
                                                 +-> check --since-last
                                                 +-> ui Overview/Findings (new-since-last)
```

## 11. Decisions

| ID       | Topic                | Decision                                                                                                                                                                                                                                        | Status                      |
|----------|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------|
| `INS-01` | Store location       | `~/.JCCS-global/`, override `JCCS_GLOBAL_DIR` (absolute only), mode `0700`, files `0600`                                                                                                                                                        | implemented                 |
| `INS-02` | Store backend        | SQLite (stdlib) for runs, JSON snapshot per project; no new dependency                                                                                                                                                                          | implemented                 |
| `INS-03` | Concurrency          | WAL, `busy_timeout` 2 s, one `BEGIN IMMEDIATE` per run, atomic JSON replace                                                                                                                                                                     | implemented                 |
| `INS-04` | Failure policy       | Unusable store never changes a `check` exit code; warning only; readers exit 4                                                                                                                                                                  | implemented                 |
| `INS-05` | Project identity     | sha256 of the resolved root, 16 hex; moving a project starts a new history                                                                                                                                                                      | implemented                 |
| `INS-06` | Recording conditions | Outcome 0 or 84; not with `--no-history`, `--ci`, `--stdin`, `--diff`, `--rollback`; project and global `history` both allow it                                                                                                                 | implemented                 |
| `INS-07` | Scope                | `full` without PATH, `--changed-only`, `--stdin-filelist`, `--only`, `--include`                                                                                                                                                                | implemented                 |
| `INS-08` | Selection signature  | sha256 of only, include, exclude, overrides, plan digest; 16 hex                                                                                                                                                                                | implemented                 |
| `INS-09` | Snapshot fields      | Spec fields plus `detection`, `review`, `fixable`, `check`, `files` (lines per file), `rules` (titles); never message nor column                                                                                                                | implemented                 |
| `INS-10` | Since-last           | Display filter on fingerprints vs the last full snapshot; fixed limited to analysed paths when partial                                                                                                                                          | implemented                 |
| `INS-11` | Score                | Fixed weights 10/3/1/0, review 0.5 with `--strict`, exact fractions, round half up                                                                                                                                                              | implemented                 |
| `INS-12` | Shields JSON         | shields endpoint format as is, no `schema_version` key                                                                                                                                                                                          | implemented                 |
| `INS-13` | Retention            | `[history] limit` per project, default 500, pruned on insert                                                                                                                                                                                    | implemented                 |
| `INS-14` | Status file writer   | Every on-disk `check` writes `.JCCS/status`, history settings ignored; not `--ci`, `--stdin`, `--diff`, `--rollback`                                                                                                                            | implemented                 |
| `INS-15` | Score runs           | `score` analyses without recording, without status, without creating `.JCCS/`                                                                                                                                                                   | superseded (INS-22, INS-24) |
| `INS-16` | Score trend          | Newest same-signature full run before today, else oldest of today, never the scored run                                                                                                                                                         | implemented                 |
| `INS-17` | Configurable weights | Score weights in config                                                                                                                                                                                                                         | proposed                    |
| `INS-18` | Graph series         | `--graph` takes no value; `--metric <counted\|score\|severity>` (requires `--graph`) picks the series, the parser has no optional values                                                                                                        | implemented                 |
| `INS-19` | Snapshot timing      | Every recorded full `check` writes `projects-3/<id>.json`; readers `stats` and `score`, then `--since-last`                                                                                                                                     | implemented                 |
| `INS-20` | No home directory    | Without `JCCS_GLOBAL_DIR` and `HOME`, history is off silently: no warning, no recording                                                                                                                                                         | implemented                 |
| `INS-21` | Stats graph          | `stats --graph`: one bar per row, counted then rest of the total, scaled per section, ASCII fallback; conflicts with `--json`                                                                                                                   | implemented                 |
| `INS-22` | Stats source         | `stats` reads only recorded checks (the snapshot); analysis belongs to `check`; no paths, selection, cache or `--last` (2026-12-08)                                                                                                             | implemented                 |
| `INS-23` | Stats wording        | Text says what each number means (`failing`, `to review`, score), hides rows without failing findings (`--all-rows`), ends with Next                                                                                                            | implemented                 |
| `INS-24` | Score source         | `score` reads only the last recorded full check (the snapshot), like `stats`; no paths, selection, cache or `--last` (2026-12-08)                                                                                                               | implemented                 |
| `INS-25` | Addons in history    | Store file `history-3.sqlite` (schema 3, plan 22 SET-12) with `runs.addons` and `runs.languages`; snapshot `run.addons`, `run.languages`, file languages, rule titles, codes and languages; qualified rule ids; `--no-addons` runs not recorded | partial                     |
| `INS-26` | Stats by language    | `stats --by language`; the section is printed by default only for a run with addons whose findings have more than one language                                                                                                                  | implemented                 |
| `INS-27` | Addon set changes    | `--since-last`, the score trend and `history --graph` print a note when the compared runs differ in addons or addon versions; the comparison still runs                                                                                         | partial                     |

## 12. Invariants and limits

INVARIANT: the exit code of `check` never depends on the global directory, history or display flags
           (`JT_APPLICATION_JCCS_History:JT_history_recording`, `JT_history_settings`: missing, relative, corrupt
           store and invalid global config keep the exit code).
INVARIANT: the store, the snapshots and `.JCCS/status` never contain source text nor diagnostic messages
           (`sources/insights/recorder.py` builds rows from an allow-list of fields).
INVARIANT: `history` (without `--forget`) and `score` never write the store; they open SQLite with `mode=ro`.
INVARIANT: `stats` never analyses and writes nothing; it reads only the snapshot
           (`JT_APPLICATION_JCCS_Stats:JT_stats_text`).
INVARIANT: only a recorded full `check` writes the snapshot; `history --forget` removes it
           (`JT_APPLICATION_JCCS_Stats:JT_stats_snapshot`).
INVARIANT: `stats` and `score` never create `.JCCS/` nor the global directory, and never record.
INVARIANT: `score` never analyses and writes only the `--badge` file; without `--strict` it equals the score the check
           recorded (`JT_APPLICATION_JCCS_Score:JT_score_text`).
INVARIANT: the badge of a score is byte-identical on every run (`JT_APPLICATION_JCCS_Score:JT_score_badge`).
INVARIANT: `--since-last` never changes the exit code (computed on every diagnostic before the filter).
INVARIANT: the score of a given set of counts and lines is identical on every platform (exact fractions, test vectors
           §7.2).
LIMIT:     a moved or renamed project gets a new id; its old history stays under the old path until `history --forget`.
LIMIT:     the score depends on the project `fail_on`: a project with `fail_on = major` does not weigh minor findings.
LIMIT:     on file systems without shared memory WAL is unavailable and concurrent writers wait on a rollback journal.
LIMIT:     a read-only open of a WAL database whose `-shm` file is missing in a read-only directory fails; readers
           report exit 4.
LIMIT:     two concurrent full runs write the snapshot in an undefined order; the last writer wins.
LIMIT:     `stats` shows the project as of its last full check; later edits appear after the next recorded full run.
LIMIT:     since-last compares with the last full run even when the rules changed in between; a notice says so.
LIMIT:     a run with another addon set compares with the last full run all the same; a note says so (INS-27).
LIMIT:     `score --strict` shows no trend (`trend` is null): the history keeps only the normal score of each check.
LIMIT:     `score` shows the project as of its last full check; later edits appear after the next recorded full run.
TODO:      JSON schema files for `stats`, `score` and `history`; `info --schema` prints the report schema only
           (plan 08 OUT-16).
TODO:      `runs.languages`, the snapshot `run.languages`, the per-file `languages` map and the `{title, code,
           language}` rule objects are not written, so the Languages rows of `stats` have no per-kLOC column (INS-25).
TODO:      the score trend and `history --graph` print no note when the compared runs used other addons (INS-27).
TODO:      no JarTest measures the recording budget of §4.5 (30 ms for 10 000 diagnostics).

## 13. Open questions

1. Should `stats --top 0` mean "all rows" like `history --limit 0`, or stay refused like `check --top`? 2.2.0
   refuses it (ST4).
2. Should `history --forget` also remove `.JCCS/status` of the project, so the prompt stops showing it?
3. Should a renamed project be able to adopt its old history (`history --move <old-root>`)?
4. Should the snapshot keep the last N full runs, so that `--since-last` can compare with an older reference
   (`--since-last=<run id>`)?
