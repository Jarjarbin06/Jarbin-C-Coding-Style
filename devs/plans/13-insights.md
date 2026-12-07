# 13: Insights

Code:    sources/insights/store.py, sources/insights/recorder.py, sources/insights/score.py, sources/insights/stats.py,
         sources/insights/badge.py, sources/subcommands/stats/handler.py, sources/subcommands/score/handler.py,
         sources/subcommands/history/handler.py, sources/subcommands/check/handler.py
Plans:   01-core-architecture.md, 02-cli-specification.md, 05-configuration-system.md, 06-diagnostic-system.md,
         08-output-and-reporting.md, 09-performance.md, 14-watch-and-shell.md, 17-terminal-ui.md
Checked: 2026-12-07
Status:  partial
Version: 2.2.0
Prefix:  INS-

How JCCS keeps a per-user record of check runs and derives `check --since-last`, `stats`, `score` and `history` from it.

## 1. Purpose and scope

In scope:

- The global directory `~/.JCCS-global/`: location, layout, permissions, creation, concurrency, corruption, privacy.
- `history.sqlite`: schema, migrations, retention.
- Run recording by `check`: which runs record, the `full` / `partial` scope, the selection signature, the
  `projects/<id>.json` snapshot, the hand-off of the `.JCCS/status` file to plan 14.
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

| Path                 | Format | Mode   | Holds                                                                | Owner plan |
|----------------------|--------|--------|----------------------------------------------------------------------|------------|
| `config.ini`         | INI    | `0600` | User defaults (`[jccs]`, `[watch]`, `[history]`, `[ui]`, `[prompt]`) | 05         |
| `history.sqlite`     | SQLite | `0600` | Project registry and run summaries (§3)                              | 13         |
| `history.sqlite-wal` | SQLite | `0600` | Write-ahead log, managed by SQLite                                   | 13         |
| `history.sqlite-shm` | SQLite | `0600` | WAL index, managed by SQLite                                         | 13         |
| `projects/<id>.json` | JSON   | `0600` | Last full result of one project (§4.4, deferred)                     | 13         |
| `logs/`              | text   | `0700` | Logs of commands that have no project (`doctor --fix`, `ui`)         | 16, 17     |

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
- An existing directory with other permissions is used as is; JCCS never runs `chmod` on it. `doctor` reports a mode
  wider than `0700` as a warning.
- `projects/` is created with the first snapshot, with mode `0700` (deferred with the snapshot, §4.4).

### 2.4 Concurrency

- Several `check` processes MAY run at the same time on one machine (terminal, editor, git hook).
- `history.sqlite` is opened with `PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 2000`,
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
| `stats --last`, `score --last` | Exit 4 with the reason                                                     |
| `stats`, `score` (trend only)  | Trend omitted, notice on stderr, exit code unchanged                       |
| `history`                      | Exit 4 with the reason                                                     |
| `doctor`                       | Error in the `global` group; `--fix` moves the file aside (plan 16)        |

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
-- rows: ('schema_version', '1'), ('created_by', 'jccs 2.2.0')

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
    selection   TEXT    NOT NULL             -- selection signature, 16 hex chars, section 4.3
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

- `meta.schema_version` is an integer; 2.2.0 creates version `1`.
- `sources/insights/store.py:MIGRATIONS` maps a version `n` to the statements that bring it to `n + 1`. Migrations
  are forward-only and never drop a column that holds data.
- A writer that opens a store with an older version applies every missing step in one `BEGIN IMMEDIATE` transaction,
  then sets `schema_version`. A failure rolls back; the store stays at its version and the run is not recorded.
- A reader never migrates. Readers MUST read every version from `1` to the current one.
- A store with a newer version than known: writers do not record (warning
  `history store written by a newer jccs (schema N)`), readers exit 4 with the same text.
- A new database is created with the full current schema, not by replaying migrations.

### 3.4 Retention

- The limit is the `[history] limit` key: project `.JCCS/.jccs.ini` > global `config.ini` > built-in `500`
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
2. None of `--no-history`, `--ci`, `--stdin`, `--diff`, `--rollback` is given.
3. A global directory exists (§2.1): without `JCCS_GLOBAL_DIR` and without `HOME`, the run does not record and
   nothing is printed.
4. Both configs allow it: global `config.ini` `[jccs] history` is not `false` and project `.jccs.ini`
   `[jccs] history` is not `false` (default `true` in both). A global `history = false` is a personal privacy
   choice and always disables recording, whatever the project says (plan 05). An invalid global `config.ini` is
   ignored for the run with a warning (plan 05); recording then follows the project key alone.
5. The store is usable (§2.5).

`--diff` is `--fix --diff`. `--fix` without `--diff` records the diagnostics left after the fixes. Runs that end with
exit 1, 2, 3, 4 or 130 never record. `watch` iterations, `stats`, `score`, `ui` analyses never record (plan 14 §2.8,
plan 17).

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

### 4.4 Snapshot `projects/<id>.json`

Deferred (INS-19): 2.2.0 records no snapshot. Nothing reads it yet; it is built with its first reader
(`--since-last`, `stats --last` or `score --last`), and this section then applies as written.

Written only by recording `full` runs, after the row is committed. It holds every diagnostic after baseline
filtering, before `--min-severity`:

```json
{
  "schema_version": 1,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "run": {
    "id": 412,
    "started_at": "2026-12-04T13:02:11Z",
    "version": "2.2.0",
    "scope": "full",
    "selection": "a41c09be77d2f310",
    "fail_on": "minor",
    "strict": false,
    "exit_code": 84,
    "score": 56,
    "grade": "E"
  },
  "totals": {"files": 42, "lines": 6214, "counted": 37, "review": 5,
             "fatal": 0, "major": 6, "minor": 36, "info": 4},
  "diagnostics": [
    {"fingerprint": "9f2c41d07a8e3b5566c1f0e2d9a4b871", "rule_id": "layout/spaces", "code": "C-L3",
     "severity": "minor", "path": "src/parser.c", "line": 88, "counted": true,
     "detection": "automatic", "review": false, "fixable": true}
  ]
}
```

- `diagnostics` is sorted like the report (plan 06 §8). `code` is the display code (`C-L3:binary_operator`).
- `detection`, `review` and `fixable` (safe fix available) extend the field list of the specification; they let
  `stats --last` and `score --last --strict` recompute counts without the source (INS-09).
- No `message`, no `column`, no excerpt (§2.6).
- A failed snapshot write leaves the committed row; warning `history snapshot not written: <reason>`.
- `history --forget` deletes the snapshot with the project.

### 4.5 Recorder sequence

`sources/subcommands/check/handler.py:run_check` writes `.JCCS/status` (§4.6) through `_write_run_status` before
`--min-severity` is applied; this step does not depend on the history conditions. After the reports are written and
before the exit code is returned, it calls `_record_history` once:

1. Return when §4.1 says the run does not record.
2. Build the row (`sources/insights/recorder.py:build_run`): counts, `lines` (§6.2), score and grade (§7), git branch
   and commit (§4.7), signature (§4.3).
3. Open the store (`sources/insights/store.py:HistoryStore.open_writer`; create it if needed, §2.3), migrate if
   needed (§3.3).
4. `BEGIN IMMEDIATE`; upsert project; insert run; prune (§3.4); `COMMIT` (`HistoryStore.record`).
5. Close the store.
6. When `scope = full`: write the snapshot (§4.4). Deferred with the snapshot: 2.2.0 skips this step.
7. Any failure in steps 2 to 6: roll back, warning, return. The exit code is never changed.

A `--since-last` run reads its reference before step 1 (§5.2), so the snapshot it compares with is the previous one.

Budget: steps 3 to 6 SHOULD take under 30 ms for 10 000 diagnostics on a local disk (one transaction, one JSON
write). JarTest `INSIGHTS` measures it with a generated report.

### 4.6 Status file hand-off

`check` writes `<root>/.JCCS/status` for every `check` that completes an analysis of files on disk, any scope,
`--no-history` and `history = false` included; it is a project file, not history. Exceptions: `--stdin`, `--diff`,
`--rollback`, `--ci` (CI workspaces gain no file). The state is `pass` (outcome 0), `fail` (outcome 84, also with
`--exit-zero`) or `error` (exit 1, 3 or 4 once the root and `.JCCS` are known). The line format, the atomic write and
the readers are defined in plan 14 §5.1; `watch` iterations and `ui` runs (plan 17) write the same file through the
same function
(`sources/insights/recorder.py:write_status`). `.JCCS/status` is git-ignored: `init` and its `.gitignore` upgrade add
it (plan 16).

### 4.7 Git metadata

- One subprocess `git rev-parse HEAD --abbrev-ref HEAD` (`sources/utils/git.py:git_run`) with a 1 s timeout gives
  the full commit hash (first line) and the branch (second line). The commit comes first because `--abbrev-ref`
  applies to the arguments after it: `--abbrev-ref HEAD HEAD` would print the branch twice. Detached head stores
  branch `HEAD`.
- Not a work tree, no commit yet, git missing, timeout, error or any output other than two lines: both fields are
  `-`. Recording never fails because of git (`sources/insights/recorder.py:git_metadata`).

## 5. Since-last

### 5.1 Flags

`check --since-last` filters the display; `check --no-history` disables recording. Their combinations with other
`check` flags are K22 to K26 and K29 of plan 02 §4.1 (`--stdin`, `--diff`, `--rollback` refused; `--no-history`,
`--baseline`, `--min-severity`, `--fix` allowed).

### 5.2 Reference run

- The reference is the snapshot `projects/<id>.json` of the project root, read once before the analysis.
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

- Text summary line: `New: 3  Fixed: 1` (plan 08 renders it), followed by `(no previous run)` when R is none.
- JSON: `summary.since_last = {"reference_run": {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version":
  "2.2.0", "selection_changed": false} | null, "new": 3, "fixed": 1}`; `diagnostics` holds the new ones only.
- Other formats render only the new diagnostics; their placement of the counts is plan 08's.

### 5.5 First run

With no reference every shown diagnostic is new, `fixed` is `0`, `reference_run` is `null`. The run then records as
usual, so the second run has a reference.

## 6. Shared measures

### 6.1 Analysis for stats and score

`stats` and `score` without `--last` call `sources/engine/api.py:check_project` with the project selection flags, the
cache rules of `check` (plan 09 §6.1) and `create_project_directory = False`: they never create `.JCCS/`. They do not
record history, do not write a snapshot and do not write `.JCCS/status`. The cache is read and written when `.JCCS/`
exists.

### 6.2 Lines of code

- Lines of code are the non-blank lines of the analysed files: lines with at least one character that is not
  space, tab, form feed, vertical tab or carriage return. Comment and preprocessor lines count.
- Computed from the decoded text already loaded by the engine (`sources/insights/stats.py:count_code_lines`); files
  skipped as binary or oversized count 0.

### 6.3 Counted, review, fixable

- Counted: `sources/engine/outcome.py:counts_toward_failure` with the run's `fail_on` and strict heuristics.
- Review item: a diagnostic with `review = True` that is not counted, or a manual one.
- Fixable: `fix = safe` (`sources/enums.py:FixApplicability.SAFE`).
- From a snapshot (`--last`) the same values come from `counted`, `review`, `detection` and `fixable`; when
  `--fail-on` or `--strict` differs from the recorded run, counted is recomputed from `severity` and `detection`
  with the rules of `counts_toward_failure` (manual never counts, heuristic only with strict).

## 7. Score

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
test vectors of JarTest `INSIGHTS` (`JT_score_formula_vectors`).

### 7.3 Output

Text, one line on stdout:

```text
Score 56/100 (E)  density 7.9 per kLOC  trend +4 since 2026-11-30
```

- `density` is `weighted / kloc` with one decimal.
- `trend` is shown when a reference exists (§7.4): signed delta (`+4`, `-2`, `+0`) and the local date of the
  reference run. No reference: the `trend` part is omitted.

JSON (`--json`):

```json
{
  "schema_version": 1,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "source": "analysis",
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

`source` is `analysis` or `last`; `trend` is `null` without a reference; `weighted` and `density` are numbers
(`density` rounded to 3 decimals); `passed` is `false` only when `--fail-under` is given and not met.

### 7.4 Trend reference

The reference is the newest `full` row of the project with the same selection signature whose `started_at` is before
the start of the current local day. When none exists, the oldest `full` row of the current day with the same
signature, excluding the run being scored with `--last`. When none exists, no trend. A missing or unusable store
gives no trend and no error.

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
- An unwritable path: exit 4, after the score line is printed.

### 7.6 Shields endpoint

`--shields` prints on stdout, instead of the text line:

```json
{"schemaVersion": 1, "label": "coding style", "message": "56 E", "color": "orange"}
```

This is the shields.io endpoint format; its `schemaVersion` key is shields', so the object has no `schema_version`
(INS-12). Users publish it as a file (CI artifact, pages) and point `https://img.shields.io/endpoint?url=...` at it.

### 7.7 Flags and exit codes

| Flag                  | Value        | Default | Meaning                                                                           |
|-----------------------|--------------|---------|-----------------------------------------------------------------------------------|
| project selection set | -            | -       | `-r`, `-c`, `-e`, `--include`, `-R/--only`, `--cache`, `--no-cache`, `[PATH ...]` |
| `--last`              | -            | off     | Score the last recorded full run (snapshot), no analysis                          |
| `--json`              | -            | off     | JSON object of §7.3                                                               |
| `--badge`             | `<path>`     | -       | Write the SVG badge                                                               |
| `--shields`           | -            | off     | Print the shields endpoint JSON                                                   |
| `--fail-under`        | `<n>` 0..100 | -       | Exit 84 when score < n                                                            |
| `--strict`            | -            | off     | `fail_on = info`, strict heuristics, review items weigh 0.5                       |

| ID   | Rule                                                                                      | Result                                           |
|------|-------------------------------------------------------------------------------------------|--------------------------------------------------|
| SC1  | `--json` with `--shields`                                                                 | exit 2                                           |
| SC2  | `--fail-under` not an integer in 0..100                                                   | exit 2                                           |
| SC3  | `--last` with `-R/--only`, `--include`, `-e`, `[PATH ...]`, `--cache`, `--no-cache`, `-c` | exit 2                                           |
| SC4  | `--last` with no snapshot for the project                                                 | exit 4 ("no recorded run; run jccs check first") |
| SC5  | `--last` with an unusable store                                                           | exit 4                                           |
| SC6  | `--badge` with `--shields`                                                                | allowed: both outputs                            |
| SC7  | `--badge` with `--json`                                                                   | allowed                                          |
| SC8  | `--badge` path not writable                                                               | exit 4 (score printed first)                     |
| SC9  | `--strict` with `--last`                                                                  | allowed: recomputed from the snapshot (§6.3)     |
| SC10 | `--fail-under` with `--shields` or `--json`                                               | allowed: exit 84 when not met                    |
| SC11 | `--cache` with `--no-cache`                                                               | exit 2 (K5)                                      |
| SC12 | Zero active rules                                                                         | exit 3 (K12)                                     |

Exit codes: 0 shown, 84 `--fail-under` not met, 2 usage, 3 config, 4 environment, 1 internal, 130 Ctrl-C.

## 8. Stats

### 8.1 Sections and metrics

| Section     | `--by`      | Rows                                                             | Columns                 |
|-------------|-------------|------------------------------------------------------------------|-------------------------|
| Totals      | always      | files, lines of code, diagnostics, counted, review, per severity | value                   |
| Density     | always      | counted per 1000 lines of code                                   | value                   |
| Fixable     | always      | diagnostics with a safe fix, share of all diagnostics            | count, percent          |
| Top rules   | `rule`      | display code without check id, rule id                           | counted, total          |
| Top files   | `file`      | project-relative path                                            | counted, total, density |
| Categories  | `category`  | first component of the rule id (`layout`, `functions`)           | counted, total          |
| Directories | `directory` | first path component, `.` for files at the root                  | counted, total, density |
| Severities  | `severity`  | fatal, major, minor, info                                        | counted, total          |

- Density is `counted / (lines / 1000)` with two decimals; `-` when lines is 0. It is the raw density, not the
  weighted one of the score.
- Diagnostics entering the tables are those at or above the effective `--min-severity`; Totals always count all.
- Rows are ordered by counted (descending), then total (descending), then name (ascending). Each table keeps
  `--top` rows (default 10) and prints `... K more` when rows were dropped. Severities are never cut and keep the
  fixed order fatal, major, minor, info.
- Without `--by`, every section is printed; with `--by`, Totals, Density, Fixable and the named sections, in the
  order of the table whatever the order of the flags. A repeated value is kept once.

### 8.2 Text output

```text
jccs stats  /home/user/minishell  (analysed now)

Totals
  files            42
  lines of code    6214
  diagnostics      46   fatal 0  major 6  minor 36  info 4
  counted          37   (fail on minor)
  review items     5

Density            5.95 counted findings per 1000 lines
Fixable            14 of 46 diagnostics (30%) have a safe fix

Top rules                                   counted  total
  C-L3   layout/spaces                           12     12
  C-F4   functions/number_of_lines                6      6
  ... 7 more

Top files                                   counted  total  density
  src/parser.c                                   15     17    10.42
  ... 20 more
```

`(analysed now)` becomes `(last run 2026-12-04 14:02, jccs 2.2.0)` with `--last`.

### 8.3 JSON output

```json
{
  "schema_version": 1,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "source": "analysis",
  "run": null,
  "fail_on": "minor",
  "totals": {"files": 42, "lines": 6214, "diagnostics": 46, "counted": 37, "review": 5,
             "fatal": 0, "major": 6, "minor": 36, "info": 4},
  "density": 5.95,
  "fixable": {"count": 14, "share": 0.3043},
  "sections": {
    "rule": [{"name": "C-L3", "rule_id": "layout/spaces", "counted": 12, "total": 12}],
    "file": [{"name": "src/parser.c", "counted": 15, "total": 17, "density": 10.42}],
    "category": [], "directory": [], "severity": []
  },
  "truncated": {"rule": 7, "file": 20, "category": 0, "directory": 0, "severity": 0}
}
```

`run` is the snapshot `run` object with `--last`. Sections not selected with `--by` are absent. `density` is `null`
when lines is 0.

### 8.4 Flags and exit codes

| Flag                  | Value                                         | Default | Meaning                                  |
|-----------------------|-----------------------------------------------|---------|------------------------------------------|
| project selection set | -                                             | -       | As `score` §7.7                          |
| `--by`                | `rule\|file\|category\|directory\|severity`   | all     | Sections to print; repeatable            |
| `--top`               | `<n>` int >= 1                                | `10`    | Rows per section                         |
| `--last`              | -                                             | off     | Read the snapshot, no analysis           |
| `--json`              | -                                             | off     | JSON of §8.3                             |
| `--fail-on`           | severity                                      | config  | What counts                              |
| `--min-severity`      | severity                                      | `info`  | What enters the section tables           |

| ID   | Rule                                                                                      | Result                                                   |
|------|-------------------------------------------------------------------------------------------|----------------------------------------------------------|
| ST1  | `--last` with `-R/--only`, `--include`, `-e`, `[PATH ...]`, `--cache`, `--no-cache`, `-c` | exit 2                                                   |
| ST2  | `--last` with no snapshot for the project                                                 | exit 4 ("no recorded run; run jccs check first")         |
| ST3  | `--last` with an unusable store                                                           | exit 4                                                   |
| ST4  | `--top` < 1                                                                               | exit 2                                                   |
| ST5  | `--by` unknown value                                                                      | exit 2                                                   |
| ST6  | `--by` repeated value                                                                     | allowed: kept once                                       |
| ST7  | `--fail-on` with `--last`                                                                 | allowed: counted recomputed (§6.3)                       |
| ST8  | `--min-severity` above `--fail-on`                                                        | allowed: lowered to `fail_on` (`effective_min_severity`) |
| ST9  | `--cache` with `--no-cache`                                                               | exit 2 (K5)                                              |
| ST10 | Zero active rules                                                                         | exit 3 (K12)                                             |

Exit codes: 0 shown (stats never fail on findings), 2 usage, 3 config, 4 environment, 1 internal, 130 Ctrl-C.

## 9. History

### 9.1 Listing

`jccs history` lists the runs of the current project (root from `-r`, else discovery like `check`), newest first,
`full` runs only unless `--all-scopes`:

```text
jccs history  /home/user/minishell  (full runs, newest first)

Date              Version  Scope  Files  Fatal  Major  Minor  Info  Counted  Score  Delta  Commit
2026-12-04 14:02  2.2.0    full      42      0      6     36     4       37  56 E      -3  1a2b3c4
2026-12-03 18:40  2.2.0    full      41      0      7     37     4       40  53 E      +2  9e8d7c6
2026-12-01 10:05  2.2.0    full      40      0      7     35     4       38  54 E       -  -
```

- Dates are local time, minute precision. Commit is the 7 first characters, `-` without git.
- Delta is `counted - counted of the next older listed row`; `-` for the oldest listed row. Signed, `+0` when equal.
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

- `--forget` removes the current project: its `projects` row, its runs and its snapshot (once snapshots exist,
  §4.4). The root does not
  need to exist; `-r` names it.
- `--forget --all` removes every project and every snapshot; the database file and `config.ini` stay. A project
  removed from disk can be forgotten with `-r <old root>`.
- Confirmation on a TTY (stdin and stdout): `Forget 214 runs of /home/user/minishell? [y/N] ` or
  `Forget 7 projects (512 runs)? [y/N] `. Only `y` or `yes` (case-insensitive) confirms; anything else prints
  `nothing forgotten`, exit 0.
- `-y/--yes` skips the confirmation. Without TTY and without `-y`: exit 2.
- Unknown project or no store: `nothing to forget`, exit 0; the store is not created.
- Output after success: `forgot 214 runs of /home/user/minishell`; with `--json`:
  `{"schema_version": 1, "forgotten": [{"id": "...", "root": "...", "runs": 214}]}`.

### 9.5 JSON

```json
{
  "schema_version": 1,
  "project": {"id": "3f9a0c4e1b27d865", "root": "/home/user/minishell"},
  "scopes": ["full"],
  "runs": [
    {"id": 412, "started_at": "2026-12-04T13:02:11Z", "version": "2.2.0", "scope": "full", "files": 42,
     "lines": 6214, "fatal": 0, "major": 6, "minor": 36, "info": 4, "counted": 37, "review": 5, "hidden": 0,
     "score": 56, "grade": "E", "exit_code": 84, "delta": -3, "duration_ms": 412,
     "git": {"branch": "main", "commit": "1a2b3c4d5e6f..."}, "selection": "a41c09be77d2f310"}
  ]
}
```

With `--projects`: `{"schema_version": 1, "projects": [{"id", "root", "missing", "last_run", "result", "score",
"grade", "runs"}]}`. No store or no row: the same object with `"runs": []` (or `"projects": []`), exit 0.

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
     | (since-last: read projects/<id>.json before analysis)
     v
  sources/engine/api.py:check_project -> CheckReport
     |
     v
  outputs (stdout, --report)            --since-last filter (section 5.3)
     |
     v
  sources/subcommands/check/handler.py:_write_run_status, then _record_history
     |-> write_status ----------> <root>/.JCCS/status ----> prompt snippets (plan 14)
     |                                  ^                    ui, prompt --status
     |                                  |
     |      sources/watch/loop.py ------+  (each watch iteration, never history)
     |
     |-> sources/insights/store.py:HistoryStore.record
     |      |
     |      v
     |   ~/.JCCS-global/history.sqlite -> history, history --graph/--projects
     |                                 -> score trend, ui Projects/History
     |
     +-> write_snapshot (full runs, deferred) -> ~/.JCCS-global/projects/<id>.json
                                                 |
                                                 +-> check --since-last
                                                 +-> stats --last, score --last
                                                 +-> ui Overview/Findings (new-since-last)
```

## 11. Decisions

| ID       | Topic                | Decision                                                                                                                                 | Status      |
|----------|----------------------|------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `INS-01` | Store location       | `~/.JCCS-global/`, override `JCCS_GLOBAL_DIR` (absolute only), mode `0700`, files `0600`                                                 | implemented |
| `INS-02` | Store backend        | SQLite (stdlib) for runs, JSON snapshot per project; no new dependency                                                                   | partial     |
| `INS-03` | Concurrency          | WAL, `busy_timeout` 2 s, one `BEGIN IMMEDIATE` per run, atomic JSON replace                                                              | partial     |
| `INS-04` | Failure policy       | Unusable store never changes a `check` exit code; warning only; readers exit 4                                                           | implemented |
| `INS-05` | Project identity     | sha256 of the resolved root, 16 hex; moving a project starts a new history                                                               | implemented |
| `INS-06` | Recording conditions | Outcome 0 or 84; not with `--no-history`, `--ci`, `--stdin`, `--diff`, `--rollback`; project and global `history` both allow it          | implemented |
| `INS-07` | Scope                | `full` without PATH, `--changed-only`, `--stdin-filelist`, `--only`, `--include`                                                         | implemented |
| `INS-08` | Selection signature  | sha256 of only, include, exclude, overrides, plan digest; 16 hex                                                                         | implemented |
| `INS-09` | Snapshot fields      | Spec fields plus `detection`, `review`, `fixable`; never message nor column                                                              | deferred    |
| `INS-10` | Since-last           | Display filter on fingerprints vs the last full snapshot; fixed limited to analysed paths when partial                                   | accepted    |
| `INS-11` | Score                | Fixed weights 10/3/1/0, review 0.5 with `--strict`, exact fractions, round half up                                                       | implemented |
| `INS-12` | Shields JSON         | shields endpoint format as is, no `schema_version` key                                                                                   | accepted    |
| `INS-13` | Retention            | `[history] limit` per project, default 500, pruned on insert                                                                             | implemented |
| `INS-14` | Status file writer   | Every on-disk `check` writes `.JCCS/status`, history settings ignored; not `--ci`, `--stdin`, `--diff`, `--rollback`                     | implemented |
| `INS-15` | Stats and score runs | Analyse without recording, without status, without creating `.JCCS/`                                                                     | accepted    |
| `INS-16` | Score trend          | Newest same-signature full run before today, else oldest of today                                                                        | accepted    |
| `INS-17` | Configurable weights | Score weights in config                                                                                                                  | proposed    |
| `INS-18` | Graph series         | `--graph` takes no value; `--metric <counted\|score\|severity>` (requires `--graph`) picks the series, the parser has no optional values | implemented |
| `INS-19` | Snapshot timing      | `projects/<id>.json` deferred until `--since-last`, `stats --last` or `score --last` reads it                                            | deferred    |
| `INS-20` | No home directory    | Without `JCCS_GLOBAL_DIR` and `HOME`, history is off silently: no warning, no recording                                                  | implemented |

## 12. Invariants and limits

INVARIANT: the exit code of `check` never depends on the global directory, history or display flags
           (`JT_APPLICATION_JCCS_History:JT_history_recording`, `JT_history_settings`: missing, relative, corrupt
           store and invalid global config keep the exit code).
INVARIANT: the store, the snapshots and `.JCCS/status` never contain source text nor diagnostic messages
           (`sources/insights/recorder.py` builds rows from an allow-list of fields).
INVARIANT: `history` (without `--forget`), `stats --last`, `score --last` never write; they open SQLite with `mode=ro`.
INVARIANT: `stats` and `score` never create `.JCCS/` nor the global directory, and never record.
INVARIANT: `--since-last` never changes the exit code (computed on every diagnostic before the filter).
INVARIANT: the score of a given set of counts and lines is identical on every platform (exact fractions, test vectors
           §7.2).
LIMIT:     a moved or renamed project gets a new id; its old history stays under the old path until `history --forget`.
LIMIT:     the score depends on the project `fail_on`: a project with `fail_on = major` does not weigh minor findings.
LIMIT:     on file systems without shared memory WAL is unavailable and concurrent writers wait on a rollback journal.
LIMIT:     a read-only open of a WAL database whose `-shm` file is missing in a read-only directory fails; readers
           report exit 4.
LIMIT:     two concurrent full runs write the snapshot in an undefined order; the last writer wins.
LIMIT:     since-last compares with the last full run even when the rules changed in between; a notice says so.
TODO:      `info --schema` for the JSON outputs of this plan (proposed).
TODO:      snapshot `projects/<id>.json` with its first reader (INS-19, §4.4).
TODO:      `check --since-last`, `stats`, `score` and the badge (§5, §7, §8).

## 13. Open questions

1. Should `stats --top 0` mean "all rows" like `history --limit 0`, or stay refused like `check --top`?
2. Should `history --forget` also remove `.JCCS/status` of the project, so the prompt stops showing it?
3. Should a renamed project be able to adopt its old history (`history --move <old-root>`)?
4. Should the snapshot keep the last N full runs, so that `--since-last` can compare with an older reference
   (`--since-last=<run id>`)?
