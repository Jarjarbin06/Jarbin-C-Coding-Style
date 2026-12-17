# 01: Shell and navigation

Code:    sources/ui/app.py, sources/ui/shell/, sources/ui/overlays/, sources/ui/modals/, sources/ui/console/,
         sources/ui/keymap.py, sources/ui/state.py, sources/ui/notices.py, sources/ui/clipboard.py
Plans:   17-terminal-ui.md, 00-coverage.md, 02-jobs-and-backend.md, 03-visual-design.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UIN-

The frame of every screen of `jccs ui`: layout of the shell, tabs and sub-tabs, keymap, mouse, focus, overlays
(run panel, jobs panel, command console, palette, help, notifications), modals, context menus and session state.

## 1. Purpose and scope

In scope: what is on screen around the content of a tab, how the user moves between areas with the keyboard and the
mouse, the standard modals and menus, and what the application remembers. Out of scope: the content of each tab
(plans 04 to 09), colours and widgets (plan 03), jobs (plan 02).

## 2. Layout of the shell

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- live -- 2 jobs ------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System             |
+------------------------------------------------------------------------------------------------------------+
| <sub-tabs of the tab, when it has some: History | Stats | Score>                                           |
|                                                                                                            |
|                                       content of the tab                                                   |
|                                                                                                            |
+------------------------------------------------------------------------------------------------------------+
| <notification line: last toast, 1 line, clickable>                                                        |
| r run  R options  : console  J jobs  E explain  ? help  q back                                             |
+------------------------------------------------------------------------------------------------------------+
```

| Part              | Content                                                                                                                                                                                                                                                                                                                                                                                 |
|-------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Header            | Product and version, project (`~`-relative), run number, time, duration, verdict and counted findings, `limits: rejected` when `[limits]` rejects, `live` in live mode, `addons off` (ui/10 E138), `restart needed` after an update, progress of a running check (`Checking 80/150 files (53%)`, click opens the jobs panel), number of running jobs, unread notifications, help button |
| Tab bar           | Nine tabs (UIC-04); the active tab is underlined and bold; a tab with an attention badge shows `•` (new findings, doctor errors, update available)                                                                                                                                                                                                                                      |
| Sub-tab bar       | Only in tabs with sub-tabs (Insights, Fixes, Project, System, Rules); keys `[` and `]` switch                                                                                                                                                                                                                                                                                           |
| Content           | The tab                                                                                                                                                                                                                                                                                                                                                                                 |
| Notification line | Text of the last toast for 10 s, then the oldest unread one; click opens the notifications drawer                                                                                                                                                                                                                                                                                       |
| Footer            | Key hints of the focused widget, then global ones; every hint is clickable                                                                                                                                                                                                                                                                                                              |

- The header is one line; on narrow terminals parts drop in this order: jobs, live, duration, time, run number,
  `addons off`, progress (`HEADER_DROP_ORDER`, UIN-01).
- Below 120 columns the tab bar uses short labels: `0 Prjs  1 Over  2 Find  3 Rule  4 Insg  5 Fixs  6 Live  7 Proj
  8 Syst`; the full name is in the tooltip (UIN-11).
- No project open: the header says `no project`, tabs 1 to 6 are disabled (dimmed, not focusable, tooltip
  `Open or create a project first`), the app starts on Projects (plan 17 U4).
- Tabs mount lazily (UIN-14): Projects, Overview and Live mount at start; the other panes mount the first time they
  are shown, and are prefetched one by one 1 s after start, each after 1 s without key or mouse input
  (`sources/ui/app.py:JccsApp.mount_pane`, `PREFETCH_DELAY`, `PREFETCH_QUIET`).

## 3. Keymap

### 3.1 Global keys

Valid on every screen unless a text field has focus (then only `Escape`, `Ctrl` combinations and `F` keys work):

| Key                          | Action                                                                                            | Key                | Action                                                                                                             |
|------------------------------|---------------------------------------------------------------------------------------------------|--------------------|--------------------------------------------------------------------------------------------------------------------|
| `0` ... `8`                  | Tab                                                                                               | `[`, `]`           | Previous, next sub-tab                                                                                             |
| `Ctrl+Tab`, `Ctrl+Shift+Tab` | Next, previous tab                                                                                | `Tab`, `Shift+Tab` | Next, previous focusable pane                                                                                      |
| `r`                          | Run the check with the current run settings                                                       | `R`                | Run panel (check options)                                                                                          |
| `w`                          | Toggle live mode                                                                                  | `:`                | Command console                                                                                                    |
| `J`                          | Jobs panel                                                                                        | `N`                | Notifications drawer                                                                                               |
| `E`                          | Explain viewer for the selected code, or a code prompt                                            | `Ctrl+P`           | Command palette                                                                                                    |
| `?`, `F1`                    | Help of the current screen                                                                        | `q`, `Escape`      | Close overlay, go back, or quit on a tab root                                                                      |
| `Ctrl+Q`                     | Quit (asks when a write job runs or changes are unsaved)                                          | `Ctrl+C`           | Copy the selection when there is one; in the console, cancel the running command (UIE-08); else quit like `Ctrl+Q` |
| `Ctrl+Z`                     | Suspend to the shell (`App.suspend`, resume with `fg`); undo in text editors is `Alt+Z` (plan 08) | `Ctrl+L`           | Redraw                                                                                                             |
| `Ctrl+R`                     | Reload the project (configuration, catalog, history)                                              | `F5`               | Same as `r`                                                                                                        |

### 3.2 List and table keys

| Key                                | Action                         | Key                     | Action               |
|------------------------------------|--------------------------------|-------------------------|----------------------|
| `j`, `k`, arrows                   | Move                           | `g`, `G`, `Home`, `End` | First, last          |
| `Ctrl+D`, `Ctrl+U`, `PgDn`, `PgUp` | Half or full page              | `Enter`                 | Open                 |
| `Space`                            | Toggle or mark                 | `/`                     | Search in the list   |
| `s`                                | Cycle sort column              | `S`                     | Reverse sort         |
| `m`                                | Mark row (multi-select)        | `Ctrl+A`                | Mark all shown rows  |
| `y`                                | Copy the main value of the row | `Y`                     | Copy the row as text |
| `.`, `Menu`, `Shift+F10`           | Context menu of the row        | `x`                     | Clear filters        |

- Keys of a screen never reuse a global key (UIN-02), except a binding marked `overrides_global`, which wins over the
  global key inside its overlay or sub-screen only: `R` and `F5` in the run panel, `E`, `q` and `N` in the Explain
  viewer, `N` in the File screen, `q` in the diff view, `Ctrl+C` in the console. Any other conflict is reported by
  the keymap test (`JT_UI_JCCS_Keymap`).
- `sources/ui/keymap.py` holds every binding as data (key, action, scope, description); the help screen, the footer
  and the palette are generated from it, so they never drift.

### 3.3 Custom key bindings

`[ui] keys` in the global configuration (plan 05) maps action names to keys (`[ui] keys = quit:ctrl+x, run:f6`). An
unknown action or an invalid key is a warning at start, and the default binding stays. Rebinding a global key to an
existing screen key is refused with a warning (UIN-03).

## 4. Mouse

| Gesture                               | Effect                                                                      |
|---------------------------------------|-----------------------------------------------------------------------------|
| Click a tab, sub-tab or footer hint   | Switch, or run the action                                                   |
| Click a row                           | Select; double-click opens (same as `Enter`)                                |
| Right-click a row, cell, tile or node | Context menu (section 7)                                                    |
| Middle-click a path or code           | Copy it                                                                     |
| Scroll wheel                          | Scroll the widget under the pointer; `Shift` scrolls horizontally           |
| Drag a splitter                       | Resize panes (plan 17 section 6.2)                                          |
| Drag over text in a read-only view    | Select text; release copies it (native clipboard tool, then OSC 52)         |
| Click outside a modal                 | Close it when it has no pending change                                      |
| Hover                                 | Tooltip after 500 ms: code titles, truncated text in full, disabled reasons |
| Click the header verdict              | Overview; click `live` toggles live mode; click jobs opens the jobs panel   |

With `--no-mouse` every action keeps its key (plan 17 UI-12); the context menu opens with `.`.

## 5. Focus

- Every screen has a default focus (named in its plan); switching tabs restores the last focus of that tab.
- Focus is always visible (plan 03 focus ring). `Tab` cycles panes in reading order; inside a form it cycles fields.
- Opening an overlay or modal traps focus inside it; closing returns focus to the widget that opened it (UIN-04).

## 6. Overlays

Overlays open over the current tab without leaving it, and close with `Escape` or their key again.

| Overlay              | Key      | Size                                             | Content                                                      | Plan  |
|----------------------|----------|--------------------------------------------------|--------------------------------------------------------------|-------|
| Run panel            | `R`      | right drawer, 60 columns (whole width below 100) | Every check option of a run (plan 04 section 3)              | 04    |
| Jobs panel           | `J`      | bottom drawer, 16 lines                          | Running and finished jobs, their logs, cancel, rerun         | 02    |
| Command console      | `:`      | bottom drawer, half height                       | `jccs` command line with completion, output of each command  | 01 §8 |
| Notifications drawer | `N`      | right drawer, 60 columns                         | Every toast of the session, newest first, with its action    | 01 §9 |
| Explain viewer       | `E`      | centred, 80% of the screen                       | Explanation of a code (plan 06)                              | 06    |
| Command palette      | `Ctrl+P` | top, Textual palette                             | Actions and destinations (section 10)                        | 01    |
| Help                 | `?`      | full screen                                      | Bindings of the current screen, then global ones; searchable | 01    |

At most one drawer per side; opening another on the same side replaces it.

## 7. Context menus

Right-click, `.` or `Shift+F10` opens a menu at the pointer or under the selection. Entries are generated from the
keymap actions valid for the target; disabled entries show why on hover. Common entries:

| Target         | Entries                                                                                                                                                                      |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Finding row    | Open file, Explain, Copy location, Copy message, Fix this (when safe), Disable this rule, Disable for this file (writes `[override:<path>]`), Filter by rule, Filter by file |
| Rule node      | Show, Explain, Enable, Disable, Edit arguments, Duplicate as custom, Export, Delete (custom), Reset                                                                          |
| File in a list | Open, Open in editor, Copy path, Check only this file, Exclude from checks                                                                                                   |
| History run    | Compare with current, Copy commit, Show findings (snapshot run only, plan 07 UII-07)                                                                                         |
| Job            | Show log, Cancel, Rerun, Copy command line                                                                                                                                   |
| Project        | Open, Open in a new tab of the terminal (prints the command), Forget history, Remove                                                                                         |

## 8. Command console

- `:` opens a one-line input prefixed `jccs `, with history (`Up`, `Down`, kept across sessions in
  `<global>/ui/console-history`, 200 entries), completion from the command specifications (`Tab`, same data as the
  shell completion, plan 02 of the root plans), and an output area above it.
- Enter parses the line with `sources/cli/parser.py:ArgumentParser(ROOT_COMMAND)` and runs it as a job
  (plan `02-jobs-and-backend.md` section 5): stdout and stderr are captured into the output area, ANSI colours kept,
  the exit code shown as a badge (`0`, `84`, `2`...).
- Commands that read stdin (`--stdin`, `--stdin-filelist`, confirmations) get an input field under the output; a
  command that asks a question (`history --forget`, `--clean-all`, `update`, `check -i`) shows the question and
  reads the answer there (UIN-05).
- `ui` is refused (`jccs ui cannot run inside jccs ui`). Every other command works, `test` included (UIC-01).
- After a command that writes (`check --fix`, `rule --set`, `init`, `--clean`, `update`...), the UI reloads the data
  it shows (plan 02 section 7).
- Output is kept per session (last 5 000 lines), searchable with `Ctrl+F`, copyable, savable with `Ctrl+S`.

## 9. Notifications

- Toasts (plan 17 section 7.2) are kept in the notifications drawer for the session with their time, severity, text
  and action; unread ones are counted in the header.
- A background job that ends while its screen is not shown gives a toast (`Self-test finished: 549 passed`,
  `Update 3.0.0 available`, `Doctor: 1 error`).
- `[ui] bell = true` rings the terminal bell on job failures and PASSED to FAILED (default false).
- Desktop notifications from the UI follow live mode settings (plan 05) only.

## 10. Command palette

The palette lists, with fuzzy search: every tab and sub-tab, every global action, every action of the current screen,
every command of the console (`Run: jccs doctor --offline`), every file of the project (`Open file:`), every rule and
code (`Rule:`, `Explain:`), every preset (`Init with preset:`), every project (`Open project:`), every theme
(`Theme:`), and the recent console lines. Entries show their key when they have one (UIN-06).

## 11. Modals

| Modal               | Use                                                                                                 | Buttons and keys                                                                                                                      |
|---------------------|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `ConfirmModal`      | Any destructive or installing action                                                                | Primary action named by its verb (`Delete 3 backups`), `Cancel`; `Enter` = cancel for destructive actions, primary otherwise (UIN-07) |
| `TypedConfirmModal` | Irreversible actions on many items (`--clean-backups all`, `history --forget --all`, `--clean-all`) | Type the project name or `all` to enable the button                                                                                   |
| `DiffPreviewModal`  | Any file write: fixes, configuration, rule files, init                                              | Per-hunk accept with `y`/`n`, `a` accept all, `Apply`, `Cancel`                                                                       |
| `ErrorModal`        | An error of a job or a write                                                                        | Message, hint, `Copy`, `Show log`, `Run doctor` when relevant                                                                         |
| `InputModal`        | One value (path, name, ref)                                                                         | Validation inline, `Enter` accepts                                                                                                    |
| `FilePickerModal`   | Choose a file or directory (exports, imports, `-c`, paths)                                          | Tree of the file system rooted at the project or `~`, path field, filter                                                              |
| `ChoiceModal`       | One choice among a few (format, shell, channel)                                                     | Arrow keys and `Enter`, or click                                                                                                      |
| `ProgressModal`     | A blocking job the user waits for (update, restore)                                                 | Progress, log tail, `Run in background`, `Cancel` when cancellable                                                                    |

Every modal states what will change in plain words; destructive confirmations name the files or rows affected.

## 12. Session state

- Kept for the session: last tab and sub-tab, focus, filters, sort, splitter sizes, run settings, console output.
- Kept across sessions, in `<global>/ui/state.json` (schema 1, best effort, ignored when invalid): last project,
  window of each tab, run settings per project, theme override, column widths (UIN-08; answers plan 17 open
  question 1 with yes for the listed items). The console history has its own file (section 8).
- `jccs ui --reset-state` is not added; deleting the file resets it (System > Info shows its path).

## 13. Quitting

- `q` on a tab root, `Ctrl+Q`, or `Ctrl+C` without a selection.
- Running write jobs: `Finishing a write...` then quit. Running read jobs (check, test, doctor): cancelled.
- Unsaved changes (rule editor, configuration editor): `ConfirmModal` `Discard 2 unsaved changes and quit?`.
- Live mode and its hook stop; the status file keeps the last finished run.

## 14. Decisions

| ID       | Topic          | Decision                                                                                                                                                                                                                | Status      |
|----------|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIN-01` | Header         | One line, parts dropped from the right when narrow                                                                                                                                                                      | implemented |
| `UIN-02` | Key conflicts  | Screen keys never reuse global keys, except `overrides_global` bindings of an overlay or sub-screen; keymap held as data and tested                                                                                     | implemented |
| `UIN-03` | Custom keys    | `[ui] keys` remaps actions; invalid entries warn and keep the default                                                                                                                                                   | implemented |
| `UIN-04` | Focus          | Overlays trap focus and return it to their opener                                                                                                                                                                       | implemented |
| `UIN-05` | Console        | `jccs` command lines only, in process, as jobs, with stdin and question support; `ui` refused                                                                                                                           | implemented |
| `UIN-06` | Palette        | Generated from the keymap and the command specifications; shows keys                                                                                                                                                    | partial     |
| `UIN-07` | Default button | `Enter` cancels destructive confirmations; typed confirmation for mass destruction                                                                                                                                      | implemented |
| `UIN-08` | Persistence    | `<global>/ui/state.json` for project, tabs, run settings, console history, widths                                                                                                                                       | partial     |
| `UIN-09` | Context menus  | Right-click, `.` and `Shift+F10`; entries from the keymap                                                                                                                                                               | partial     |
| `UIN-10` | Overlays       | Run panel, jobs panel, console, notifications, explain, palette, help; one drawer per side                                                                                                                              | implemented |
| `UIN-11` | Narrow tab bar | Four-letter tab labels below 120 columns                                                                                                                                                                                | implemented |
| `UIN-12` | Status line    | The status line of plan 17 section 4 is merged into the header; `P` for Projects is dropped (`0` only); the Explain key is `E` (global) instead of `e`; supersedes those parts of plan 17 sections 4 and 5              | implemented |
| `UIN-13` | `--screen`     | `jccs ui --screen` takes the tab names `projects`, `overview`, `findings`, `rules`, `insights`, `fixes`, `live`, `project`, `system`; `history` stays an alias of `insights` (supersedes the list of plan 17 section 2) | implemented |
| `UIN-14` | Lazy tabs      | Projects, Overview and Live mount at start; the other tabs mount on first show and are prefetched one by one after 1 s without input                                                                                    | implemented |

## 15. Invariants and limits

INVARIANT: every action reachable by mouse has a key, and every key action appears in the help and the palette
           (`JT_UI_JCCS_Keymap`).
INVARIANT: the console and the dedicated controls call the same backend functions (plan 00 UIC-06).
LIMIT:     `Ctrl+Tab` and some `F` keys are captured by some terminals; every tab also has its digit key.
LIMIT:     a copy goes to the native clipboard tool of `sources/ui/clipboard.py`, then OSC 52; without a native tool it
           depends on the terminal (plan 17).
TODO:      palette entries generated from the command specifications (`Run: jccs <command>` today comes only from the
           recent console lines) and the `Init with preset:` entries (UIN-06).
TODO:      column widths in `state.json`: only the hidden Findings columns are kept (`findings_hidden_columns`)
           (UIN-08).
TODO:      right-click menus on every row, cell, tile and node (today the rule tree, the History runs and the Live run
           log), middle-click copy, and entries generated from the keymap (each pane builds its own) (UIN-09).
TODO:      tooltips on code cells and truncated text (section 4): tables have no cell tooltip.

## 16. Open questions

1. Should the console offer a `!` prefix to run arbitrary shell commands? Proposed: no (security, scope).
2. Should two projects be open at once (project tabs)? Proposed: no in 2.2.0; switching is fast with `0`.
