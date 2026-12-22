# 07: Insights

Code:    sources/ui/tabs/insights/, sources/ui/backend/insights.py, sources/ui/widgets/run_chart.py,
         sources/ui/widgets/score_gauge.py, sources/insights/
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 13-insights.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UII-

The Insights tab (`4`) of `jccs ui`: sub-tabs History, Stats and Score that show what `jccs history`, `jccs stats` and
`jccs score` show, with a control for each of their flags, the badge and JSON exports, and the forget actions, all
read from the history store and the snapshot without analysing a file.

## 1. Purpose and scope

Plan 17 section 5.6 decides a History screen (chart, run table, partial runs, metric switch) and an Overview score
tile. Plan `00-coverage.md` section 3 moves History under an Insights tab with Stats and Score (UIC-04), and its
section 4.6 lists the flags that need a control. This plan designs the three sub-tabs.

In scope: data sources and freshness, the three sub-tabs, every flag of section 4.6 of plan 00, exports, forget
actions, states, keys, mouse, confirmations, jobs and the code moves they need.

Out of scope: the store, the snapshot, the score formula and the stats metrics (plan 13, used as they are), the
Projects registry and `history --projects` (plan `08-project-and-setup.md`), the Overview score tile and the Findings
screen that the click-throughs open (plan `04-check-findings-fixes.md`), colours and widgets (plan
`03-visual-design.md`).

## 2. Data sources

### 2.1 What each sub-tab reads

| Sub-tab | Source                                                        | Functions (through `sources/ui/backend/insights.py:InsightsBackend`)               |
|---------|---------------------------------------------------------------|------------------------------------------------------------------------------------|
| History | `history.sqlite`, opened read-only                            | `HistoryStore.open_reader`, `runs`, `project`                                      |
| History | Snapshot: marks its run, finding-level compare                | `snapshot.py:read_snapshot`                                                        |
| Stats   | Snapshot `projects/<id>.json` of the last recorded full check | `read_snapshot`, `stats.py:build_stats`                                            |
| Score   | Snapshot; store for the trend                                 | `read_snapshot`, `snapshot_counts`, `compute_score`, `trend_reference`, `badge.py` |
| All     | Session report: Compare and the current score line only       | `ProjectSession` report (plan 17 section 3.3)                                      |

- The global directory is `sources/insights/store.py:global_directory` of the UI process environment; the project id
  is `project_id` of the session root (plan 13 section 2).
- Insights never analyses (UII-02): no `check_project` call, no configuration load, no cache, as `stats` and `score`
  (plan 13 INS-22, INS-24). The only analysis reachable from this tab is the explicit `Record a full check` action of
  section 2.3, which is a `check` job of plan 04.
- Insights never creates the global directory, the store or `.JCCS/` (plan 13 section 2.3); only the forget actions
  write, and only to an existing store.

### 2.2 Freshness

UI runs do not record history (plan 17 UI-06), so what Insights shows is the last recorded full check, which can be
older than the report on screen. Every sub-tab says it (UII-03):

- The right of the sub-tab bar shows `recorded full check <local date and time>` from
  `sources/insights/snapshot.py:describe_run`; its tooltip adds the JCCS version, `fail_on`, `strict`, the commit.
- History shows a strip above the chart: `24 recorded runs, 20 shown. Checks run in this UI are not recorded.`
- When the session report is newer than the snapshot run, Score shows the current report score apart (section 6.8)
  and Stats shows the strip `The current report (run #3, 10:12) is newer and not recorded.`

### 2.3 Record a full check

`!` or the `Record a full check` button runs a `check` job that records (UII-03):

- argv `jccs check`, plus `-c <path>` when the session uses one; no PATH, no `--only`, no `--include`, so the run is
  `full` (plan 13 section 4.2) and writes the snapshot. The Run panel scope, rule selector and overrides of the
  session are not used; the configuration decides `fail_on` and `strict`, like a plain `jccs check`.
- It records through the same code as `jccs check` (`sources/subcommands/check/handler.py:run_check`, which builds
  the run with `sources/insights/recorder.py:build_run`, section 12), writes `.JCCS/status`, and its report becomes
  the session report (plan 04).
- The button is disabled, with the reason as tooltip, when recording cannot happen (plan 13 section 4.1): no global
  directory, `[jccs] history = false` in the project or global configuration (the tooltip names the file and offers
  `Open configuration`, plan 08), or a store known to be unusable (section 7).
- When the run ends with exit 1 to 5, nothing is recorded; the `ErrorModal` of the check job says so.

### 2.4 Reload

| Event                                                               | Reloads                                                              |
|---------------------------------------------------------------------|----------------------------------------------------------------------|
| A recording `check` job ends (this tab, Run panel, console)         | store rows, snapshot, every sub-tab                                  |
| A forget job ends (this tab, Projects, console `:history --forget`) | every sub-tab                                                        |
| The tab is shown, or every 5 s while shown                          | size and mtime of the store files and the snapshot; a change reloads |
| `Ctrl+R`                                                            | every sub-tab                                                        |

- A reload runs in a `read` job; the old data stays on screen until the new data is ready; the selected run (by id),
  scroll position and toolbar values are kept.
- Recomputations from the toolbar (Stats sections, `--fail-on`, strict) reuse the snapshot already read and run in a
  `read` job, debounced 150 ms; no JCCS call runs in the event loop (plan 17 invariant).

## 3. Layout of the Insights tab

| Sub-tab | Default focus | Content                                                     | CLI it mirrors |
|---------|---------------|-------------------------------------------------------------|----------------|
| History | run table     | Range and metric toolbar, chart, run table, run detail line | `jccs history` |
| Stats   | first section | Toolbar, totals, section tables or bars, Next               | `jccs stats`   |
| Score   | strict toggle | Gauge, values, formula, trend, badge and shields            | `jccs score`   |

- `[` and `]` switch sub-tabs; the last one is kept for the session and in `<global>/ui/state.json` (plan 01 UIN-08).
- `jccs ui --screen history` (plan 17) opens Insights on History (UII-01).
- Every sub-tab shows its equivalent command at the right of its toolbar (`jccs stats --top 5 --fail-on major`);
  `K` copies it.
- At 120 columns or more, the panes of a sub-tab sit side by side as in the mockups; below, they stack and scroll.

## 4. History

### 4.1 Range

| Control      | Values                                       | Default | Flag                    |
|--------------|----------------------------------------------|---------|-------------------------|
| Range        | last 20, 50, 100, 500, all, custom number    | last 20 | `--limit <n>` (`0` all) |
| Since        | any, 1 day, 7 days, 30 days, 90 days, custom | any     | `--since <value>`       |
| Partial runs | off, on                                      | off     | `--all-scopes`          |

- `l` opens the range menu with both lists; the custom entries open an `InputModal`. A custom limit is an integer
  `>= 0`; a custom since is `YYYY-MM-DD` or `<n>[mhdw]`, checked with the function of `history --since`
  (`parse_since`, section 12); an invalid value shows the CLI message under the field (`Invalid --since value '7x'.
  Give a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).`).
- Limit and since combine as in the CLI: the rows started at or after `since`, newest first, at most `limit`.
- `a` toggles partial runs; partial rows show `partial` in Scope and their delta compares with the next older listed
  row of any scope (plan 13 section 9.1).
- The range is kept per project in `state.json`.

### 4.2 Chart

`sources/ui/widgets/run_chart.py:RunChart` draws the rows of the table, oldest left (UII-06):

- One bar per run, 1 to 4 cells wide with a one-cell gap when the pane is wide enough; height 7 lines at 40 lines of
  terminal, 4 at 24; 8 levels per cell with `▁▂▃▄▅▆▇█`, the same levels as `history --graph` scaled to the height.
- More runs than columns: the newest runs that fit, and the note `showing the last 96 of 120 runs`.
- The y axis shows the minimum and maximum; the x axis the first and last dates, as plan 13 section 9.2.
- Metric (`M` cycles, or click the legend): `counted` (default), `score`, `severity`. `severity` draws four labelled
  charts (`fatal`, `major`, `minor`, `info`) that share one scale, as the CLI.
- Partial runs, when shown, carry `p` under their bar on the axis line, so the scope is not given by colour only (plan
  17 UI-12).
- With metric `score` and a `fail under` value set in Score (section 6.6), a dotted line marks the threshold.
- 3.0.0: runs whose addons differ from the next newer run carry `+` on the axis line with the tooltip of plan 13
  INS-27.

Interactions:

| Gesture or key                  | Effect                                                             |
|---------------------------------|--------------------------------------------------------------------|
| Hover a bar                     | Tooltip: date, value of the metric, score and grade, scope, commit |
| Click a bar                     | Selects its row in the table and moves the chart cursor (`^^^^`)   |
| `Left`, `Right` (chart focused) | Previous, next run; the table follows                              |
| `Home`, `End` (chart focused)   | Oldest, newest run shown                                           |
| `Enter` (chart focused)         | Compare the run under the cursor (section 4.4)                     |

### 4.3 Run table

Columns, from the `history --json` run object; the default set is the CLI table plus Result:

| Column                    | Content                                             | Default |
|---------------------------|-----------------------------------------------------|---------|
| Date                      | `started_at` in local time, minute precision        | shown   |
| Version                   | JCCS version of the run                             | shown   |
| Scope                     | `full` or `partial`                                 | shown   |
| Files                     | Analysed files                                      | shown   |
| Fatal, Major, Minor, Info | Diagnostics per severity                            | shown   |
| Counted                   | Failing findings                                    | shown   |
| Score                     | Score and grade (`56 E`)                            | shown   |
| Delta                     | Counted minus the next older listed row (`+3`, `-`) | shown   |
| Result                    | `PASSED` or `FAILED` from `exit_code`               | shown   |
| Commit                    | First 7 characters, `-` without git                 | shown   |
| Id                        | Run id                                              | hidden  |
| Lines                     | Lines of code                                       | hidden  |
| Review                    | Review items                                        | hidden  |
| Hidden                    | Diagnostics hidden by `--min-severity`              | hidden  |
| Duration                  | `duration_ms` as seconds                            | hidden  |
| Branch                    | Git branch                                          | hidden  |
| Selection                 | Selection signature                                 | hidden  |

- `Columns...` in the header context menu (`.` on the header row) shows or hides columns; the set and the widths are
  kept in `state.json` (UIN-08).
- Newest first; `s` and `S` sort on another column; Delta keeps its date-order meaning and its header then reads
  `Delta (by date)`.
- The row of the snapshot run (its id equals the snapshot `run.id`) carries `snapshot` in the detail line and in the
  tooltip of its date.
- The detail line under the table shows every field of the selected run, hidden columns included.
- At 80 columns the table keeps Date, Scope, Counted, Score, Delta, Commit.

### 4.4 Compare

`Enter` on a row (or on the chart cursor) opens the compare modal of that run against the current report of the
session (UII-07); with two rows marked (`m`), `Enter` compares the two runs.

```text
+- Compare ----------------------------------------------------------------------------+
|               Run #411 2026-12-04 09:40    Current report (UI run #3)      Change    |
| Files                             42                            43          +1       |
| Lines                           6230                          6301         +71       |
| Fatal                              0                             0          +0       |
| Major                              7                             5          -2       |
| Minor                             37                            30          -7       |
| Info                               4                             4          +0       |
| Counted                           40                            33          -7       |
| Review                             5                             5          +0       |
| Score                           53 E                          60 D          +7       |
|                                                                                      |
| fail on minor in both; same selection signature                                      |
| Findings: only against the snapshot run (#412, 2026-12-04 14:02)                     |
+--------------------------------------------------------------------------------------+
| Y copy as text   Escape close                                                        |
+--------------------------------------------------------------------------------------+
```

- The current report numbers use the counts of the session report: `counts_toward_failure` with its own `fail_on`,
  lines from the report texts, score with `score_files` (as the Overview tile, plan 17 section 3.3).
- When the `fail_on` or strict setting differs, or the selection signature of the current report
  (`selection_signature`) differs from the run's, a line says so: `different selection: the rules, their settings or
  the files differ`.
- Finding-level comparison exists only against the snapshot run, the only run with fingerprints (plan 13 section
  4.4): the modal then adds `New 5  Fixed 2` (`compare_since_last`) with `Show new in Findings`, which opens Findings
  with the new-since-last toggle on (plan 17 section 5.3).
- A partial current report (paths, `--only`, `--include`) is compared with a note `the current report is partial`.
- Without a current report (no check run yet in the session), `Enter` shows `Run a check first (r) to compare.`

The context menu of a run (plan 01 section 7) holds: Compare with current, Recorded findings of this run (snapshot
run only: a read-only table of the snapshot diagnostics, code, check, severity, path and line, counted, review,
fixable, without messages since the snapshot has none; `Enter` opens the File screen at that line), Copy commit,
Copy run as JSON, Forget this project, Forget all projects. Plan 01 section 7 lists `Forget runs before`; the store
forgets whole projects only (`HistoryStore.forget`), so the entry is dropped (UII-09).

### 4.5 Forget

- Forget this project: `F`, the run context menu or the palette. `ConfirmModal` `Forget 214 runs of
  /home/user/minishell? The runs and the snapshot are deleted; Stats and Score stay empty until the next recorded
  check. This cannot be undone.`; `Enter` cancels. Argv `jccs history --forget -y`.
- Forget all projects: the run context menu or the palette, no key. `TypedConfirmModal` `Forget 7 projects (512
  runs)? Every project and snapshot is deleted; config.ini and the database file stay.`; typing `all` enables the
  button. Argv `jccs history --forget --all -y`.
- The UI asks first and passes `-y` (plan 02 UIJ-06). The job kind is `maintenance` (group `write`); it runs the
  same function as `history --forget` (`HistoryStore.forget`, `delete_snapshots`).
- No store or no row for the project: the actions are disabled with `Nothing to forget` (the CLI prints `nothing to
  forget` and creates nothing).
- After the job: toast with the CLI result line (`forgot 214 runs of /home/user/minishell`), reload of every
  sub-tab, of the Projects registry and of the Overview `NEW` and `FIXED` tiles, which show `-` (plan 17 section 5.2).
- Projects (plan 08) offers the same two actions on its rows; both call this code.

### 4.6 Export

- `c` copies the JSON of `history --json` with the current range flags (`--limit`, `--since`, `--all-scopes`): the
  payload of plan 13 section 9.5, built by the same functions (section 12).
- `Ctrl+S` saves the same JSON to a file picked with `FilePickerModal` (default `history-<project name>.json` in the
  project root); an existing file asks `Replace history-minishell.json?`. Job kind `export`.
- `Y` on a row copies it as text; `y` copies its full commit hash.

### 4.7 Mockups

History at 120x40:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- run #3 10:12:04 0.42 s -- FAILED 37 ------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings   3 Rules  [4 Insights]  5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
| [History]  Stats   Score                                                      recorded full check 2026-12-04 14:02   |
| 24 recorded runs, 20 shown. Checks run in this UI are not recorded.  [Record a full check]   jccs history --limit 20 |
| Range [last 20 v]  Since [any v]  [ ] Partial runs (a)  Metric (*) counted ( ) score ( ) severity (M)                |
| -------------------------------------------------------------------------------------------------------------------- |
|   48 |████ ▃▃▃▃ ▃▃▃▃                                                                                                 |
|      |████ ████ ████ ▁▁▁▁ ▆▆▆▆                                                                                       |
|      |████ ████ ████ ████ ████ ▄▄▄▄ ▄▄▄▄                                                                             |
|      |████ ████ ████ ████ ████ ████ ████ ▇▇▇▇      ▂▂▂▂                                                              |
|      |████ ████ ████ ████ ████ ████ ████ ████ ▅▅▅▅ ████                                                              |
|      |████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ▃▃▃▃ ████                     ████                 |
|   37 |████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ████ ▆▆▆▆ ▆▆▆▆ ▁▁▁▁ ▁▁▁▁ ████ ▁▁▁▁            |
|      +----------------------------------------------------------------------------------------------------           |
|                                               selected 2026-12-04 09:40, counted 40, 77e01fa -> ^^^^                 |
|       2026-11-12                                                                           2026-12-04                |
| -------------------------------------------------------------------------------------------------------------------- |
|   Date              Version Scope   Files Fatal Major Minor Info Counted  Score  Delta  Result Commit                |
|   2026-12-04 14:02  2.2.0   full       42     0     6    36    4      37  56 E      -3  FAILED 1a2b3c4               |
| > 2026-12-04 09:40  2.2.0   full       42     0     7    37    4      40  53 E      +3  FAILED 77e01fa               |
|   2026-12-03 18:40  2.2.0   full       41     0     6    35    4      37  55 E      +0  FAILED 9e8d7c6               |
|   2026-12-03 11:15  2.2.0   full       41     0     6    35    4      37  55 E      -1  FAILED c0ffee1               |
|   2026-12-02 16:02  2.2.0   full       40     0     7    34    4      38  54 E      +0  FAILED 5b6a7c8               |
|   2026-12-02 10:30  2.2.0   full       40     0     7    34    4      38  54 E      -2  FAILED d1e2f3a               |
|   2026-12-01 10:05  2.2.0   full       40     0     7    35    4      40  52 E      +1  FAILED -                     |
|     ... 13 more rows (scroll)                                                                                        |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| -------------------------------------------------------------------------------------------------------------------- |
| #411  2026-12-04 09:40  full  lines 6230  review 5  hidden 0  0.41 s  main 77e01fa  selection a41c09be  no snapshot  |
| Enter compare with current  F forget this project  c copy JSON  Ctrl+S save JSON  . more (forget all, copy commit)   |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Enter compare  a partial runs  M metric  l range  F forget  c copy JSON  Ctrl+S save JSON  ? help                    |
+----------------------------------------------------------------------------------------------------------------------+
```

History at 80x24:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- FAILED 37 ----------------------- [?] -+
|  0 Proj  1 Over  2 Find  3 Rule [4 Insi] 5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
| [History] Stats  Score                                                       |
| last 20, full runs, counted          [Record a full check]                   |
|  48|██ ▅▅ ▅▅    ▂▂                                                           |
|    |██ ██ ██ ██ ██ ▅▅ ▅▅ ▂▂                                                  |
|    |██ ██ ██ ██ ██ ██ ██ ██ ▄▄ ▇▇ ▁▁ ▁▁    ▁▁             ▁▁                 |
|  37|██ ██ ██ ██ ██ ██ ██ ██ ██ ██ ██ ██ ▇▇ ██ ▄▄ ▄▄ ▁▁ ▁▁ ██ ▁▁              |
|    +------------------------------------------------------------             |
|     2026-11-12                                      2026-12-04               |
|   Date              Scope  Counted  Score  Delta  Commit                     |
|   2026-12-04 14:02  full        37  56 E      -3  1a2b3c4                    |
| > 2026-12-04 09:40  full        40  53 E      +3  77e01fa                    |
|   2026-12-03 18:40  full        37  55 E      +0  9e8d7c6                    |
|   2026-12-03 11:15  full        37  55 E      -1  c0ffee1                    |
|     ... 16 more rows                                                         |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
|                                                                              |
| Enter compare  a partial  M metric  l range  ? help                          |
+------------------------------------------------------------------------------+
```

## 5. Stats

### 5.1 Toolbar

| Control      | Values                                                      | Default                 | Flag              |
|--------------|-------------------------------------------------------------|-------------------------|-------------------|
| By           | rule, file, category, directory, severity; language (3.0.0) | all checked (no `--by`) | `--by` (repeated) |
| View         | table, bars                                                 | table                   | `--graph`         |
| Top          | integer >= 1                                                | 10                      | `--top <n>`       |
| All rows     | off, on                                                     | off                     | `--all-rows`      |
| Fail on      | recorded (`<level>`), info, minor, major, fatal             | recorded                | `--fail-on`       |
| Min severity | info, minor, major, fatal                                   | info                    | `--min-severity`  |

- `b` opens the By checklist. The last checked section cannot be unchecked (tooltip `At least one section`), since
  the CLI has no way to ask for none. With every section checked, the equivalent command has no `--by`; otherwise it
  repeats `--by` for each checked section.
- Language (INS-26, 3.0.0) is listed only when the snapshot holds more than one language; it is checked by default
  in that case, as the CLI prints the section without `--by`.
- `+` and `-` change Top by 1; typing in the field sets it; values below 1 are refused in the field (ST4).
- `f` opens the Fail on menu; `recorded (minor)` names the `fail_on` of the snapshot run. Another level recomputes the
  counted flags from the snapshot (ST7, plan 13 section 6.3) and the strip says `recomputed for fail on major`.
- `<` and `>` lower and raise Min severity. A value above Fail on is lowered to it, as the CLI does (ST8), and the
  control shows `major (lowered to minor: fail on)`.
- Every change recomputes with `build_stats` in a `read` job (section 2.4); the equivalent command updates.

### 5.2 Header block

| Line    | Content (plan 13 section 8.1 wording)                                                                        |
|---------|--------------------------------------------------------------------------------------------------------------|
| Totals  | files, lines of code, diagnostics per severity, failing (`at or above <fail_on>`), to review, recorded score |
| Density | failing findings per 1000 lines of code, two decimals, `n/a` without lines                                   |
| Fixable | `<n> of <m> diagnostics have a safe fix` and `[Fix them]`, the Fixes session on the current report (plan 04) |

Each number has the CLI note as tooltip, so the meaning of `failing` and `to review` is one hover away.

### 5.3 Sections

- Table view: one table per selected section with the CLI columns (failing, all, per kLOC for files and directories,
  note for severities), rows ordered as the CLI (plan 13 section 8.1), cut at Top, rows without failing findings left
  out unless All rows is on.
- The left-out lines are links: `... 4 more (--top)` sets Top to the size of that section; `... 3 rules without
  failing findings (a)` turns All rows on.
- Bars view (`v`): the bars of plan 13 section 8.5, `█` failing then `░` the rest of the total, scaled on the largest
  row of each section, with `<counted> of <total>`, the density of files and directories, the note of severity rows.
  The bar width is the room left in the pane, at most 60 cells; one legend line comes first. Severity bars take the
  colour of their severity, and the characters carry the same information without colour.
- At 120 columns or more the sections sit two per row (rules and files, categories and directories, severities and
  Next, languages alone); below, one per row in CLI order.
- `Tab` and `Shift+Tab` move between sections; inside a section the list keys of plan 01 apply.

### 5.4 Next

The Next block holds the CLI lines (plan 13 section 8.1), each as an action:

| CLI line               | Action in the UI                                                                               |
|------------------------|------------------------------------------------------------------------------------------------|
| `jccs explain <rule>`  | Explain viewer of the rule (plan `06-rules-and-explain.md`)                                    |
| `jccs check <file>`    | Findings filtered on the file; the menu adds `Check only this file` (Run panel scope, plan 04) |
| `jccs check --fix`     | Fixes session on the current report (plan 04)                                                  |
| `jccs history --graph` | History sub-tab, metric counted                                                                |

`Enter` runs the action of the selected line; `K` copies its CLI command.

### 5.5 Click-through to Findings

`Enter` or a double-click on a section row opens Findings with a filter (UII-11):

| Section     | Findings filter                                            |
|-------------|------------------------------------------------------------|
| Top rules   | rule = code                                                |
| Top files   | path = file                                                |
| Categories  | category = name                                            |
| Directories | path = `<directory>/` prefix; `(root)` = files at the root |
| Severities  | that severity only                                         |
| Languages   | language = name (3.0.0)                                    |

- Findings shows the current report, not the snapshot; it shows the banner `Filtered from Stats (recorded check of
  2026-12-04 14:02); the current report may differ.` until the filters change.
- `e` on a rule row opens the Explain viewer; the context menu adds `Copy name`, `Explain`, `Show in Rules`.

### 5.6 Export

- `c` copies the JSON of `stats --json` with the current `--by`, `--top`, `--fail-on` and `--min-severity`: the
  payload of plan 13 section 8.3 (`stats_payload`). It keeps every row whatever All rows says, and it is the same in
  table and bars view (ST11, ST14); the equivalent command of the export leaves out `--graph` and `--all-rows`.
- `Ctrl+S` saves it (default `stats-<project name>.json`), like section 4.6.

### 5.7 Mockups

Stats at 120x40, table view:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- run #3 10:12:04 0.42 s -- FAILED 37 ------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings   3 Rules  [4 Insights]  5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  History  [Stats]  Score                                                      recorded full check 2026-12-04 14:02   |
| By [x] rule [x] file [x] category [x] directory [x] severity (b)   View (*) table ( ) bars (v)   Top [10_] (+ -)     |
| [ ] All rows (a)   Fail on [recorded: minor v] (f)   Min severity [info v] (< >)              jccs stats --top 10    |
| -------------------------------------------------------------------------------------------------------------------- |
| Totals  files 42   lines 6214   diagnostics 46 (fatal 0, major 6, minor 36, info 4)   failing 37   to review 5       |
|         score 56/100 (E) of the recorded check   density 5.95 failing per 1000 lines   fixable 14 of 46 (safe fix)   |
| ---------------------------------------------------------+---------------------------------------------------------- |
| Top rules                       failing   all            |Top files                       failing   all   per kLOC   |
|   C-L3   Spaces                      12    12            |  src/parser.c                       15    17      48.08   |
|   C-L6   Blank lines                  8     8            |  src/exec.c                          9    10      21.43   |
|   C-F4   Number of lines              5     5            |  src/builtins/cd.c                   6     6      40.00   |
|   C-G7   Trailing spaces              4     4            |  include/minishell.h                 4     4      30.77   |
|   C-F2   Naming functions             2     7            |  src/main.c                          3     4      62.50   |
|   ... 4 more (--top)                                     |  ... 15 more (--top)                                      |
|   ... 3 rules without failing findings (a)               |                                                           |
| ---------------------------------------------------------+---------------------------------------------------------- |
| Categories                      failing   all            |Directories                     failing   all   per kLOC   |
|   layout_inside_a_function_scope     22    22            |  src                                31    36       6.38   |
|   functions                           7    12            |  include                             4     4      30.77   |
|   global_scope                        6     8            |  (root)                              2     6       1.71   |
|   header_files                        2     4            |                                                           |
| ---------------------------------------------------------+---------------------------------------------------------- |
| Severities                      failing   all            |Next                                                       |
|   fatal                               0     0            |  > Explain C-L3          why it exists, how to fix        |
|   major                               6     6            |    Findings of parser.c  most failing findings            |
|   minor                              31    36            |    Fix 14 safe fixes     opens 5 Fixes                    |
|   info                                0     4 never fails|    History               how these numbers changed        |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| Enter on a row: Findings filtered on it (current report, which may differ from this recorded check)                  |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Enter findings  v bars  b sections  a all rows  f fail on  < > min severity  c copy JSON  ? help                     |
+----------------------------------------------------------------------------------------------------------------------+
```

Stats at 80x24, bars view:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- FAILED 37 ----------------------- [?] -+
|  0 Proj  1 Over  2 Find  3 Rule [4 Insi] 5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
|  History [Stats] Score                                                       |
| Bars: █ failing  ░ not failing          top 10  fail on minor  (v table)     |
| Top files                                                                    |
|   src/parser.c  ██████████████████████████░░░░  15 of 17  48.08              |
|   src/exec.c    ████████████████░░               9 of 10  21.43              |
|   src/builti..  ███████████                      6 of 6   40.00              |
|   include/mi..  ███████                          4 of 4   30.77              |
|   ... 16 more (--top)                                                        |
| Severities                                                                   |
|   fatal                                          0 of 0                      |
|   major         █████                            6 of 6                      |
|   minor         ██████████████████████████░░░░  31 of 36                     |
|   info          ░░░                              0 of 4   never fails        |
|   PgDn: Top rules, Categories, Directories, Next                             |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
|                                                                              |
| Enter findings  v table  b sections  ? help                                  |
+------------------------------------------------------------------------------+
```

## 6. Score

### 6.1 Gauge and grade

`sources/ui/widgets/score_gauge.py:ScoreGauge` shows:

- the score in large digits and the grade with its range (`grade E (50 to 59)`);
- a 0 to 100 bar (40 cells, or the pane width up to 60) with the grade boundaries 50, 60, 70, 80, 90 and their
  letters, the filled part up to the score, a `^` under the score and a `|` under the `fail under` value;
- the grade colour of the badge (plan 13 section 7.5) on the filled part; the letters and markers carry the same
  information in monochrome.

### 6.2 Values

The CLI lines of plan 13 section 7.3, each with its note: `Counted` (per severity, `fail on <level>`), `Lines`,
`Density` (one decimal, `weighted failing findings: fatal 10, major 3, minor 1`), and with strict the `review` count
and the note `strict: every severity and review items count`.

### 6.3 Formula

The formula pane shows the computation of plan 13 section 7.1 with the numbers of the snapshot (UII-12):

```text
weighted = 10 x fatal <f> + 3 x major <M> + 1 x minor <m> [+ 0.5 x review <r>]   = <weighted>
kloc     = max(1, <lines> / 1000)                                                 = <kloc>
density  = <weighted> / <kloc>                                                    = <density, 3 decimals>
score    = floor(100 / (1 + <density> / 10) + 0.5)                                = <score>
grade    = <letter> (<range>)
```

The values come from `compute_score` (exact fractions); the pane only formats them, so the score shown is the score
`jccs score` prints.

### 6.4 Strict

`t` toggles strict (`--strict`): counts recomputed from the snapshot with `snapshot_counts(snapshot, info, True)`,
review items weigh 0.5, the formula adds its review term, the notes change as the CLI ones. The trend still compares
with the recorded score of the reference run (plan 13 section 7.4), and the trend line says `(recorded, not strict)`.

### 6.5 Trend

- `Trend +4 since 2026-11-30 (score then 52)` from `trend_reference`, as the CLI line.
- A sparkline of the recorded scores of the full runs with the selection signature of the snapshot run, last 20, the
  reference run marked under it. Hover shows date and score; a click opens History with that run selected.
- No reference: `Trend  -  no earlier full run with the same selection`. Unusable store: `Trend  -  history store
  unavailable`; the CLI prints nothing in both cases (SC11), and the copied text leaves these lines out.

### 6.6 Fail under

- `u` opens an `InputModal` for an integer 0 to 100 (empty clears it), checked as `--fail-under` (SC2).
- The gauge shows the `|` marker; the toolbar says `met` or `not met, 56 < 60`. Nothing fails in the UI: exit codes do
  not exist there (plan 00 section 4.6), and the value is informational.
- The value is kept per project in `state.json` (UIN-08) and drawn on the History score chart (section 4.2).

### 6.7 Badge, shields and JSON

- Save badge (`b`): a modal shows a text preview (the parts `coding style` and `56 E`, the grade colour, the size,
  the `<title>` text) and a `FilePickerModal` (default `<root>/coding-style.svg`). Missing folders are created, as
  the CLI does; an existing file asks `Replace coding-style.svg?` (UII-14). An `export` job writes
  `render_badge(score, grade)` atomically. With strict on, the badge carries the strict score, as `score --strict
  --badge`.
- Copy shields JSON (`B`): copies `shields_payload(score, grade)`, the object `score --shields` prints.
- Save shields JSON (context menu, palette): saves the same object to a file, as `jccs score --shields > <file>`.
- Copy JSON (`c`): copies `score --json` with the current strict and fail under values (`score_payload`).
- Save JSON (`Ctrl+S`): saves it (default `score-<project name>.json`).

- A badge write that fails (permissions, read-only folder) shows `ErrorModal` with the CLI message (SC8) and the hint
  to pick another path; the modal stays open.
- The badge preview is text: the terminal cannot show the SVG. `o` in the modal after the save opens the file with
  `App.open_url` (`file://` URL).

### 6.8 Current report score

Under the trend, `Current report of this UI (not recorded): 61 D`, computed as the Overview tile (plan 17 section
5.2), with `Record a full check` (section 2.3). With a partial current report it reads `(partial run, not
comparable)`. The line never takes part in copies and exports, which stay equal to `jccs score`.

### 6.9 Mockups

Score at 120x40:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- run #3 10:12:04 0.42 s -- FAILED 37 ------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings   3 Rules  [4 Insights]  5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  History   Stats  [Score]                                                     recorded full check 2026-12-04 14:02   |
| [ ] Strict (t)   Fail under [60_] (u): not met, 56 < 60                                   jccs score --fail-under 60 |
| -------------------------------------------------------------------------------------------------------------------- |
| Score of the recorded full check                  |How the score is computed                                         |
|                                                   |  weighted = 10 x fatal 0 + 3 x major 6                           |
|         56 / 100      grade E                     |             + 1 x minor 31                  = 49                 |
|                                                   |  kloc     = max(1, 6214 / 1000)             = 6.214              |
|   0                   50  60  70  80  90  100     |  density  = 49 / 6.214                      = 7.885              |
|   |         F         | E | D | C | B | A |       |  score    = floor(100 / (1 + 7.885 / 10)                         |
|   ██████████████████████░░░░░░░░░░░░░░░░░░        |                   + 0.5)                    = 56                 |
|                         ^ |                       |  grade    = E (50 to 59)                                         |
|   ^ score 56   | fail under 60                    |                                                                  |
|                                                   |Trend  +4 since 2026-11-30 (score then 52)                        |
| Counted  fatal 0  major 6  minor 31               |  ▁▁▂▂▂▃▃▃▄▃▄▄▅▄▅▅▆▆▅▆                                            |
|          failing findings (fail on minor)         |  last 20 full runs with the same selection                       |
| Lines    6214 non-blank lines of code             |                                                                  |
| Density  7.9 per kLOC                             |Current report of this UI (not recorded): 61 D                    |
|          weighted failing findings:               |                                                                  |
|          fatal 10, major 3, minor 1               |                                                                  |
| -------------------------------------------------------------------------------------------------------------------- |
| Badge  [ coding style | 56 E ]   orange #fe7d37, flat, 20 px          [Save badge... b]  [Copy shields JSON B]       |
| Shields {"schemaVersion": 1, "label": "coding style", "message": "56 E", "color": "orange"}                          |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| [Record a full check]  updates the recorded score with the current files                                             |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| t strict  u fail under  b save badge  B copy shields  c copy JSON  Ctrl+S save JSON  ? help                          |
+----------------------------------------------------------------------------------------------------------------------+
```

Score at 80x24:

```text
+- jccs 2.2.0 -- ~/epitech/minishell -- FAILED 37 ----------------------- [?] -+
|  0 Proj  1 Over  2 Find  3 Rule [4 Insi] 5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
|  History  Stats [Score]                                                      |
| 56 / 100  E      [ ] strict (t)   fail under 60: not met (u)                 |
|   |         F         | E | D | C | B | A |                                  |
|   ██████████████████████░░░░░░░░░░░░░░░░░░                                   |
|                         ^ |                                                  |
|                                                                              |
| Counted  fatal 0  major 6  minor 31 (fail on minor)                          |
| Lines    6214      Density 7.9 per kLOC                                      |
| Trend    +4 since 2026-11-30 (score then 52)  ▁▁▂▂▂▃▃▃▄▃▄▄▅▄▅▅▆▆▅▆           |
| Formula  10x0 + 3x6 + 1x31 = 49; 49 / 6.214 = 7.885; -> 56                   |
| Current UI report (not recorded): 61 D                                       |
|                                                                              |
| [Save badge b]  [Copy shields B]  [Copy JSON c]                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
|                                                                              |
| t strict  u fail under  b badge  ? help                                      |
+------------------------------------------------------------------------------+
```

## 7. States

| State                                            | Shown                                                                                                                  |
|--------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|
| No project                                       | Tab disabled (plan 01 section 2)                                                                                       |
| Loading                                          | Skeleton chart, table and blocks                                                                                       |
| No global directory                              | `No history: no global directory. Set HOME or JCCS_GLOBAL_DIR.` (ST13, SC5); recording disabled                        |
| Relative `JCCS_GLOBAL_DIR`                       | `JCCS_GLOBAL_DIR must be an absolute path.`, `Run doctor`                                                              |
| No store or no row (H10)                         | History: `No history yet. Each recorded jccs check run is listed here.`, `Record a full check`                         |
| No snapshot (ST2, SC4)                           | History lists the runs; Stats and Score: `No recorded full check for this project.`, the reason, `Record a full check` |
| Range gives no row                               | History: `No run in this range. l changes it.`                                                                         |
| Store busy (`database is locked`)                | History: `History store busy, retrying...`, 3 tries 2 s apart, then `Retry`; Score: no trend                           |
| Store unreadable, corrupt, newer (H9)            | History: error state, reason, `Run doctor` (System > Doctor, group `global`), `Retry`; Score: no trend                 |
| Snapshot unreadable, malformed, newer (ST3, SC5) | History: snapshot run not marked; Stats and Score: error state, `Run doctor`, `Retry`                                  |
| Recording off (`[jccs] history = false`)         | Strip `Recording is off in <file>`, `Open configuration`                                                               |
| Data older than the session report               | Strips of section 2.2, current score line                                                                              |
| Forget running                                   | Actions disabled, `Forgetting...`                                                                                      |
| Update in progress                               | Write actions disabled (`install` group)                                                                               |

The reason of a missing snapshot comes from the store: `only partial runs are recorded` (paths, `--only`,
`--include`) or `no run recorded`.

The error states are full-pane: the message, the hint, and the buttons; the toolbars stay visible but disabled. The
sub-tab bar marks a sub-tab in an error state with `!`.

## 8. Keys and mouse

Screen keys never reuse global keys (plan 01 UIN-02).

| Sub-tab | Key                            | Action                                    | Mouse                                 |
|---------|--------------------------------|-------------------------------------------|---------------------------------------|
| All     | `!`                            | Record a full check                       | button                                |
| All     | `c`, `Ctrl+S`                  | Copy JSON, save JSON                      | context menu                          |
| All     | `K`                            | Copy the equivalent command               | click the command                     |
| History | `l`                            | Range menu                                | click Range, Since                    |
| History | `a`                            | Partial runs                              | click the checkbox                    |
| History | `M`                            | Next metric                               | click the legend                      |
| History | `Tab`                          | Chart, table, detail line                 | click                                 |
| History | `Left`, `Right`, `Home`, `End` | Chart cursor (chart focused)              | hover, click a bar                    |
| History | `Enter`                        | Compare (one row, or the two marked rows) | double-click a row or bar             |
| History | `m`                            | Mark a row for a two-run compare          | `Ctrl` click                          |
| History | `F`                            | Forget this project                       | context menu                          |
| History | `y`, `Y`                       | Copy commit, copy row                     | middle-click the commit               |
| History | `s`, `S`                       | Sort on the column, descending            | click a column header                 |
| History | `.`                            | Run menu (section 4.4)                    | right-click a row                     |
| Stats   | `b`                            | By checklist                              | click a checkbox                      |
| Stats   | `v`                            | Table or bars                             | click View                            |
| Stats   | `+`, `-`                       | Top up, down                              | click the field                       |
| Stats   | `a`                            | All rows                                  | click the checkbox or a left-out line |
| Stats   | `f`                            | Fail on menu                              | click Fail on                         |
| Stats   | `<`, `>`                       | Min severity down, up                     | click Min severity                    |
| Stats   | `Enter`                        | Findings filtered on the row; Next action | double-click                          |
| Stats   | `e`                            | Explain the rule of the row               | hover the code: tooltip               |
| Score   | `t`                            | Strict                                    | click the checkbox                    |
| Score   | `u`                            | Fail under                                | click the field or the gauge          |
| Score   | `b`, `B`                       | Save badge, copy shields JSON             | buttons                               |
| Score   | `o`                            | Open the saved badge (badge dialog)       | -                                     |
| Score   | `Enter`                        | On the sparkline: History at that run     | click a sparkline cell                |

Help and palette entries come from `sources/ui/keymap.py` (plan 01 UIN-06); the palette adds `Insights: Forget all
projects`, `Insights: Save shields JSON`, `Insights: Record a full check`.

## 9. Confirmations

| Action                              | Modal                                    | Default button |
|-------------------------------------|------------------------------------------|----------------|
| Forget this project                 | `ConfirmModal` with the run count        | `Cancel`       |
| Forget all projects                 | `TypedConfirmModal`, type `all`          | `Cancel`       |
| Replace an existing export or badge | `ConfirmModal` naming the file           | `Cancel`       |
| Record a full check                 | none: it adds one run, like `jccs check` | -              |

## 10. Jobs, locks and reload

| Action                    | Job kind (plan 02) | Group      | Argv shown                                     | Reload after                      |
|---------------------------|--------------------|------------|------------------------------------------------|-----------------------------------|
| Load History              | `read`             | `free`     | `jccs history` with the range flags            | -                                 |
| Load and recompute Stats  | `read`             | `free`     | `jccs stats ...` with the toolbar flags        | -                                 |
| Load and recompute Score  | `read`             | `free`     | `jccs score [--strict] [--fail-under n]`       | -                                 |
| Record a full check       | `check`            | `analysis` | `jccs check [-c <path>]`                       | every sub-tab, report screens     |
| Forget, forget all        | `maintenance`      | `write`    | `jccs history --forget [--all] -y`             | every sub-tab, Projects, Overview |
| Save JSON, badge, shields | `export`           | `free`     | the `--json`, `--badge` or `--shields` command | nothing                           |

- Reads never wait for writes of other processes beyond the 2 s busy timeout of the store (plan 13 section 2.4).
- A forget job waits for a running check (shared `write_lock`); the tab shows it queued.

## 11. Exports

| Export       | Payload function               | Equals                                         | Default file name        |
|--------------|--------------------------------|------------------------------------------------|--------------------------|
| History JSON | `history_payload` (section 12) | `jccs history --json` with the range flags     | `history-<project>.json` |
| Run JSON     | `run_payload` of one row       | one element of `runs[]`                        | clipboard only           |
| Stats JSON   | `stats_payload`                | `jccs stats --json` with the toolbar flags     | `stats-<project>.json`   |
| Score JSON   | `score_payload`                | `jccs score --json` with strict and fail under | `score-<project>.json`   |
| Badge        | `render_badge`                 | `jccs score --badge <path>`                    | `coding-style.svg`       |
| Shields JSON | `shields_payload`              | `jccs score --shields`                         | `shields-<project>.json` |

`<project>` is the name of the root directory. Files are written atomically (`write_atomically`); copies above
64 KiB turn into a save, as plan `06-rules-and-explain.md` section 8.9 says.

## 12. Code moves

Plan 17 keeps `sources/ui/` away from `sources/subcommands/`; plan 02 UIJ-07 moves the logic first (UII-18). The
Insights tab and `InsightsBackend` import no handler; `Record a full check` reaches the check handler through
`CheckBackend`, like every check of the UI (LIMIT of section 15):

| Logic of the handlers                                          | Lives in                                                                                   |
|----------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| `jccs history`: `--since`, run payload, deltas, JSON payload   | `sources/insights/history_view.py:parse_since`, `run_payload`, `deltas`, `history_payload` |
| `jccs history --forget` (without the prompt)                   | `sources/insights/store.py:forget_projects`                                                |
| `jccs score`: trend reference, JSON payload                    | `sources/insights/score.py:trend_reference`, `score_payload`                               |
| `jccs stats --json` payload                                    | `sources/insights/stats.py:stats_payload`                                                  |
| Recording of `jccs check` (`check/handler.py:_record_history`) | `sources/insights/recorder.py:record_run`                                                  |

`run_history`, `run_score`, `run_stats` and `run_check` call them; the `history`, `stats`, `score` and history
recording JarTests guard the move. Plan 02 section 10 names `sources/subcommands/score/` as a UI backend; the UI calls
`sources/insights/` only. The last row is not done (TODO of section 15): `_record_history` stays in
`sources/subcommands/check/handler.py` and builds the run with `sources/insights/recorder.py:build_run`;
`record_run` does not exist.

## 13. Coverage

Rows of plan `00-coverage.md` section 4.6 and their control:

| Command and flag                       | Control                                                     | Section  |
|----------------------------------------|-------------------------------------------------------------|----------|
| `history`, `--limit`, `--since`        | Range and Since menus, run table                            | 4.1, 4.3 |
| `history --all-scopes`                 | Partial runs toggle                                         | 4.1      |
| `history --graph`, `--metric`          | Chart with the metric switch                                | 4.2      |
| `history --forget`, `--all`, `-y`      | Forget this project, Forget all projects (asked, then `-y`) | 4.5      |
| `history --json`                       | Copy and save JSON                                          | 4.6      |
| `history --projects`                   | Projects tab (plan 08)                                      | -        |
| `stats`, `--by`, `--top`, `--all-rows` | By checklist, Top, All rows                                 | 5.1      |
| `stats --graph`                        | Bars view                                                   | 5.3      |
| `stats --fail-on`, `--min-severity`    | Fail on and Min severity menus                              | 5.1      |
| `stats --json`                         | Copy and save JSON                                          | 5.6      |
| `score`, `--strict`                    | Score sub-tab, strict toggle                                | 6        |
| `score --badge`, `--shields`           | Save badge, copy or save shields JSON                       | 6.7      |
| `score --fail-under`                   | Fail under marker and status                                | 6.6      |
| `score --json`                         | Copy and save JSON                                          | 6.7      |
| `-r` of the three commands             | The session project root                                    | 2.1      |

## 14. Decisions

| ID       | Topic            | Decision                                                                                                   | Status      |
|----------|------------------|------------------------------------------------------------------------------------------------------------|-------------|
| `UII-01` | Layout           | Insights holds History, Stats, Score; `--screen history` opens Insights on History                         | implemented |
| `UII-02` | Sources          | Store (read-only) and snapshot only, through the CLI functions; Insights never analyses                    | implemented |
| `UII-03` | Freshness        | Every sub-tab names the recorded check it shows; `Record a full check` runs a plain recording `jccs check` | implemented |
| `UII-04` | Range            | Limit and since presets with custom values checked like the CLI; chart and table share the rows            | implemented |
| `UII-05` | Metric keys      | `M` cycles the metric, the legend is clickable; supersedes the `c`, `s`, `v` keys of plan 17 section 5.6   | implemented |
| `UII-06` | Chart            | Bars 1 to 4 cells wide, newest runs that fit, `p` marks partial runs, cursor synced with the table         | implemented |
| `UII-07` | Compare          | Summary compare of a run (or two marked runs) with the current report; findings only for the snapshot run  | implemented |
| `UII-08` | Forget           | Forget this project with a count confirmation, forget all with a typed `all`; `maintenance` jobs with `-y` | implemented |
| `UII-09` | Run menu         | Plan 01 `Forget runs before` dropped (no backend); `Recorded findings of this run` reads the snapshot      | implemented |
| `UII-10` | Stats toolbar    | Every `stats` flag is a toolbar control, recomputed from the cached snapshot in a read job                 | implemented |
| `UII-11` | Click-through    | Stats rows open Findings filters on the current report, with a banner naming the recorded check            | implemented |
| `UII-12` | Score breakdown  | Gauge, values, formula and trend show `compute_score` results; the current report score is never exported  | implemented |
| `UII-13` | Fail under       | Informational value per project in `state.json`, drawn on the gauge and the History score chart            | implemented |
| `UII-14` | Badge            | Preview, path picker, folders created, existing file confirmed (the CLI overwrites silently)               | implemented |
| `UII-15` | Exports          | Copies and files equal the `--json`, `--badge` and `--shields` outputs of the same flags                   | implemented |
| `UII-16` | Reload           | After recording and forget jobs, on show, and every 5 s while shown when the store or snapshot changed     | implemented |
| `UII-17` | Store errors     | Busy: three retries, then an error state; corrupt, newer or no global directory: error state with doctor   | implemented |
| `UII-18` | Code moves       | History, stats, score and recording logic moves from `sources/subcommands/` to `sources/insights/`         | partial     |
| `UII-19` | Language section | The 3.0.0 Language section appears only for multi-language snapshots (INS-26)                              | implemented |
| `UII-20` | Next block       | The Next lines of `stats` are UI actions that keep their command copyable                                  | implemented |

## 15. Invariants and limits

INVARIANT: Insights never calls `check_project` except through the explicit `Record a full check` job
           (`JT_UI_JCCS_Insights:JT_insights_no_analysis`, which makes every analysis call fail).
INVARIANT: Insights never creates the global directory, the store, a snapshot or `.JCCS/`
           (`JT_UI_JCCS_Insights:JT_insights_never_creates`).
INVARIANT: every copied or saved payload equals the output of the command with the same flags
           (`JT_UI_JCCS_Insights:JT_insights_history_payload_parity`, `JT_insights_stats_payload_parity`,
           `JT_insights_score_payload_parity`).
INVARIANT: the score, grade and counts shown equal `jccs score` with the same strict setting
           (`JT_UI_JCCS_Insights:JT_insights_score_payload_parity`).
INVARIANT: forget actions run only after their confirmation (`JT_UI_JCCS_Insights:JT_insights_forget_confirmation`).
LIMIT:     what Insights shows lags behind the session report until a recorded full check runs (plan 17 UI-06).
LIMIT:     finding-level comparison exists only for the last recorded full run, the only one with a snapshot.
LIMIT:     the strict trend compares with a recorded score that was not strict (plan 13 section 7.4).
LIMIT:     the badge preview is a text drawing; the SVG itself is not rendered in the terminal.
LIMIT:     `Record a full check` runs through `CheckBackend`, which imports `sources/subcommands/check/handler.py`
           (`devs/docs/sources/ui.md` §17).
TODO:      UII-18: move the recording step of `jccs check` (`sources/subcommands/check/handler.py:_record_history`)
           to `sources/insights/recorder.py:record_run` (plan 04 has the same TODO).
TODO:      plan 13 section 7.4 says the delta also compares under `--strict`, but `jccs score --strict` prints no trend
           (`sources/subcommands/score/handler.py:run_score` passes no reference); the Score sub-tab shows the trend
           with `(recorded, not strict)` and leaves it out of the copied JSON (`InsightsBackend.build_score`), so the
           copy equals the command: settle plan 13 section 7.4 and the screen line together.

## 16. Open questions

1. Should the UI record its own full runs when `[ui] record = true` (a new global key), instead of the explicit
   `Record a full check`? Proposed: no in 2.2.0 (plan 17 UI-06 stays).
2. Should History compare any two runs at the finding level, which needs a snapshot per run (store growth)?
   Proposed: no; plan 13 keeps one snapshot per project.
3. Should the badge default path come from a configuration key (`[history] badge`), so that CI and the UI write the
   same file? Proposed: open, to decide with plan 10.
