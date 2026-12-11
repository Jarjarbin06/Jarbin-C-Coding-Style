# 17: Terminal UI

Code:    sources/ui/, sources/subcommands/ui/, sources/configs/editor.py, sources/configs/rule_settings.py
Plans:   07-automatic-fixing.md, 13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 18-addon-system.md,
         ui/README.md
Checked: 2026-12-09
Status:  accepted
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
jccs ui [PATH] [--screen <projects|overview|findings|rules|history>] [--watch] [--theme <name>] [--no-mouse]
        [-c <path>]
```

| Flag             | Value                                                | Default         | Effect                                                    |
|------------------|------------------------------------------------------|-----------------|-----------------------------------------------------------|
| `PATH`           | directory                                            | discovery       | Project root; no PATH and no project -> Projects screen   |
| `--screen`       | `projects`, `overview`, `findings`, `rules`, `history` | `overview`    | First screen shown                                        |
| `--watch`        | -                                                    | off             | Live mode from the start (section 7)                      |
| `--theme`        | theme name                                           | `[ui] theme`, else `jccs-dark` | Colour theme (section 8)                   |
| `--no-mouse`     | -                                                    | `[ui] mouse`    | Mouse support off (terminal selection works normally)     |
| `-c`, `--config` | path                                                 | discovery       | Configuration file, as in `check`                         |
| `--no-color`     | -                                                    | off             | Inherited: monochrome rendering (section 8.3)             |
| `-h`, `--help`   | -                                                    | -               | Inherited                                                 |

- `ui` accepts exactly these flags. `PATH` plays the role of `-r`; the file selection flags of `check` (`-e`,
  `--include`, `-R`) are replaced by the interactive filters of the Findings screen (UI-03). `--ci` and every other
  `check` flag are unknown flags (exit 2).
- Project discovery: `PATH` or the current directory, upward with `find_project_root`. "No project" means that the
  search found neither `.JCCS/` nor `.git` and no `-c` was given; the Projects screen then opens.
- Global configuration `[ui]` (plan 05 section 12.2): `theme` (string), `mouse` (bool, default `true`). The flags win.

## 3. Architecture

### 3.1 Components

```text
argv -> cli.parser -> subcommands.ui.handler.run_ui -> ui.app.JccsApp.run()
                                                          |
             +----------------------+---------------------+-------------------+----------------------+
             v                      v                     v                   v                      v
   ui.screens.projects    ui.screens.overview    ui.screens.findings   ui.screens.file      ui.screens.rules
   ui.screens.history     ui.screens.journal     ui.screens.help       ui.modals.*          ui.palette
             |                      |                     |                   |                      |
             +----------------------+----------+----------+-------------------+----------------------+
                                               v
                                  ui.session.ProjectSession (state, messages)
                                               |
                                               v
                                  ui.backend.Backend (thread workers, write lock)
          +------------------+-----------------+------------------+------------------+------------------+
          v                  v                 v                  v                  v                  v
 engine.api.check_project  insights.store  watch.poller.Poller  subcommands.check.fixing  fixers.journal  configs.rule_settings
                                                                                                   explain.build
```

| Module                          | Holds                                                                            |
|---------------------------------|----------------------------------------------------------------------------------|
| `sources/ui/app.py`             | `JccsApp(App)`: screens, global bindings, themes, command palette providers       |
| `sources/ui/session.py`         | `ProjectSession`: root, config path, current report, previous fingerprints, run generation |
| `sources/ui/backend.py`         | `Backend` protocol and `EngineBackend`: every call to JCCS code, in workers       |
| `sources/ui/messages.py`        | Textual messages: `CheckStarted`, `CheckFinished`, `CheckFailed`, `FilesChanged`, `WriteDone` |
| `sources/ui/screens/*.py`       | one module per screen (section 5)                                                 |
| `sources/ui/widgets/*.py`       | `SourceView`, `Splitter`, `SeverityBadge`, `FilterBar`, `RunChart`, `DiffView`, `KeyHints` |
| `sources/ui/modals/*.py`        | `ConfirmModal`, `DiffPreviewModal`, `ErrorModal`, `ExplainModal`, `InputModal`    |
| `sources/ui/palette.py`         | command palette providers (section 7.3)                                           |
| `sources/ui/themes.py`          | JCCS themes registered with `App.register_theme`                                  |
| `sources/ui/styles/*.tcss`      | Textual CSS, one file per screen plus `app.tcss`                                  |
| `sources/subcommands/ui/`       | `command.py` (flags), `handler.py` (`run_ui`: checks of section 10, lazy import)  |

Dependency rule: only `sources/subcommands/ui/handler.py` imports `sources.ui`, inside `run_ui`. No other module
imports `textual` (INVARIANT, PERF-07 import budget). `sources/ui/` imports JCCS code only through `ui/backend.py`,
so tests replace the backend (section 13).

### 3.2 Threading model

Textual runs an asyncio event loop. JCCS code is synchronous and CPU-bound (a cold check of 300 files takes about
1 s, plan 09 section 6.1), so it MUST NOT run in the event loop.

- Every backend call runs in a Textual thread worker (`run_worker(..., thread=True)`). The worker posts its result to
  the app with `App.call_from_thread` or a message; widgets are updated only in the event loop.
- Check runs: worker group `check`, `exclusive=True`. Starting a new check cancels the previous worker. Textual cannot
  stop a thread, and `check_project` has no cancellation hook, so the old thread runs to its end and its result is
  dropped: each run carries a generation number and `CheckFinished` with an older generation than
  `ProjectSession.generation` is ignored (UI-05).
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

| Data                         | Source                                                                  | When read                         |
|------------------------------|-------------------------------------------------------------------------|-----------------------------------|
| Findings, outcome, counts    | `sources/engine/api.py:check_project(root, CheckOptions(...))`          | start, `r`, live change, after a write |
| Project registry, run rows   | `sources/insights/store.py` (plan 13)                                   | Projects, Overview, History       |
| Last full run fingerprints   | `projects/<id>.json` (plan 13 §4)                                       | new-since-last toggle             |
| Score and grade              | `sources/insights/score.py` (plan 13), from the current report          | after each check                  |
| Explanations                 | `sources/explain/build.py` (plan 15)                                    | on selection, cached per code     |
| Safe fixes and diffs         | `sources/fixers/engine.py:collect_fixes`, `fix_file` (plan 07)          | File screen, on demand            |
| Fix journals                 | `sources/fixers/journal.py:list_journals`, manifests                    | Fix journal screen                |
| Rule catalog and settings    | `RuleCatalog`, `ProjectConfig`, `sources/configs/rule_settings.py`      | Rules screen                      |
| File changes                 | `sources/watch/poller.py:Poller` (plan 14)                              | live mode                         |

`CheckOptions` used by the UI: `config_file` from `-c`, `use_cache = None` (configuration decides; the cache is on by
default), `create_project_directory = True` (same silent creation as `check`), no `targets`, no `only`. The UI never
parses CLI output (section 9).

History: UI runs do not insert history rows, like `watch` iterations (UI-06); they write the prompt status file
`.JCCS/status` after each run through `sources/insights/recorder.py` (plan 14 §5.1).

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

| Key                 | Action                                  |
|---------------------|-----------------------------------------|
| `?`                 | Help screen (every binding of the current screen) |
| `Ctrl+P`            | Command palette                         |
| `0`, `P`            | Projects                                |
| `1` to `5`          | Overview, Findings, Rules, History, Fix journal |
| `r`                 | Re-run the check now                    |
| `w`                 | Toggle live mode                        |
| `q`, `Escape`       | Back, or quit on a root screen          |
| `Ctrl+Q`, `Ctrl+C`  | Quit                                    |
| `Tab`, `Shift+Tab`  | Focus next or previous pane             |
| `j`, `k`, arrows    | Move down, up                           |
| `g`, `G`            | First, last row                         |
| `Ctrl+D`, `Ctrl+U`  | Half page down, up                      |
| `/`                 | Focus the search field of the screen    |

Global mouse interactions:

| Gesture                         | Effect                                                    |
|---------------------------------|-----------------------------------------------------------|
| Click a tab                     | Switch screen                                             |
| Click a footer key hint         | Run its action                                            |
| Scroll wheel                    | Scroll the widget under the pointer                       |
| Click outside a modal           | Close the modal (same as `Escape`) when it has no pending write |
| Drag a splitter                 | Resize the panes (section 6.2)                            |
| Hover a severity badge or code  | Tooltip: rule title and rationale lead (plan 15 §4.1)     |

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

| Key / gesture        | Action                                                                         |
|----------------------|--------------------------------------------------------------------------------|
| `Enter`, double-click | Open the project (Overview)                                                   |
| `a`                  | Add: `InputModal` with a path field, directory completion on `Tab`             |
| `d`                  | Remove from the registry: `ConfirmModal` naming the history rows deleted (same code path as `history --forget`) |
| click column header  | Sort by that column; click again to reverse                                    |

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

| Key / gesture               | Action                                                          |
|-----------------------------|-----------------------------------------------------------------|
| click a severity tile       | Findings filtered on that severity                              |
| click `NEW`                 | Findings with the new-since-last toggle on                      |
| click a top rule / top file | Findings filtered on that rule / File screen of that file       |
| hover the chart             | Tooltip with the date and value of the run under the pointer    |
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

| Key / gesture             | Action                                                             |
|---------------------------|--------------------------------------------------------------------|
| `Enter`, double-click row | File screen at that line                                           |
| click a column header     | Sort (severity, code, location, message, fix, new); click again reverses |
| `s`                       | Cycle the sort column                                              |
| `F`, `M`, `m`, `i`        | Toggle severity filters fatal, major, minor, info                  |
| `v`                       | Toggle review items                                                |
| `n`                       | Toggle new-since-last                                              |
| `/`                       | Focus search (message, code, path; plain substring, case-insensitive) |
| `e`                       | `ExplainModal` of the selected code (plan 15 text)                 |
| `y`                       | Copy `path:line:col` to the clipboard (OSC 52, `App.copy_to_clipboard`) |
| `x`                       | Clear every filter                                                 |
| hover the code cell       | Tooltip with title and rationale lead                              |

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

| Key / gesture               | Action                                                           |
|-----------------------------|------------------------------------------------------------------|
| `n`, `N`                    | Next, previous diagnostic (moves the source and the list)        |
| click a gutter marker       | Select the diagnostics of that line                              |
| click a diagnostic          | Scroll the source to it and select it                            |
| double-click a diagnostic   | `ExplainModal`                                                   |
| `f`                         | Fix preview of the safe fixes of this file (`DiffPreviewModal`)  |
| `o`                         | Open the file at the line in `$VISUAL` or `$EDITOR` (`App.suspend`), then re-run the check |
| `Ctrl+Left`, `Ctrl+Right`   | Resize the split by 2 columns                                    |
| drag the splitter           | Resize the split                                                 |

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

| Key / gesture             | Action                                                             |
|---------------------------|--------------------------------------------------------------------|
| `Space`, click checkbox   | Toggle a category, rule or check (pending change)                  |
| `Enter`, click a value    | Edit an argument (`Input` with the validator of its `ArgumentSpec`) |
| `Ctrl+S`, click `Save`    | `DiffPreviewModal` of `.JCCS/.jccs.ini`, then write (section 9.2)  |
| `u`, click `Revert`       | Drop pending changes                                               |
| `e`                       | `ExplainModal` of the selected rule                                |
| `/`                       | Filter the tree by code, id or title                               |
| double-click a node       | Expand or collapse                                                 |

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

`sources/ui/widgets/splitter.py:Splitter` is a one-cell bar between two panes (Textual has no built-in splitter):

- `on_mouse_down` captures the mouse (`capture_mouse`), `on_mouse_move` sets the width (or height) of the first pane
  in cells, clamped to 20% to 80% of the container, `on_mouse_up` releases it.
- Double-click resets to the default ratio (50% in File, 40% in Rules).
- Keyboard: `Ctrl+Left` / `Ctrl+Right` (vertical split) and `Ctrl+Up` / `Ctrl+Down` (stacked) move it by 2 cells.
- The bar highlights on hover (`:hover` style) and shows the tooltip `drag to resize`.
- Sizes are kept for the session only (open question 2).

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

| Event                                            | Severity    | Text                                          |
|--------------------------------------------------|-------------|-----------------------------------------------|
| live run with new counted findings               | `warning`   | `3 new findings: C-L3 x2, C-F4`               |
| live run PASSED -> FAILED                        | `error`     | `Now FAILED: 12 findings`                     |
| live run FAILED -> PASSED                        | `information` | `PASSED`                                    |
| fixes written                                    | `information` | `3 fixes written to src/parse.c (journal 20261204T101204Z-a1b2c3)` |
| configuration saved                              | `information` | `.JCCS/.jccs.ini saved`                     |
| rollback done                                    | `information` | `Rolled back 2 files`                       |
| write failed                                     | `error`     | the error message, plus an `ErrorModal`       |

A toast is clickable: clicking a new-findings toast opens Findings with the new-since-last filter.

### 7.3 Command palette

`Ctrl+P` opens Textual's command palette with JCCS providers (fuzzy search):

| Entry                                      | Action                                         |
|--------------------------------------------|------------------------------------------------|
| `Go to: Overview / Findings / ...`         | switch screen                                  |
| `Open file: <path>`                        | File screen (every analysed file)              |
| `Explain: <code> <title>`                  | `ExplainModal` (entries of `explain --list`)   |
| `Filter: severity <level>`                 | Findings with that filter                      |
| `Filter: rule <code>`                      | Findings with that filter                      |
| `Show new since last run`                  | Findings with the toggle on                    |
| `Re-run check`                             | `r`                                            |
| `Toggle live mode`                         | `w`                                            |
| `Fix all safe fixes`                       | Overview `f`                                   |
| `Roll back last fix`                       | Fix journal, rollback of `latest`              |
| `Switch theme: <name>`                     | theme for this session                         |
| `Save theme as default`                    | writes `[ui] theme` to the global configuration (section 9.3) |
| `Open project: <path>`                     | registry entries                               |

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

| Action                       | Code path                                             | Confirmation                       |
|------------------------------|-------------------------------------------------------|------------------------------------|
| Rollback                     | `sources/fixers/journal.py:rollback`                  | `ConfirmModal` with the file list  |
| Remove a project             | history `--forget` code path (plan 13)                | `ConfirmModal` with row count      |
| Add a project                | registry insert of plan 13                            | none (no data lost)                |
| Save theme as default        | global configuration writer (plan 05), key `[ui] theme` | none; toast names the file       |
| Status file after each run   | `sources/insights/recorder.py` (plan 14 §5.1)         | none (same as `watch`)             |
| `.JCCS/` silent creation     | `ensure_project_directory`, through `check_project`   | none (same as `check`)             |

## 10. Packaging and start-up

- Optional extra in `pyproject.toml`: `[project.optional-dependencies] ui = ["textual==<x.y.z>"]`, pinned exactly like
  the runtime dependencies (`sources/constants.py:RUNTIME_DEPENDENCIES` style, constant `UI_DEPENDENCIES`). The
  version is chosen at implementation: the newest Textual release at least two weeks old that provides `App.run_test`,
  themes (`App.register_theme`), `App.suspend`, `App.copy_to_clipboard` and command palette providers.
- `run_ui` checks, in this order, and stops at the first failure:

| Order | Check                                         | Failure                                                   |
|-------|-----------------------------------------------|-----------------------------------------------------------|
| 1     | flags parse                                   | exit 2                                                    |
| 2     | stdin and stdout are TTYs                     | exit 2, `jccs ui needs a terminal`                        |
| 3     | `importlib.util.find_spec("textual")` found   | exit 4 with the install command                           |
| 4     | installed Textual version equals the pin      | warning on stderr, continues                              |
| 5     | project configuration valid (when a project)  | exit 3 with the loader message                            |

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

| Scenario                                                        | Budget          | How                                          |
|-----------------------------------------------------------------|-----------------|----------------------------------------------|
| `jccs ui` to first paint (Overview skeleton), warm Python       | <= 400 ms       | check runs after mount, in a worker          |
| Key press to repaint                                            | <= 50 ms        | no JCCS call in handlers                     |
| Findings filter keystroke to repaint, 10 000 rows               | <= 100 ms after the 150 ms debounce | filter in memory, `DataTable.add_rows` in one batch |
| Findings first fill, 10 000 rows                                | <= 300 ms       | rows built once per report, cached per filter |
| File screen open, 5 000-line file                               | <= 150 ms       | `SourceView` renders visible lines only      |
| Live re-check, one file changed, 300 files                      | engine time + 50 ms | cache on (plan 09: 0.44 s measured)      |
| Memory on top of the engine report                              | <= 100 MB       | rows hold references to diagnostics, no copies |

- `DataTable` renders only visible rows; the UI never builds widgets per diagnostic.
- Explanations are built on selection and cached per code for the session.
- Budgets are measured by the benchmark harness of plan 09 with a scripted pilot; they are targets, not CI gates, in
  2.2.0.

## 12. Flag interactions

| ID  | Rule                                                                           | Result                                           |
|-----|--------------------------------------------------------------------------------|--------------------------------------------------|
| U1  | stdin or stdout not a TTY                                                      | exit 2 ("jccs ui needs a terminal")              |
| U2  | `--ci` or any other `check` flag                                               | exit 2 (unknown flag)                            |
| U3  | `PATH` not an existing directory                                               | exit 2                                           |
| U4  | no `PATH`, no project found, no `-c`                                           | Projects screen                                  |
| U5  | `--screen projects` with a project                                             | Projects, with that project selected             |
| U6  | `--screen` other than `projects` and no project                                | exit 2 ("--screen <name> needs a project")       |
| U7  | `--watch` with no project                                                      | allowed: live mode starts when a project opens   |
| U8  | `--theme` unknown                                                              | exit 2 with the list of themes                   |
| U9  | `-c` without `PATH` and outside a project                                      | allowed: root is the current directory, as `check` |
| U10 | `--no-mouse` with `[ui] mouse = true`                                          | flag wins                                        |
| U11 | `--no-color` or `NO_COLOR`                                                     | monochrome, same layout                          |
| U12 | configuration invalid at start                                                 | exit 3                                           |
| U13 | configuration becomes invalid while running                                    | `ErrorModal`, last report kept, exit unchanged   |
| U14 | Textual missing                                                                | exit 4 with the install command                  |
| U15 | Ctrl+C                                                                         | quit, exit 0                                     |

## 13. Exit codes

| Code | When                                                    |
|------|---------------------------------------------------------|
| `0`  | quit (`q`, `Ctrl+Q`, `Ctrl+C`)                          |
| `1`  | internal error (log path printed)                       |
| `2`  | usage, no TTY                                           |
| `3`  | invalid configuration at start                          |
| `4`  | Textual missing                                         |

`ui` never exits with 84 or 130.

## 14. Tests

- New JarTest group `UI` (`tests/JT/UI/`, aggregator `tests/JT/JT_UI.py`, listed in `devs/docs/tests.md`). The
  aggregator imports the group only when `textual` is installed and prints `UI group skipped: textual not installed`
  otherwise; `make tests` installs the extra so CI always runs it.
- Each test is a JarTest function that runs an async scenario with `asyncio.run`:

```python
async def _open_findings() -> str:
    app = JccsApp(backend=FakeBackend(report=sample_report()), start_screen="findings")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("M")
        await pilot.pause()
        return screen_text(app)
```

- `FakeBackend` (`tests/JT/UI/helpers.py`) implements `Backend` with canned reports, a fake poller driven by the test,
  and a fake clock (plan 11); no engine run, no file write outside a temporary directory.
- Text snapshots: `screen_text(app)` renders the current screen without colour to plain lines; snapshots live in
  `tests/JT/UI/snapshots/<test>.txt` and are compared exactly. `JCCS_UPDATE_SNAPSHOTS=1` rewrites them; a rewritten
  snapshot is reviewed like code.
- Coverage: every screen at 80x24 and 160x50 (layout rules), every binding of section 5 (key and click with
  `pilot.click`), splitter drag (`pilot.mouse_down` / `hover` / `mouse_up`), live update keeping the selection,
  generation drop of a stale result, write lock ordering, every row of U1..U15 (through `run_main` for U1..U3, U6,
  U8, U12, U14 with `textual` hidden by a fake `find_spec`), and the writes of section 9 against a temporary project
  (journal created, configuration restored on invalid save).
- One end-to-end test runs `EngineBackend` on a small temporary project to catch drift between the UI and the engine.

## 15. Decisions

| ID      | Topic                | Decision                                                                                                                                                                               | Status   |
|---------|----------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------|
| `UI-01` | Toolkit              | Textual, optional extra `[ui]`, exact pin                                                                                                                                              | accepted |
| `UI-02` | Engine access        | In-process `check_project` through a `Backend` seam; never CLI output                                                                                                                  | accepted |
| `UI-03` | Flags                | `PATH`, `--screen`, `--watch`, `--theme`, `--no-mouse`, `-c` only; filters replace selection flags                                                                                     | accepted |
| `UI-04` | Threading            | Thread workers for every JCCS call; widgets updated in the event loop only                                                                                                             | accepted |
| `UI-05` | Cancellation         | Exclusive check workers, stale results dropped by generation; no engine cancellation hook                                                                                              | accepted |
| `UI-06` | History              | UI runs do not record history rows; they write the status file                                                                                                                         | accepted |
| `UI-07` | Writes               | Only CLI code paths, write lock, explicit action and confirmation                                                                                                                      | accepted |
| `UI-08` | Configuration writes | Rule-writing code moved from `subcommands/rule/handler.py` to `configs/editor.py` and `configs/rule_settings.py`, shared by `jccs rule` and the UI; diff preview; no merge on conflict | accepted |
| `UI-09` | Per-hunk fixes       | The `--interactive` selection entry point of plan 07                                                                                                                                   | accepted |
| `UI-10` | Splitter             | Custom widget, mouse capture, 20% to 80%, keyboard resize, session-only sizes                                                                                                          | accepted |
| `UI-11` | Themes               | `jccs-dark` default, light and high-contrast, Textual themes accepted, severity variables                                                                                              | accepted |
| `UI-12` | Accessibility        | No colour-only signal; `--no-mouse`; `NO_COLOR`; every mouse action has a key                                                                                                          | accepted |
| `UI-13` | Minimum size         | 80x24, responsive stacking below 120 columns                                                                                                                                           | accepted |
| `UI-14` | Start-up order       | flags, TTY, Textual presence, pin warning, configuration                                                                                                                               | accepted |
| `UI-15` | Tests                | `App.run_test` pilot inside JarTest functions, fake backend, plain-text snapshots                                                                                                      | accepted |
| `UI-16` | Editor               | `o` suspends the app and opens `$VISUAL` / `$EDITOR` at the line                                                                                                                       | accepted |
| `UI-17` | Addons in the UI     | Package level and `addon:<name>` tag in Rules, `language` filter in Findings, only with addons                                                                                         | accepted |

## 16. Invariants and limits

INVARIANT: only `sources/subcommands/ui/handler.py:run_ui` imports `sources.ui`, and nothing outside `sources/ui/`
           imports `textual` (import-time test, PERF-07).
INVARIANT: no JCCS call runs in the Textual event loop (`sources/ui/backend.py` is the only caller; JarTest asserts
           every backend call happens in a worker thread).
INVARIANT: the UI never applies a fix without an explicit user action and a confirmation, and every fix goes through
           the fix journal (`JT_UI_JCCS_Writes`).
INVARIANT: every configuration write is validated by reloading it, and the original file is restored on failure
           (`sources/configs/editor.py:edit_config_file`, `JT_UI_JCCS_Writes`).
INVARIANT: no information is shown by colour only (monochrome snapshots, `JT_UI_JCCS_Screens`).
INVARIANT: the verdict shown equals the exit code `jccs check` gives with the same configuration (same
           `check_project` call; end-to-end test).
LIMIT:     a cancelled check keeps a CPU core busy until it ends, because `check_project` cannot be interrupted.
LIMIT:     mouse support depends on the terminal; inside `tmux` it needs `set -g mouse on`.
LIMIT:     clipboard copy uses OSC 52, which some terminals disable.
TODO:      move the rule-writing operations out of `sources/subcommands/rule/handler.py` into
           `sources/configs/editor.py` and `sources/configs/rule_settings.py` before the Rules screen (UI-08).
TODO:      write the rationale of every built-in rule (none has one on 2026-12-04, plan 15 §11): tooltips, the
           detail line and the Explain modal fall back to the summary until then.
TODO:      add a cancellation callback to `CheckOptions` if cancelled runs prove costly on large projects (plan 09).

## 17. Open questions

1. Should pane sizes, the last screen and filters persist across sessions in the global configuration?
2. Is a right-click context menu (explain, copy location, disable rule for this file) worth a custom widget?
3. Should the Rules screen also write `[override:<glob>]` sections ("disable this rule for this file") from the File
   screen?
4. Should Projects show projects found on disk that are not in the registry (scan of a directory chosen by the user)?
