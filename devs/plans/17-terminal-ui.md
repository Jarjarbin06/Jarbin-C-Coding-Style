# 17: Terminal UI

Code:    sources/ui/, sources/subcommands/ui/, sources/configs/editor.py, sources/configs/rule_settings.py
Plans:   07-automatic-fixing.md, 13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 18-addon-system.md,
         22-rulesets.md, 25-inline-suppression.md, ui/README.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UI-

The `jccs ui` command: a full-screen Textual application to browse findings, explanations, history and fixes of a
project, with mouse and keyboard, live re-checks and the same write paths as the command line.

This plan is the foundation of the UI (toolkit, threading, first screens, writes, packaging). The folder
`devs/plans/ui/` extends it to every command and flag of JCCS (`ui/00-coverage.md` has the audit of this plan and the
coverage matrix), with the shell, the job model, the visual design, every screen, the common cases and the tests.
Where a plan of that folder changes a decision of this one, it names the decision it supersedes.

## 1. Purpose and scope

The command line is good for scripts and hooks; reading 300 findings, opening the file of each one, applying fixes
one by one and comparing with the last run is easier in an interactive view. `jccs ui` gives that view with the feel
of modern terminal applications: a rich layout, full mouse support, instant feedback, and keyboard shortcuts for
everything.

In scope: architecture, threading, screens, interactions, live mode, styling, accessibility, writes, packaging,
performance budgets and tests of `jccs ui`.

Out of scope:

- the data it shows: the engine (plan 01), the history store (plan 13), change detection (plan 14), explanations
  (plan 15), the fix engine and its journal (plan 07);
- an editor: the UI shows source read-only and edits only through fixes and configuration writes (section 9);
- remote or web UIs.

## 2. Command surface

```text
jccs ui [PATH] [--screen <tab>] [--watch] [--theme <name>] [--no-mouse] [-c <path>] [--ruleset <[language=]set>]
        [--no-suppressions]
```

| Flag                | Value                        | Default                        | Effect                                                    |
|---------------------|------------------------------|--------------------------------|-----------------------------------------------------------|
| `PATH`              | directory                    | discovery                      | Project root; no PATH and no project -> Projects screen   |
| `--screen`          | tab name (ui/01 UIN-13)      | `overview`                     | First tab shown; `history` is an alias of `insights`      |
| `--watch`           | -                            | off                            | Live mode from the start (section 7)                      |
| `--theme`           | theme name                   | `[ui] theme`, else `jccs-dark` | Colour theme (section 8)                                  |
| `--no-mouse`        | -                            | `[ui] mouse`                   | Mouse support off (terminal selection works normally)     |
| `-c`, `--config`    | path                         | discovery                      | Configuration file, as in `check`                         |
| `--ruleset`         | `[language=]set`, repeatable | `[rulesets]`                   | 3.0.0: ruleset of every check of the session (plan 22 §7) |
| `--no-suppressions` | -                            | off                            | 3.5.0: checks honour no inline directive (plan 25 §7.4)   |
| `--no-color`        | -                            | off                            | Inherited: monochrome rendering (section 8.3)             |
| `-h`, `--help`      | -                            | -                              | Inherited                                                 |

- `ui` accepts exactly these flags. `PATH` plays the role of `-r`; the file selection flags of `check` (`-e`,
  `--include`, `-R`) are replaced by the interactive filters of the Findings screen (UI-03). `--ci` and every other
  `check` flag are unknown flags (exit 2).
- Project discovery: `PATH` or the current directory, upward with `find_project_root`. "No project" means that the
  search found neither `.JCCS/` nor `.git` and no `-c` was given; the Projects screen then opens.
- Global configuration `[ui]` (plan 05 section 12.2): `theme` (string), `mouse` (bool, default `true`). The flags win.

## 3. Architecture

### 3.1 Components

```text
argv -> cli.parser -> subcommands.ui.handler.run_ui -> ui.app.run_app -> ui.app.JccsApp
                                                                              |
     +-------------------+-------------------+-------------------+------------+
     v                   v                   v                   v
 ui.tabs.<tab>.pane  ui.overlays.*       ui.modals.*         ui.app.JccsCommands
 ui.shell.bars       (run panel, jobs,   (confirm, diff,     (command palette)
                     console, explain)   error, input)
     |                   |                   |                   |
     +-------------------+---------+---------+-------------------+
                                   v
       ui.session.ProjectSession (state, events)    ui.jobs.JobManager (jobs, lock groups)
                                                                   |
                                                                   v
                                         ui.backend.Backend (one object per area, job bodies)
                                                                   |
     +------------------+------------------+-----------------+-----+-----------+
     v                  v                  v                 v                 v
 subcommands.check  insights.store    watch.poller.Poller  fixers.session   configs.rule_settings
 .handler.run_check insights.score    watch.loop           fixers.journal   explain.build
```

| Module                    | Holds                                                                                          |
|---------------------------|------------------------------------------------------------------------------------------------|
| `sources/ui/app.py`       | `JccsApp(App)`: shell, tabs, global bindings, themes, checks, jobs; `JccsCommands`: palette    |
| `sources/ui/session.py`   | `ProjectSession`: root, configuration, reports, run counters and generation, live flag         |
| `sources/ui/jobs.py`      | `JobManager`: every action as a job, lock groups, threads (ui/02)                              |
| `sources/ui/backend/`     | `Backend`: one backend per area; every call to JCCS code that reads the project, as job bodies |
| `sources/ui/tabs/<tab>/`  | one package per tab: `pane.py`, `keys.py`, `controls.py` and its views (section 5)             |
| `sources/ui/overlays/`    | Run panel, jobs panel, console, notifications, help, Explain viewer                            |
| `sources/ui/widgets/`     | `FileSource`, `RunChart`, `ScoreGauge`, `CheckTile`, `OutputView`, `RuleTree`, `IniTextArea`   |
| `sources/ui/modals/`      | `dialogs.py` (`ConfirmModal`, `ErrorModal`, `InputModal`), `tools.py` (`DiffPreviewModal`)     |
| `sources/ui/themes.py`    | JCCS themes registered with `App.register_theme`                                               |
| `sources/ui/styles/`      | Textual CSS, one `.tcss` file per tab or overlay plus `app.tcss`                               |
| `sources/subcommands/ui/` | `command.py` (flags), `handler.py` (`run_ui`: checks of section 10, lazy import)               |

Dependency rule: only `sources/subcommands/ui/handler.py` imports `sources.ui`, inside `run_ui`. No other module
imports `textual` (INVARIANT, PERF-07 import budget). `sources/ui/` reaches JCCS code through `sources/ui/backend/`,
so tests replace the backend (section 14); the direct imports left are listed in `devs/docs/sources/ui.md` §16.

### 3.2 Threading model

Textual runs an asyncio event loop. JCCS code is synchronous and CPU-bound (a cold check of 300 files takes about
1 s, plan 09 section 6.1), so it MUST NOT run in the event loop.

The job model of `ui/02-jobs-and-backend.md` replaces the worker groups below (UIJ-08): every action is a job of
`sources/ui/jobs.py:JobManager`, run in a thread (a child interpreter for `test` and `update`), in the lock groups
`analysis`, `write`, `install` and `free`; its readers-writer file lock replaces `Backend.write_lock`.

- Every backend call runs in a Textual thread worker (`run_worker(..., thread=True)`). The worker posts its result to
  the app with `App.call_from_thread` or a message; widgets are updated only in the event loop.
- Check runs: worker group `check`, `exclusive=True`. Starting a new check cancels the previous worker. Textual cannot
  stop a thread and `check_project` has no cancellation hook; since 3.6.0 the progress callback of the check job
  (`sources/ui/backend/check.py:_job_progress`) stops a cancelled check at its next file. Its result is dropped:
  each run carries a generation number and a result with an older generation than `ProjectSession.generation` is
  ignored (UI-05).
- Writes (fix apply, configuration save, rollback, registry change): worker group `write`, never cancelled, serialised
  by `Backend.write_lock` (a `threading.Lock`). A check worker takes the same lock for its whole run, so a check never
  reads a file while a fix writes it, and a write waits for a running check.
- Live-mode polling: one long-running thread worker (`watch`) calls `Poller.poll()` every `interval` seconds and posts
  `FilesChanged` after the debounce; it never runs the check itself (section 7.1).
- Quit: the app exits without waiting for check or watch workers (their results are discarded). It waits for a running
  write worker, showing `Finishing a write...`; writes are short (one transaction).
- Reports are immutable once built (`CheckReport` and its diagnostics are frozen dataclasses), so the event loop reads
  them without locks.

### 3.3 Data sources

| Data                       | Source                                                             | When read                              |
|----------------------------|--------------------------------------------------------------------|----------------------------------------|
| Findings, outcome, counts  | `sources/subcommands/check/handler.py:run_check` (`observe=`)      | start, `r`, live change, after a write |
| Project registry, run rows | `sources/insights/store.py` (plan 13)                              | Projects, Overview, History            |
| Last full run fingerprints | `projects/<id>.json` (plan 13 §4)                                  | new-since-last toggle                  |
| Score and grade            | `sources/insights/score.py` (plan 13), from the current report     | after each check                       |
| Explanations               | `sources/explain/build.py` (plan 15)                               | on selection, cached per code          |
| Safe fixes and diffs       | `sources/fixers/session.py:FixSession` (plan 07)                   | File screen, Fixes tab, on demand      |
| Fix journals               | `sources/fixers/journal.py:list_journals`, manifests               | Fix journal screen                     |
| Rule catalog and settings  | `RuleCatalog`, `ProjectConfig`, `sources/configs/rule_settings.py` | Rules screen                           |
| File changes               | `sources/watch/poller.py:Poller` (plan 14)                         | live mode                              |

`CheckOptions` used by the UI: `config_file` from `-c`, `use_cache = None` (configuration decides; the cache is on by
default), `create_project_directory = True` (same silent creation as `check`), no `targets`, no `only`. The UI never
parses CLI output (section 9).

History: UI runs do not insert history rows unless the Run panel `Record in history` is checked (ui/00 UIC-08,
which refines UI-06); every run writes the prompt status file `.JCCS/status` through
`sources/insights/recorder.py` (plan 14 §5.1).

## 4. Screen map and navigation

```text
                      +-----------+
           +--------->| Projects  |<------- no project at start
           |          +-----+-----+
           |                | Enter / double-click
           |                v
     +-----+-----+    +-----------+   1..5 keys, tabs, palette   +-----------+
     |   Help    |    | Overview  |<---------------------------->|  History  |
     +-----------+    +-----+-----+                              +-----------+
        ? any               | top rule / top file click
                            v
                      +-----------+   Enter / double-click   +-----------+
                      | Findings  |------------------------->|   File    |
                      +-----+-----+                          +-----+-----+
                            ^                                      | f: fix preview
                            |                                      v
                      +-----------+                          +-----------+
                      |   Rules   |                          | DiffModal |
                      +-----------+                          +-----------+
                                       +-------------+
                                       | Fix journal |<-- 5, palette
                                       +-------------+
```

- The header shows tabs `Overview  Findings  Rules  History  Journal` (keys `1` to `5`, clickable). Projects is
  reached with `0` or `P`.
- `q` and `Escape` go back (pop the screen or close the modal); on a tab screen with nothing to pop, `q` quits.
  `Ctrl+Q` and `Ctrl+C` quit from anywhere (exit 0).
- The footer shows the key hints of the focused screen (Textual `Footer`); every hint is clickable.
- A status line under the header: `<root>  run #N  HH:MM:SS  <duration>  PASSED|FAILED  <counted> findings  live`
  (live part only in live mode), with a spinner while a check runs.

## 5. Screens

Global bindings, valid on every screen unless a widget with text input has focus:

| Key                | Action                                            |
|--------------------|---------------------------------------------------|
| `?`                | Help screen (every binding of the current screen) |
| `Ctrl+P`           | Command palette                                   |
| `0`, `P`           | Projects                                          |
| `1` to `5`         | Overview, Findings, Rules, History, Fix journal   |
| `r`                | Re-run the check now                              |
| `w`                | Toggle live mode                                  |
| `q`, `Escape`      | Back, or quit on a root screen                    |
| `Ctrl+Q`, `Ctrl+C` | Quit                                              |
| `Tab`, `Shift+Tab` | Focus next or previous pane                       |
| `j`, `k`, arrows   | Move down, up                                     |
| `g`, `G`           | First, last row                                   |
| `Ctrl+D`, `Ctrl+U` | Half page down, up                                |
| `/`                | Focus the search field of the screen              |

Global mouse interactions:

| Gesture                        | Effect                                                          |
|--------------------------------|-----------------------------------------------------------------|
| Click a tab                    | Switch screen                                                   |
| Click a footer key hint        | Run its action                                                  |
| Scroll wheel                   | Scroll the widget under the pointer                             |
| Click outside a modal          | Close the modal (same as `Escape`) when it has no pending write |
| Drag a splitter                | Resize the panes (section 6.2)                                  |
| Hover a severity badge or code | Tooltip: rule title and rationale lead (plan 15 §4.1)           |

### 5.1 Projects

Purpose: pick a project from the registry of `history.sqlite`, add or remove one.

```text
+- jccs ----------------------------------------------------------------------------------------------+
| Projects                                                                                              |
+-------------------------------------------------------------------------------------------------------+
| Path                                  Last run           Result   Counted  Score  Trend              |
|>~/epitech/my_ls                       2026-12-04 10:12   FAILED        12  87 B   ▂▃▃▅▆▇             |
| ~/epitech/minishell                   2026-12-01 18:40   PASSED         0  100 A  ▇▇▇▇▇▇             |
| ~/old/corewar                 missing 2026-10-02 09:03   FAILED        58  41 F   ▁▁▂▂               |
+-------------------------------------------------------------------------------------------------------+
| Enter open  a add  d remove  / search  ? help  q quit                                                 |
+-------------------------------------------------------------------------------------------------------+
```

| Key / gesture         | Action                                                                                                          |
|-----------------------|-----------------------------------------------------------------------------------------------------------------|
| `Enter`, double-click | Open the project (Overview)                                                                                     |
| `a`                   | Add: `InputModal` with a path field, directory completion on `Tab`                                              |
| `d`                   | Remove from the registry: `ConfirmModal` naming the history rows deleted (same code path as `history --forget`) |
| click column header   | Sort by that column; click again to reverse                                                                     |

- A project directory that no longer exists is marked `missing`; opening it shows `ErrorModal`.
- Adding a directory without `.JCCS/` is allowed: the first check creates it, as `check` does.
- Empty state: `No project yet. Press a to add one, or run jccs check inside a project.`
- Unreadable store: `ErrorModal` with the store error and `Run jccs doctor`; the screen stays usable with `a`.

### 5.2 Overview

Purpose: the state of the project at a glance.

```text
+- jccs  ~/epitech/my_ls  run #3  10:12:04  0.42 s  FAILED  12 findings ------------------------------+
| Overview | Findings | Rules | History | Journal                                                      |
+----------------------------------+----------------------------------------------------------------+
|  Score  87 / 100   B             |  Counted over the last 30 runs                                 |
|  density 1.5 per kLOC            |  ▁▂▂▃▃▃▅▅▆▆▆▇▇▇▇▆▆▆▅▅▅▄▄▃▃▃▂▂▂▂                                |
|  trend +4 since 2026-11-30       |                                                                |
+----------------------------------+----------------------------------------------------------------+
|  FATAL 0   MAJOR 4   MINOR 8   INFO 3   REVIEW 2   HIDDEN 0   NEW 3   FIXED 1                    |
+----------------------------------+----------------------------------------------------------------+
|  Top rules                       |  Top files                                                     |
|   C-L3  Spaces            5      |   src/parse.c          6                                       |
|   C-F4  Number of lines   3      |   src/main.c           3                                       |
|   C-G7  Trailing spaces   2      |   include/my.h         2                                       |
+----------------------------------+----------------------------------------------------------------+
| 2 findings / f fix all safe / r re-run / w live / ? help                                          |
+---------------------------------------------------------------------------------------------------+
```

| Key / gesture               | Action                                                               |
|-----------------------------|----------------------------------------------------------------------|
| click a severity tile       | Findings filtered on that severity                                   |
| click `NEW`                 | Findings with the new-since-last toggle on                           |
| click a top rule / top file | Findings filtered on that rule / File screen of that file            |
| hover the chart             | Tooltip with the date and value of the run under the pointer         |
| `f`                         | Fix all safe: same as `check --fix` (section 9.1), with confirmation |

- `NEW` and `FIXED` compare with the last `full` run of `projects/<id>.json`; without one, the tiles show `-` and the
  tooltip `no previous full run`.
- Empty state (no finding): a large `PASSED` with the score; the top lists say `Nothing to fix.`
- While the first check runs: the tiles show a spinner; the chart already shows history.

### 5.3 Findings

Purpose: every shown diagnostic, sortable and filterable.

```text
+- jccs  ~/epitech/my_ls  run #3  FAILED  12 findings ----------------------------------------------+
| Overview | Findings | Rules | History | Journal                                                    |
+-------------------------------------------------------------------------------------------------+
| [F] [M] [m] [i] [review]  rule: ____  category: ____  path: src/____  search: ______  [ ] new   |
+-------------------------------------------------------------------------------------------------+
| Sev    Code        Location            Message                                     Fix  New      |
|>MAJOR  C-F4        src/parse.c:12:1    the body of 'parse' is 27 lines long (max 20)           |
| MINOR  C-L3:comma  src/parse.c:40:9    no space before a comma and one space after it  safe new |
| MINOR  C-G7        src/main.c:3:18     trailing space(s)                               safe     |
+---------------------------------------------------------- 12 of 15 shown (3 filtered) ---------+
| why: A short function does one thing and can be read without scrolling.   see: e explain       |
+-------------------------------------------------------------------------------------------------+
```

| Key / gesture             | Action                                                                   |
|---------------------------|--------------------------------------------------------------------------|
| `Enter`, double-click row | File screen at that line                                                 |
| click a column header     | Sort (severity, code, location, message, fix, new); click again reverses |
| `s`                       | Cycle the sort column                                                    |
| `F`, `M`, `W`, `i`        | Toggle fatal, major, minor, info (`m` marks rows, UIK-17)                |
| `v`                       | Toggle review items                                                      |
| `n`                       | Toggle new-since-last                                                    |
| `/`                       | Focus search (message, code, path; plain substring, case-insensitive)    |
| `e`                       | `ExplainModal` of the selected code (plan 15 text)                       |
| `y`                       | Copy `path:line:col` (native clipboard tool, then OSC 52)                |
| `x`                       | Clear every filter                                                       |
| hover the code cell       | Tooltip with title and rationale lead                                    |

- Filters are combined with AND; the rule and category fields complete from the catalog (Textual `Input`
  suggester); the path field is a prefix or a glob with the syntax of `docs/reference/configuration-file.md`.
- Typing in a filter field re-filters after 150 ms without a keystroke (debounce); the table is rebuilt in the event
  loop from the in-memory report, no check runs.
- The count line `N of M shown (K filtered)` keeps the user aware of hidden rows; `--min-severity` does not exist in
  the UI: every diagnostic of the report is available.
- Empty states: `No finding. The project passes.` or, with filters, `No finding matches the filters. x clears them.`

### 5.4 File

Purpose: one source file with its diagnostics, explanations and safe fixes.

```text
+- jccs  src/parse.c  4 findings ---------------------------------------------------------------------+
|  10 |   }                                       || Diagnostics                                    |
|  11 |                                           ||> 12:1  MAJOR C-F4  body of 'parse' is 27 lines |
|  12 |M  int parse(char const *line)             ||  40:9  MINOR C-L3  space before a comma   safe |
|  13 |   {                                       ||  41:18 MINOR C-G7  trailing space(s)      safe |
|  ...                                          ||------------------------------------------------|
|  40 |m+     add(a , b);                         || Why                                            |
|  41 |m+     return 0;                           || A short function does one thing and can be read|
|                                               || without scrolling. ...                         |
|                                               || Fix: no safe fix. Move steps into helpers.     |
+-----------------------------------------------++------------------------------------------------+
| n next  N previous  f fix preview  e explain  o open in $EDITOR  q back                          |
+--------------------------------------------------------------------------------------------------+
```

- `SourceView` renders the file read-only with syntax colouring (Rich `Syntax`, lexer `c`) and a gutter: line number,
  one severity letter (`F`, `M`, `m`, `i`, `?` for a review item; the highest of the line) and `+` when a safe fix
  exists on that line. Lines are rendered lazily (`ScrollView`, only visible lines).
- The source shown is read from disk when the screen opens and re-read after each check; when the file changed since
  the report, a bar says `File changed since the last check (r to re-run)` and markers are dimmed.

| Key / gesture             | Action                                                                                     |
|---------------------------|--------------------------------------------------------------------------------------------|
| `n`, `N`                  | Next, previous diagnostic (moves the source and the list)                                  |
| click a gutter marker     | Select the diagnostics of that line                                                        |
| click a diagnostic        | Scroll the source to it and select it                                                      |
| double-click a diagnostic | `ExplainModal`                                                                             |
| `f`                       | Fix preview of the safe fixes of this file (`DiffPreviewModal`)                            |
| `o`                       | Open the file at the line in `$VISUAL` or `$EDITOR` (`App.suspend`), then re-run the check |
| `Ctrl+Left`, `Ctrl+Right` | Resize the split by 2 columns                                                              |
| drag the splitter         | Resize the split                                                                           |

Fix preview: `DiffPreviewModal` shows the unified diff of the safe fixes of the file, one hunk per fix group, each
with `[Apply] [Skip]` buttons (keys `y` / `n`, `a` apply all remaining, `q` close). Closing with at least one accepted
hunk opens a `ConfirmModal`: `Write 3 fixes to src/parse.c? A journal is kept (jccs check --rollback).` Then the
write of section 9.1 runs.

- Empty state (file without findings): source only, list says `No finding in this file.`
- Unreadable or deleted file: `ErrorModal`, back to Findings.

### 5.5 Rules

Purpose: browse the catalog, enable or disable rules and checks, edit arguments with validation.

```text
+- Rules -------------------------------------+-------------------------------------------------------+
| v [x] functions                             | C-F4  Number of lines  (functions/number_of_lines)    |
|   [x] C-F1  Coherence of functions  manual  | major  automatic  stable  enabled                     |
|   [x] C-F4  Number of lines                 |                                                       |
|   [ ] C-F8  Comments inside a function      | Arguments                                             |
| > [x] global_scope                          |  max_lines  int  [ 25      ]  default 20  (project)   |
| > [x] layout_inside_a_function_scope        | Checks                                                |
|                                             |  [x] body_lines  major                                |
|                                             |                                                       |
|                                             | [Save]  [Revert]          1 unsaved change            |
+---------------------------------------------+-------------------------------------------------------+
| space toggle  enter edit  ctrl+s save  u revert  e explain  / search  q back                       |
+-----------------------------------------------------------------------------------------------------+
```

| Key / gesture           | Action                                                              |
|-------------------------|---------------------------------------------------------------------|
| `Space`, click checkbox | Toggle a category, rule or check (pending change)                   |
| `Enter`, click a value  | Edit an argument (`Input` with the validator of its `ArgumentSpec`) |
| `Ctrl+S`, click `Save`  | `DiffPreviewModal` of `.JCCS/.jccs.ini`, then write (section 9.2)   |
| `u`, click `Revert`     | Drop pending changes                                                |
| `e`                     | `ExplainModal` of the selected rule                                 |
| `/`                     | Filter the tree by code, id or title                                |
| double-click a node     | Expand or collapse                                                  |

- Changes stay pending until saved; leaving the screen with pending changes asks `Discard 2 unsaved changes?`.
- Invalid input is refused in the field (red border plus the message under it, for example `must be at least 1`);
  `Save` is disabled while a field is invalid.
- Custom rules appear under their category with a `custom` tag; preview rules with `preview`.
- 3.0.0 (UI-17): with enabled addons, the tree gains a package level (`jccs`, then each addon); addon rules carry an
  `addon:<name>` tag, are read-only like built-in ones (toggles and arguments are still written to `.jccs.ini`), and
  rules of a language that is not checked show `language off`. The Findings filters gain `language`. Without addons,
  both screens are unchanged (ADD-13). `ui` loads the addons the project enables, like `check`.

### 5.6 History

Purpose: the trend of the project.

- Top: `RunChart` with the same data and block characters as `history --graph` (plan 13), switchable between
  `counted`, `score` and `severity` (keys `c`, `s`, `v`, or click the legend). Width follows the pane.
- Bottom: `DataTable` of runs (date, version, scope, files, fatal/major/minor/info, counted, score, delta, commit),
  newest first; `a` toggles partial runs (`--all-scopes`).
- Hover a chart column: tooltip with the run date, value and commit; click it selects the row.
- Empty state: `No history yet. Each jccs check run is recorded here.`

### 5.7 Fix journal

Purpose: list the journals of `--fix` runs (UI applies included) and roll one back.

- `DataTable` of journals (id, date, files, latest marker) and, on the right, the files of the selected journal.
- `R` or the `[Rollback]` button: `ConfirmModal` listing the files that will be restored and the warning of plan 07
  for files changed since; then `sources/fixers/journal.py:rollback` in a write worker, a toast with the result, and
  a re-check.
- Empty state: `No fix journal. Journals are kept for the last 5 --fix runs.`

## 6. Layout behaviour

### 6.1 Terminal size

- Minimum: 80 columns by 24 lines. Below, every screen is replaced by `Terminal too small: 72x20, need 80x24.`
  until the terminal grows (Textual `on_resize`); no state is lost.
- Width below 120: split screens (File, Rules, Fix journal) stack their panes vertically, and the explanation panel
  of File becomes a toggle (`e`). Width 160 or more: File shows source, diagnostics and explanation side by side.
- Tables drop columns from the right in a fixed priority when narrow (Findings: `New`, `Fix`, then the message is
  truncated with an ellipsis; the full message is in the tooltip and the detail line).

### 6.2 Splitter

`Splitter` is a one-cell bar between two panes (Textual has no built-in splitter); it does not exist yet (TODO in
section 16):

- `on_mouse_down` captures the mouse (`capture_mouse`), `on_mouse_move` sets the width (or height) of the first pane
  in cells, clamped to 20% to 80% of the container, `on_mouse_up` releases it.
- Double-click resets to the default ratio (50% in File, 40% in Rules).
- Keyboard: `Ctrl+Left` / `Ctrl+Right` (vertical split) and `Ctrl+Up` / `Ctrl+Down` (stacked) move it by 2 cells.
- The bar highlights on hover (`:hover` style) and shows the tooltip `drag to resize`.
- Sizes are kept for the session only (open question 1, answered by ui/01 UIN-08).

## 7. Live mode, toasts and palette

### 7.1 Live mode

- `--watch` or `w` starts the `watch` worker with `sources/watch/poller.py:Poller` on the project (discovered files,
  configuration, custom rule files), `interval` and `debounce` from `[watch]` (plan 14, plan 05 section 4.7).
- `FilesChanged` starts a check (exclusive worker, cache on). A change during a run does not cancel it; the next run
  starts when it ends (plan 14 §2 semantics).
- The status line shows `live` and the time of the last run; the Findings table updates in place: the selected row
  is kept by fingerprint, the scroll offset is kept, rows that appeared are marked `new` with a highlight for 5 s,
  rows that disappeared are removed.
- Writes made by the UI itself (fix, configuration) trigger a run through the same poller; no special case.
- An invalid configuration during live mode shows an `ErrorModal` once and the last good report stays on screen;
  polling continues until the file is fixed (same as `watch`).
- Live mode never applies a fix (INVARIANT) and never records history.

### 7.2 Toasts

Textual `App.notify`, bottom right, 4 s, at most 3 visible:

| Event                              | Severity      | Text                                                               |
|------------------------------------|---------------|--------------------------------------------------------------------|
| live run with new counted findings | `warning`     | `3 new findings: C-L3 x2, C-F4`                                    |
| live run PASSED -> FAILED          | `error`       | `Now FAILED: 12 findings`                                          |
| live run FAILED -> PASSED          | `information` | `PASSED`                                                           |
| fixes written                      | `information` | `3 fixes written to src/parse.c (journal 20261204T101204Z-a1b2c3)` |
| configuration saved                | `information` | `.JCCS/.jccs.ini saved`                                            |
| rollback done                      | `information` | `Rolled back 2 files`                                              |
| write failed                       | `error`       | the error message, plus an `ErrorModal`                            |

A toast is clickable: clicking a new-findings toast opens Findings with the new-since-last filter.

### 7.3 Command palette

`Ctrl+P` opens Textual's command palette with JCCS providers (fuzzy search):

| Entry                              | Action                                                        |
|------------------------------------|---------------------------------------------------------------|
| `Go to: Overview / Findings / ...` | switch screen                                                 |
| `Open file: <path>`                | File screen (every analysed file)                             |
| `Explain: <code> <title>`          | `ExplainModal` (entries of `explain --list`)                  |
| `Filter: severity <level>`         | Findings with that filter                                     |
| `Filter: rule <code>`              | Findings with that filter                                     |
| `Show new since last run`          | Findings with the toggle on                                   |
| `Re-run check`                     | `r`                                                           |
| `Toggle live mode`                 | `w`                                                           |
| `Fix all safe fixes`               | Overview `f`                                                  |
| `Roll back last fix`               | Fix journal, rollback of `latest`                             |
| `Switch theme: <name>`             | theme for this session                                        |
| `Save theme as default`            | writes `[ui] theme` to the global configuration (section 9.3) |
| `Open project: <path>`             | registry entries                                              |

## 8. Styling and accessibility

### 8.1 Themes

- JCCS registers `jccs-dark` (default), `jccs-light` and `jccs-high-contrast` (`sources/ui/themes.py`); every Textual
  built-in theme is also accepted (`--theme nord`). An unknown `--theme` is a usage error listing the names (exit 2);
  an unknown `[ui] theme` in the configuration gives a warning and the default.
- Severity colours are theme variables used by the `.tcss` files: `$jccs-fatal`, `$jccs-major`, `$jccs-minor`,
  `$jccs-info`, `$jccs-review`, `$jccs-new`, `$jccs-pass`, `$jccs-fail`. Each JCCS theme defines them; for a Textual
  built-in theme they map to `$error`, `$warning`, `$accent`, `$secondary`, `$foreground-muted`, `$success`.

### 8.2 Styles

- One `.tcss` file per screen in `sources/ui/styles/`, loaded with `CSS_PATH`; no inline styles in Python except
  computed sizes (splitter).
- `.tcss` files are package data (plan 12): they ship in the wheel with the `[ui]` extra code.

### 8.3 Accessibility

- No information is given by colour only: severities are words or letters (`MAJOR`, `M`), new rows carry `new`, the
  result is `PASSED` / `FAILED` in text, fixable rows show `safe` (INVARIANT, checked by text snapshots without
  colour, section 13).
- `--no-color` or `NO_COLOR` set: the app runs with Textual's monochrome output (`NO_COLOR` is set in the process
  environment before the app starts); highlights use reverse video and bold.
- `--no-mouse` or `[ui] mouse = false`: the app runs with `mouse=False`; the terminal keeps its own selection and
  every action stays reachable by keyboard (every mouse action of section 5 has a key).
- Focus is always visible (Textual focus outline kept in every theme).
- Tooltips repeat information available elsewhere (detail line, Explain modal); nothing is only in a tooltip.

## 9. Writes

The UI writes only through the code paths of the command line (section 16, INVARIANT). Every write runs in a `write`
worker, under `Backend.write_lock`, after an explicit user action and a confirmation.

### 9.1 Fixes

- Fix all safe (Overview `f`): `sources/subcommands/check/fixing.py:run_fixes(report, diff_only=False, backup=True,
  project_directory=...)`, the code of `check --fix`. The confirmation shows the number of fixes and files.
- Per-hunk apply (File screen): the selection entry point that plan 07 adds for `check --interactive` (the fix
  transaction of the accepted edits only); the UI provides the accepted set instead of the terminal prompt. The
  journal holds exactly the accepted edits (plan 07).
- Dirty-file policy, verification and rejected fixes (`jccs/fix-rejected`) are those of plan 07; the UI shows rejected
  fixes in the toast and in Findings.
- After a write: a check runs and the report replaces the old one.

### 9.2 Configuration

- Today the rule-writing operations live in `sources/subcommands/rule/handler.py` (`RuleActions.set`, `toggle`,
  `reset`, `_remove_settings`, `_validate_setting`, `_section_name`, `_edit_config`). `sources/ui/` MUST NOT import
  `sources/subcommands/` (plan 01 dependency rules), so 2.2.0 first moves them, without behaviour change, into the
  configuration layer, which already holds the line editor `sources/configs/editor.py:IniEditor` (UI-08):
  - `sources/configs/editor.py:edit_config_file(path, change)`: the current `_edit_config` (atomic write, reload
    with `load_project_config`, restore of the original text on any error);
  - `sources/configs/rule_settings.py`: `set_setting`, `toggle_rule`, `toggle_check`, `reset_rule`,
    `validate_setting`, `section_name`, as functions over an `IniEditor` and a `ProjectConfig`.
  `RuleActions` then calls these functions, and the existing `jccs rule` tests guard the move.
- Save: the pending changes are applied to an `IniEditor` of the current file text with `rule_settings`;
  `DiffPreviewModal` shows the unified diff; on confirm, `edit_config_file` writes it (errors shown in
  `ErrorModal`).
- Concurrent edit: the file hash read when the screen loaded is compared before writing; a different hash cancels the
  save with `The configuration changed on disk; reload and apply your changes again?` (reload discards pending
  changes after a second confirmation). No merge.
- With `-c <path>`, the file written is that path, as `jccs rule` would write it.

### 9.3 Other writes

| Action                     | Code path                                               | Confirmation                      |
|----------------------------|---------------------------------------------------------|-----------------------------------|
| Rollback                   | `sources/fixers/journal.py:rollback`                    | `ConfirmModal` with the file list |
| Remove a project           | history `--forget` code path (plan 13)                  | `ConfirmModal` with row count     |
| Add a project              | registry insert of plan 13                              | none (no data lost)               |
| Save theme as default      | global configuration writer (plan 05), key `[ui] theme` | none; toast names the file        |
| Status file after each run | `sources/insights/recorder.py` (plan 14 §5.1)           | none (same as `watch`)            |
| `.JCCS/` silent creation   | `ensure_project_directory`, through `check_project`     | none (same as `check`)            |

## 10. Packaging and start-up

- Optional extra in `pyproject.toml`: `[project.optional-dependencies] ui = ["textual==<x.y.z>"]`, pinned exactly like
  the runtime dependencies (`sources/constants.py:RUNTIME_DEPENDENCIES` style, constant `UI_DEPENDENCIES`). The
  version is chosen at implementation: the newest Textual release at least two weeks old that provides `App.run_test`,
  themes (`App.register_theme`), `App.suspend`, `App.copy_to_clipboard` and command palette providers.
- `run_ui` checks, in this order, and stops at the first failure:

| Order | Check                                        | Failure                            |
|-------|----------------------------------------------|------------------------------------|
| 1     | flags parse                                  | exit 2                             |
| 2     | stdin and stdout are TTYs                    | exit 2, `jccs ui needs a terminal` |
| 3     | `importlib.util.find_spec("textual")` found  | exit 4 with the install command    |
| 4     | installed Textual version equals the pin     | warning on stderr, continues       |
| 5     | project configuration valid (when a project) | exit 3 with the loader message     |

- Install command, chosen from `detect_install` (plan 12):

```text
jccs: error: jccs ui needs the optional package textual.
hint: pipx inject jarbin-c-coding-style textual==<x.y.z>
```

  `pip install "jarbin-c-coding-style[ui]"` for a pip install, `uv sync --extra ui` for a git checkout.
- Lazy import: `sources.ui` (and so `textual`) is imported inside `run_ui` after check 3. `jccs --help`,
  `jccs --version`, `jccs check` never import it (import-time test of PERF-07).
- Crash handling: an exception in the app restores the terminal (Textual does), prints `jccs: internal error` with
  the log path, and exits 1. The traceback goes to `<global dir>/logs/ui-<UTC timestamp>.log` (plan 13 §2), the
  only log the UI writes.

## 11. Performance budgets

| Scenario                                                  | Budget                              | How                                                 |
|-----------------------------------------------------------|-------------------------------------|-----------------------------------------------------|
| `jccs ui` to first paint (Overview skeleton), warm Python | <= 400 ms                           | check runs after mount, in a worker                 |
| Key press to repaint                                      | <= 50 ms                            | no JCCS call in handlers                            |
| Findings filter keystroke to repaint, 10 000 rows         | <= 100 ms after the 150 ms debounce | filter in memory, `DataTable.add_rows` in one batch |
| Findings first fill, 10 000 rows                          | <= 300 ms                           | rows built once per report, cached per filter       |
| File screen open, 5 000-line file                         | <= 150 ms                           | `SourceView` renders visible lines only             |
| Live re-check, one file changed, 300 files                | engine time + 50 ms                 | cache on (plan 09: 0.44 s measured)                 |
| Memory on top of the engine report                        | <= 100 MB                           | rows hold references to diagnostics, no copies      |

- `DataTable` renders only visible rows; the UI never builds widgets per diagnostic.
- Explanations are built on selection and cached per code for the session.
- Budgets are measured by the benchmark harness of plan 09 with a scripted pilot; they are targets, not CI gates, in
  2.2.0.

## 12. Flag interactions

| ID  | Rule                                            | Result                                             |
|-----|-------------------------------------------------|----------------------------------------------------|
| U1  | stdin or stdout not a TTY                       | exit 2 ("jccs ui needs a terminal")                |
| U2  | `--ci` or any other `check` flag                | exit 2 (unknown flag)                              |
| U3  | `PATH` not an existing directory                | exit 2                                             |
| U4  | no `PATH`, no project found, no `-c`            | Projects screen                                    |
| U5  | `--screen projects` with a project              | Projects, with that project selected               |
| U6  | `--screen` other than `projects` and no project | exit 2 ("--screen <name> needs a project")         |
| U7  | `--watch` with no project                       | allowed: live mode starts when a project opens     |
| U8  | `--theme` unknown                               | exit 2 with the list of themes                     |
| U9  | `-c` without `PATH` and outside a project       | allowed: root is the current directory, as `check` |
| U10 | `--no-mouse` with `[ui] mouse = true`           | flag wins                                          |
| U11 | `--no-color` or `NO_COLOR`                      | monochrome, same layout                            |
| U12 | configuration invalid at start                  | exit 3                                             |
| U13 | configuration becomes invalid while running     | `ErrorModal`, last report kept, exit unchanged     |
| U14 | Textual missing                                 | exit 4 with the install command                    |
| U15 | Ctrl+C                                          | quit, exit 0                                       |

## 13. Exit codes

| Code | When                              |
|------|-----------------------------------|
| `0`  | quit (`q`, `Ctrl+Q`, `Ctrl+C`)    |
| `1`  | internal error (log path printed) |
| `2`  | usage, no TTY                     |
| `3`  | invalid configuration at start    |
| `4`  | Textual missing                   |

`ui` never exits with 84 or 130.

## 14. Tests

- New JarTest group `UI` (`tests/JT/UI/`, aggregator `tests/JT/JT_UI.py`, listed in `devs/docs/tests.md`). The
  aggregator imports the group only when `textual` is installed and prints `UI group skipped: textual not installed`
  otherwise; `make tests` installs the extra so CI always runs it.
- Each test is a JarTest function that runs an async scenario in `App.run_test` through
  `tests/JT/UI/helpers.py:run_pilot` (from `tests/JT/UI/JT_UI_JCCS_Findings.py`):

```python
app: Any = make_app(env, root, start_tab="findings")

async def scenario(app: Any, pilot: Any) -> int:
    await pilot.press("M")
    await pilot.pause()
    return len(app.pane("findings").listed)

shown: int = run_pilot(app, scenario)
```

- `tests/JT/UI/helpers.py:make_app` builds the app with the production `Backend.engine` on a temporary project and
  fake executors, clocks, child launchers and pollers (`helpers.py`, `fakes_*.py`, plan 11); a test MAY pass its own
  `Backend` to `JccsApp(backend=...)`. No file is written outside a temporary directory.
- Text snapshots: `screen_text(app)` renders the current screen without colour to plain lines; snapshots live in
  `tests/JT/UI/snapshots/<screen>-<width>x<height>.txt` (`JT_UI_JCCS_Visual`) and are compared exactly.
  `JCCS_UPDATE_SNAPSHOTS=1` rewrites them; a rewritten snapshot is reviewed like code.
- Coverage: every screen at 80x24 and 160x50 (layout rules), every binding of section 5 (key and click with
  `pilot.click`), splitter drag (`pilot.mouse_down` / `hover` / `mouse_up`), live update keeping the selection,
  generation drop of a stale result, write lock ordering, every row of U1..U15 (through `run_main` for U1..U3, U6,
  U8, U12, U14 with `textual` hidden by a fake `find_spec`), and the writes of section 9 against a temporary project
  (journal created, configuration restored on invalid save).
- One end-to-end test runs `EngineBackend` on a small temporary project to catch drift between the UI and the engine.

## 15. Decisions

| ID      | Topic                | Decision                                                                                                                                                                               | Status                      |
|---------|----------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------|
| `UI-01` | Toolkit              | Textual, optional extra `[ui]`, exact pin                                                                                                                                              | implemented                 |
| `UI-02` | Engine access        | In-process `check_project` through a `Backend` seam; never CLI output                                                                                                                  | implemented                 |
| `UI-03` | Flags                | `PATH`, `--screen`, `--watch`, `--theme`, `--no-mouse`, `-c` only; filters replace selection flags                                                                                     | superseded (UIN-13, UIK-08) |
| `UI-04` | Threading            | Thread workers for every JCCS call; widgets updated in the event loop only                                                                                                             | implemented                 |
| `UI-05` | Cancellation         | Exclusive check workers, stale results dropped by generation; no engine cancellation hook                                                                                              | superseded (UIJ-08)         |
| `UI-06` | History              | UI runs do not record history rows; they write the status file                                                                                                                         | superseded (UIC-08)         |
| `UI-07` | Writes               | Only CLI code paths, write lock, explicit action and confirmation                                                                                                                      | implemented                 |
| `UI-08` | Configuration writes | Rule-writing code moved from `subcommands/rule/handler.py` to `configs/editor.py` and `configs/rule_settings.py`, shared by `jccs rule` and the UI; diff preview; no merge on conflict | implemented                 |
| `UI-09` | Per-hunk fixes       | The `--interactive` selection entry point of plan 07                                                                                                                                   | implemented                 |
| `UI-10` | Splitter             | Custom widget, mouse capture, 20% to 80%, keyboard resize, session-only sizes                                                                                                          | partial                     |
| `UI-11` | Themes               | `jccs-dark` default, light and high-contrast, Textual themes accepted, severity variables                                                                                              | superseded (UIV-05)         |
| `UI-12` | Accessibility        | No colour-only signal; `--no-mouse`; `NO_COLOR`; every mouse action has a key                                                                                                          | implemented                 |
| `UI-13` | Minimum size         | 80x24, responsive stacking below 120 columns                                                                                                                                           | superseded (UIV-11)         |
| `UI-14` | Start-up order       | flags, TTY, Textual presence, pin warning, configuration                                                                                                                               | superseded (UIE-04)         |
| `UI-15` | Tests                | `App.run_test` pilot inside JarTest functions, fake backend, plain-text snapshots                                                                                                      | implemented                 |
| `UI-16` | Editor               | `o` suspends the app and opens `$VISUAL` / `$EDITOR` at the line                                                                                                                       | implemented                 |
| `UI-17` | Addons in the UI     | Package level and `addon:<name>` tag in Rules, `language` filter in Findings, only with addons                                                                                         | implemented                 |

`UI-03`: the `ui` flags of section 2 also gain `--ruleset` (3.0.0, plan 22) and `--no-suppressions` (3.5.0, plan 25).

## 16. Invariants and limits

INVARIANT: only `sources/subcommands/ui/handler.py:run_ui` imports `sources.ui`, and nothing outside `sources/ui/`
           imports `textual` (`JT_APPLICATION_JCCS_Ui:JT_ui_lazy_import`, PERF-07).
INVARIANT: no JCCS code that reads the project runs in the Textual event loop: it is a job body of
           `sources/ui/backend/`, run by `sources/ui/jobs.py:JobManager` in a thread or a child interpreter.
INVARIANT: the UI never applies a fix without an explicit user action and a confirmation, and every fix goes through
           the fix journal unless `Keep a journal` is off (`JT_UI_JCCS_Writes`).
INVARIANT: every configuration write is validated by reloading it, and the original file is restored on failure
           (`sources/configs/editor.py:edit_config_file`, `JT_UI_JCCS_Rules:JT_rules_edit_config_file_restores`).
INVARIANT: no information is shown by colour only (`JT_UI_JCCS_Accessibility:JT_access_no_colour_only_signal`).
INVARIANT: the verdict shown equals the exit code `jccs check` gives with the same configuration (same `run_check`
           call; `JT_UI_JCCS_EndToEnd:JT_e2e_verdict_equals_check`).
LIMIT:     a cancelled check stops when the engine next reports progress, after a file (3.6.0); a file in progress
           is never interrupted, because `check_project` has no cancellation hook.
LIMIT:     mouse support depends on the terminal; inside `tmux` it needs `set -g mouse on`.
LIMIT:     a copy goes to the native clipboard tool of `sources/ui/clipboard.py`, then OSC 52; without a native tool
           the UI cannot know whether the terminal accepted OSC 52.
TODO:      a JarTest that asserts every backend job body runs outside the event loop thread (second INVARIANT).
TODO:      the `Splitter` widget of section 6.2 (UI-10): mouse drag, double-click reset, the Rules split, the stacked
           keys; File only moves its side pane with `Ctrl+Left` / `Ctrl+Right`
           (`sources/ui/tabs/findings/file_view.py:FileView`).
TODO:      the hover tooltip of a severity badge or a code (section 5): no table cell has one; the detail line and
           the Explain viewer give the title and the rationale lead.

## 17. Open questions

1. Should pane sizes, the last screen and filters persist across sessions in the global configuration? Answered by
   ui/01 UIN-08.
2. Is a right-click context menu (explain, copy location, disable rule for this file) worth a custom widget? Answered
   by ui/01 UIN-09.
3. Should the Rules screen also write `[override:<glob>]` sections ("disable this rule for this file") from the File
   screen? Answered by ui/04 UIK-26.
4. Should Projects show projects found on disk that are not in the registry (scan of a directory chosen by the user)?
