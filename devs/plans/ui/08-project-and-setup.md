# 08: Project and setup

Code:    sources/ui/tabs/projects/, sources/ui/tabs/project/, sources/ui/backend/project.py,
         sources/ui/backend/addons.py, sources/ui/widgets/ini_editor.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 03-visual-design.md,
         05-configuration-system.md, 13-insights.md, 16-project-setup.md, 18-addon-system.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UIP-

The Projects tab and the Project tab of `jccs ui`: the registry of projects, opening and creating a project, the
editor of every key of `.jccs.ini` and of the global `config.ini`, the `init` wizard, presets, cleaning and backups,
paths, and the place of addons.

## 1. Purpose and scope

In scope: tab `0` Projects, and tab `7` Project with its sub-tabs Configuration, Init, Presets, Maintenance, Paths
and Addons (3.0.0). Together they give a control to `init` and every one of its flags, `init --list-presets`, the
global flags `--paths`, `--clean`, `--clean-all`, `--restore`, `--clean-backups`, `-c` and `--no-addons`, and every
section and key of the project and global configuration files (plan `00-coverage.md` sections 4.1 and 4.7).

Out of scope: the content of the configuration keys (plan 05), what `init` writes (plan 16), the Rules catalogue and
rule editor (plan `06-rules-and-explain.md`), history charts and `history --forget` of one project from Insights
(plan `07-insights.md`), the look of widgets (plan `03-visual-design.md`; widget names here are indicative).

Every screen of this plan follows the shell of plan `01-shell-and-navigation.md` and runs its work as jobs of plan
`02-jobs-and-backend.md`. Screen keys never reuse a global key (UIN-02).

## 2. Projects tab

### 2.1 Sources

The list merges two sources (UIP-01):

| Source                                        | Holds                                                  | Written by                      |
|-----------------------------------------------|--------------------------------------------------------|---------------------------------|
| `history.sqlite` `projects` table             | Projects with at least one recorded run (plan 13 §3.1) | `check` recording a run         |
| `recent_projects` of `<global>/ui/state.json` | Projects opened in the UI, newest first, at most 50    | the UI when a project is opened |

- A row is keyed by the resolved root. A root present in both sources is one row with the data of the store.
- The store is read with `sources/insights/store.py:HistoryStore` in a `read` job, as `history --projects --json`
  does (plan 13 §9.3); the UI never inserts into it (UI-06 stands: UI runs record nothing).
- Plan 17 section 9.3 lists `Add a project` as a registry insert. The `projects` table has `last_run NOT NULL` and
  no command inserts a project without a run, so `Add` writes the recent list of `state.json` instead (UIP-01
  supersedes that row of plan 17 section 9.3).

### 2.2 Layout

```text
+- jccs 2.2.0 -- no project ------------------------------------------------------------------------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Projects  12 (2 missing, 3 never checked)                    filter: ________   [ ] missing only   [x] recent        |
+----------------------------------------------------------------------------------------------------------------------+
| Path                              Name        Last run          Result  Counted  Score  Runs  Trend       Source     |
|>~/epitech/my_ls                   my_ls       2026-12-09 10:12  FAILED       12  87 B     41  ▂▃▃▅▆▇      store      |
| ~/epitech/minishell               minishell   2026-12-01 18:40  PASSED        0  100 A   214  ▇▇▇▇▇▇      store      |
| ~/epitech/corewar                 corewar     -                 -             -  -         0  -           recent     |
| ~/old/my_printf          missing  my_printf   2026-10-02 09:03  FAILED       58  41 F     33  ▁▁▂▂        store      |
| ...                                                                                                                  |
+----------------------------------------------------------------------------------------------------------------------+
| ~/epitech/my_ls  -  .JCCS/ present, preset epitech, git hook installed, 41 runs since 2026-11-02                     |
+----------------------------------------------------------------------------------------------------------------------+
| Enter open  a open directory  n new project  d forget  D forget all  i set up  / filter  ? help                      |
+----------------------------------------------------------------------------------------------------------------------+
```

| Column   | Content                                                                                       |
|----------|-----------------------------------------------------------------------------------------------|
| Path     | Root, `~`-relative, then `missing` when the directory does not exist                          |
| Name     | Last path component (`projects.name`)                                                         |
| Last run | `projects.last_run`, local time; `-` for a project of the recent list only                    |
| Result   | `PASSED` or `FAILED` of the last `full` run, `-` without one (plan 13 §9.3)                   |
| Counted  | Counted findings of that run                                                                  |
| Score    | Score and grade of that run                                                                   |
| Runs     | Number of recorded runs                                                                       |
| Trend    | Counted findings of the last 12 full runs as block characters (ASCII when the encoding needs) |
| Source   | `store`, `recent` or `store+recent`                                                           |

- Sort: last run first (recent-only rows by last opening time), as `history --projects`. Click a header or `s`, `S`.
- The detail line under the table describes the selected root from the disk: `.JCCS/` present or not, the preset of
  the `# Preset:` header line, the hook state, the number of runs. It is read when the row is selected, never for
  the whole list.
- Narrow terminals drop columns in this order: Source, Trend, Runs, Name, Counted (plan 17 section 6.1).
- Default focus: the table, on the open project or the first row.

### 2.3 Actions

| Key, gesture          | Action                                                                                                                                                                                        | Job           |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| `Enter`, double-click | Open the project (section 2.5); goes to Overview                                                                                                                                              | -             |
| `a`                   | Open a directory: `FilePickerModal` in directory mode, then section 2.5                                                                                                                       | -             |
| `n`                   | New project: directory picker, then the Init wizard on that directory (section 5)                                                                                                             | -             |
| `i`                   | Set up the selected project: Init wizard on its root                                                                                                                                          | -             |
| `d`                   | Store row: forget its history (`history --forget -r <root> -y`) after `ConfirmModal` with the run count; recent-only row: remove it from the recent list (no confirmation, toast with `Undo`) | `maintenance` |
| `D`                   | Forget every project (`history --forget --all -y`) after `TypedConfirmModal` (`all`)                                                                                                          | `maintenance` |
| `/`                   | Filter by path or name (substring)                                                                                                                                                            | -             |
| `.`, right-click      | Context menu: Open, Set up, Copy path, Open in `$EDITOR` (`.JCCS/.jccs.ini`), Forget history, Remove from recent                                                                              | -             |

- Forgetting never touches the project directory, only the store and the snapshot (plan 13 §9.4). The confirmation
  names the root and the number of runs: `Forget 214 runs of ~/epitech/minishell? The project files are not
  touched.`
- `D` names the totals: `Forget 7 projects (512 runs)? Type all to confirm.`
- Forgetting the open project keeps it open; its Insights tabs then show their empty states.

### 2.4 Missing projects

A root that no longer exists is shown with `missing` (dimmed row, word always written, plan 17 UI-12).

- `Enter` on a missing row opens `ChoiceModal`: `Locate...` (directory picker; the chosen directory is opened as a
  new project, since a moved root gets a new id, plan 13 §2.2), `Forget its history` (as `d`), `Cancel`.
- `[ ] missing only` filters the missing rows, so that they can be forgotten one by one; `D` forgets everything.
- A root that becomes missing while open (removed from disk) shows `ErrorModal` `The project directory was removed`
  and the app returns to Projects.

### 2.5 Opening a directory

Opening runs `find_project_root` on the directory (plan 05 §5). The UI then decides with this table (UIP-02):

| Directory                                            | Root used     | What happens                                                                                                         |
|------------------------------------------------------|---------------|----------------------------------------------------------------------------------------------------------------------|
| holds `.JCCS/`                                       | the directory | Open; a check runs (plan 17)                                                                                         |
| holds `.git`, no `.JCCS/`                            | the directory | Open in the `not set up` state (below); no check runs                                                                |
| inside a project (a parent holds `.JCCS/` or `.git`) | asked         | `ChoiceModal`: `Open the project at <parent>` (default) or `Set up a nested project here` (Init wizard, warning I15) |
| neither, no parent project                           | the directory | Open in the `not set up` state                                                                                       |
| not a directory, unreadable                          | -             | `ErrorModal` with the system error; nothing opens                                                                    |

`not set up` state: tabs 1 to 6 are enabled, Overview shows a banner instead of the tiles:

```text
+- Not set up -------------------------------------------------------------------------------------+
| ~/epitech/corewar has no .JCCS directory.                                                        |
| [ Set up with a preset ]  opens Project > Init (jccs init)                                       |
| [ Check with the defaults ]  creates .JCCS with the built-in defaults, as jccs check does        |
+--------------------------------------------------------------------------------------------------+
```

- The first check of a `not set up` project starts only on an explicit `Check with the defaults`, `r` or live mode;
  then `check_project` creates `.JCCS/` as `check` does (SETUP-02). Plan 17 section 5.1 lets the first check create
  `.JCCS/` silently on open; UIP-02 supersedes that bullet, so that browsing a directory never writes into it.
- `jccs ui PATH` follows the same table; `-c` given at start skips it (U9: root is the directory, the file is `-c`).
- The opened root is pushed to the top of the recent list; the last project is restored at the next start (UIN-08).

### 2.6 New project

`n` asks for a directory with `FilePickerModal`, then opens the Init wizard (section 5) on it. The directory MUST
exist: the UI never creates directories outside the actions of `init` (UIP-03, open question 1). A directory that
is already set up opens the wizard in its `already set up` state (section 5.2).

### 2.7 States

| State                                                    | Display                                                                                                        |
|----------------------------------------------------------|----------------------------------------------------------------------------------------------------------------|
| No store, empty recent list                              | `No project yet. a opens a directory, n creates a project.` with both buttons                                  |
| No global directory (`HOME` unset, no `JCCS_GLOBAL_DIR`) | Recent list kept for the session only; banner `No global directory: history and the recent list are not saved` |
| `JCCS_GLOBAL_DIR` relative                               | Banner with the message of plan 13 §2.1; store rows absent                                                     |
| Store unreadable, corrupt, or newer schema               | Recent rows only; banner with the store error and `Run doctor` (System > Doctor, group `global`)               |
| Store locked by a running `check`                        | Read retried 3 times over 1 s, then the banner `History store busy` with `Retry`                               |
| Read job running                                         | Table skeleton with a spinner; recent rows shown first                                                         |

### 2.8 Narrow layout

```text
+- jccs 2.2.0 -- no project --------------------------------------------- [?] -+
| 0 Projects 1 Overview 2 Findings 3 Rules 4 Insights 5 Fixes 6 Live 7 Pro..   |
+------------------------------------------------------------------------------+
| Projects  12 (2 missing)                         filter: ______  [x] recent  |
+------------------------------------------------------------------------------+
| Path                     Last run          Result  Score  Runs               |
|>~/epitech/my_ls          2026-12-09 10:12  FAILED  87 B     41               |
| ~/epitech/minishell      2026-12-01 18:40  PASSED  100 A   214               |
| ~/epitech/corewar        -                 -       -         0               |
| ~/old/my_printf missing  2026-10-02 09:03  FAILED  41 F     33               |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| ~/epitech/my_ls - .JCCS/ present, preset epitech, git hook                   |
+------------------------------------------------------------------------------+
| Enter open  a open dir  n new  d forget  i set up  ? help                    |
+------------------------------------------------------------------------------+
```

## 3. Project tab

### 3.1 Sub-tabs

| Sub-tab       | Content                                                           | Without an open project                  |
|---------------|-------------------------------------------------------------------|------------------------------------------|
| Configuration | Editor of the project file (or `-c` file) and of `config.ini`     | Global file only                         |
| Init          | The `init` wizard                                                 | Asks for a directory first               |
| Presets       | Built-in, global and addon presets; global preset editor          | Same                                     |
| Maintenance   | `--clean`, `--clean-all`, backups, `--restore`, `--clean-backups` | Backups only; clean and restore disabled |
| Paths         | `--paths` and the global locations                                | Global locations only                    |
| Addons        | 3.0.0 only (section 9)                                            | Installed addons only                    |

- `[` and `]` switch sub-tabs (plan 01). The sub-tab bar shows `•` on Configuration while it holds unsaved changes.
- Tab `7` is enabled with or without a project (plan 01 section 2 disables only tabs 1 to 6).

### 3.2 Context line

Every sub-tab shows one line under the sub-tab bar:

```text
project ~/epitech/my_ls   config .JCCS/.jccs.ini (schema 2)   global ~/.JCCS-global/config.ini   preset epitech
```

With `-c`, the config part reads `config ~/ci/jccs.ini (-c, project file not read)`. An invalid file shows
`(invalid: line 12)` after its name; clicking it opens Configuration at that line.

## 4. Configuration

### 4.1 Files

| File                     | When edited                                             | Allowed content                             |
|--------------------------|---------------------------------------------------------|---------------------------------------------|
| `<root>/.JCCS/.jccs.ini` | Default, when no `-c` is active                         | Every section of plan 05 §4                 |
| The file of `-c`         | When the session uses `-c` (start flag or section 4.11) | Same; relative paths start at its directory |
| `<global>/config.ini`    | File selector `Global` (`f` cycles Project and Global)  | `GLOBAL_SECTIONS` only (plan 05 §12.2)      |

`.JCCS/` absent: the project editor shows `No configuration file. Set up the project (Init) or save to create it
with these values.`; saving then creates the file with `render_config_template` plus the edits (same bytes as
`check` would write, then the edits), through the write path of section 4.9.

### 4.2 Draft model

Edits are pending until saved. `sources/ui/backend/project.py:ConfigDraft` holds, per file path (UIP-04):

| Field       | Content                                                                                |
|-------------|----------------------------------------------------------------------------------------|
| `path`      | The file                                                                               |
| `scope`     | Project file, `-c` file or global file                                                 |
| `base_text` | Text read when the draft started, None when the file was absent                        |
| `base_hash` | SHA-256 of `base_text` (external change detection, section 4.10)                       |
| `text`      | Current text; every structured edit goes through `sources/configs/editor.py:IniEditor` |
| `changes`   | Ordered list of (description, text before), for the count, undo and redo               |
| `problems`  | Result of the last validation (section 4.6)                                            |

- One draft per file for the whole session (`ConfigurationView.drafts`), shared by Configuration, Project > Addons
  and the `Ruleset` action of Rules, which record their changes with `ConfigurationView.propose_change`; one save
  writes them all. This extends UI-08 (one pending change set per file instead of one per screen).
- The rule settings edited in Rules stay in the change set of the Rules tab (plan 06 UIR-02) and are written by its
  own save; they do not appear in Configuration before they are saved (TODO of section 12).
- `Alt+Z` undoes the last change of the draft and `Alt+Shift+Z` redoes it, while the editor has focus; the `Ctrl+Z`
  binding of Textual's `TextArea` is moved there, since `Ctrl+Z` is the global suspend key (plan 01 section 3.1).
- Structured edits change only their lines (`IniEditor`, plan 05 §3.2): comments, blank lines and order are kept
  byte for byte. A new key is inserted after the last key of its section; a new section is placed where
  `render_config_template` would put it (fixed sections in `FIXED_SECTIONS` order, `[rule:<id>]` after the rule
  introduction, `[override:<glob>]` after the last override, since their order matters).

### 4.3 Structured editor

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Configuration*  Init  Presets  Maintenance  Paths                                                                    |
| project ~/epitech/my_ls   config .JCCS/.jccs.ini (schema 2)   global ~/.JCCS-global/config.ini   preset epitech      |
+--------------------------+-------------------------------------------------------------------------------------------+
| File: (o) Project ( ) Global   [ Raw ]  [ -c file... ]                       2 unsaved changes  [ Diff ]  [ Save ]   |
+--------------------------+-------------------------------------------------------------------------------------------+
| Sections                 | [jccs]  General settings                                                                  |
| > [jccs]            *    |   Key                 Value                       Default        Origin                   |
|   [paths]                |   version             2  [Upgrade to 3: 3.0.0]    2              project :7               |
|   [rules]                |   min_jccs_version    ____________                not set        default                  |
|   [limits]   Epitech TA  |   include             (empty list)  [Edit list]   empty          default                  |
|   [watch]                |   exclude             vendor/, build/  [Edit]     empty          project :14              |
|   [history]              |  *fail_on             [ major      v ]            minor          project :21              |
|   [rule:C-F4]            |   max_errors          [ 5        ]                0              project :24              |
|   [rule:C-G9]            |   strict_heuristics   [x]                         false          project :27              |
|   [override:tests/**]    |   max_file_size       [ 1048576  ] bytes          1048576        default                  |
|   [override:vendor/**]   |   use_gitignore       [x]                         true           default                  |
|                          |   cache               [x]                         true           default                  |
| [+ Rule section]         |   cache_dir           [ .JCCS/cache ]             .JCCS/cache    default                  |
| [+ Override]             |   group_by            [ file       v ]            file           default                  |
| [+ Limits]               |  *explain             [x]                         false          project :40              |
|                          |   history             [x]                         true           global :3                |
|                          |                                                                                           |
|                          | fail_on: severity from which findings fail the run. One of: info, minor, major, fatal.    |
+--------------------------+-------------------------------------------------------------------------------------------+
| Problems: none                                                   File valid. Binding checked 0.2 s ago.              |
+----------------------------------------------------------------------------------------------------------------------+
| ctrl+s save  u revert  t raw  v diff  f project/global  c -c file  alt+z undo  ? help                                |
+----------------------------------------------------------------------------------------------------------------------+
```

- Left: the sections of the file, in file order, then the fixed sections absent from the file (dimmed, `not in
  the file`, created on first edit). `*` marks a section with pending changes.
- Right: the fields of the selected section. The description line under the fields is the generic comment of the
  key from `sources/constants.py` (the text `render_config_template` writes), so the editor and the template never
  drift.
- Default focus: the section list. `Enter` moves to the fields; `Escape` back to the list.

### 4.4 Sections and fields

Fields are generated from the `ArgumentSpec` tuples of `sources/constants.py` (`FIXED_SECTIONS`, `JCCS_KEYS`,
`PATHS_KEYS`, `RULES_KEYS`, `RULE_SETTING_KEYS`, `CHECK_SETTING_KEYS`, `OVERRIDE_KEYS`, `LIMITS_KEYS`, `WATCH_KEYS`,
`HISTORY_KEYS`), never written by hand (UIP-05). A key added to a spec appears in the editor without UI code.

| Section                                                     | Keys and widgets                                                                                                                                                                                                                                                                                                                                   | Section actions                                                      |
|-------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| `[jccs]`                                                    | `version` (read-only, Upgrade button), `min_jccs_version` (version input), `include`, `exclude` (glob lists), `max_file_size` (int >= 1, bytes), `use_gitignore`, `strict_heuristics`, `cache`, `explain`, `history` (switches), `fail_on` (select), `max_errors` (int >= 0), `cache_dir` (path relative to the root, picker), `group_by` (select) | -                                                                    |
| `[paths]`                                                   | `rules_dir` (path relative to the file's directory, picker, `exists` / `will be created` note)                                                                                                                                                                                                                                                     | -                                                                    |
| `[rules]`                                                   | `enable`, `disable` (selector lists, completion from the catalogue: `*`, categories, rule ids, codes, `code:check`)                                                                                                                                                                                                                                | `Open in Rules`                                                      |
| `[rule:<id>]`                                               | `enabled` (switch), `severity` (select), `include`, `exclude` (glob lists), every argument of the rule (widget of its `ArgumentSpec` type, default from the rule), every check (`check.<id>.enabled` switch, `check.<id>.severity` select)                                                                                                         | `Open in Rules`, `Remove section`                                    |
| `[override:<glob>]`                                         | `enable`, `disable` (selector lists); the glob itself (renamed in place)                                                                                                                                                                                                                                                                           | `Move up`, `Move down` (`Alt+Up`, `Alt+Down`), `Remove`, `Test glob` |
| `[limits]`                                                  | `name` (text), `fatal`, `major`, `minor`, `info` (int >= 0 or not set)                                                                                                                                                                                                                                                                             | `Epitech TA values` (fills `Epitech TA`, 0, 0, 3)                    |
| `[watch]`                                                   | `interval` (0.1 to 10 s), `debounce` (0 to 5 s), `notify` (switch), `notify_on` (select), `clear` (switch)                                                                                                                                                                                                                                         | -                                                                    |
| `[history]`                                                 | `limit` (10 to 100000)                                                                                                                                                                                                                                                                                                                             | -                                                                    |
| `[jccs] languages`, `[addons]`, `[addon:<name>]`, `[files]` | 3.0.0, section 9                                                                                                                                                                                                                                                                                                                                   | -                                                                    |

- `+ Rule section` asks for a rule with the catalogue picker of plan 06 and creates `[rule:<id>]` with no key; a rule
  that already has a section selects it (two sections for one rule are refused by the loader).
- `+ Override` asks for a glob (`InputModal`, syntax of `docs/reference/configuration-file.md`) and appends the
  section last, because the last matching override wins (plan 05 §4.5). The section list shows the order number.
- `Test glob` lists the project files the glob matches, from the last discovery of the open project (no new walk);
  `0 files match` is a warning, not an error.
- Glob lists are edited in a list widget: one glob per row, add, remove, reorder, each row validated. Written as one
  item per indented line when there is more than one item (plan 05 §3.1).
- Selector lists complete from the loaded catalogue and refuse a selector that matches nothing (same check as the
  loader); custom and preview rules are offered with their tag.

### 4.5 Field states and origin

| State   | Shown value                  | Origin column                                                         | How to reach it                                    |
|---------|------------------------------|-----------------------------------------------------------------------|----------------------------------------------------|
| Set     | The value                    | `project :<line>` or `-c :<line>`                                     | Edit the field                                     |
| Not set | The effective value, dimmed  | `default`, or `global :<line>` when the global file sets a global key | `Unset` in the field menu (writes `key =`, CFG-10) |
| Pending | The new value, marked `*`    | `pending`                                                             | Any edit before save                               |
| Invalid | The typed text, error border | `invalid` and the message under it                                    | A value the converter refuses                      |

- Line numbers come from the `IniEditor` of the draft, not from configparser (plan 05 LIMIT on line numbers).
- `Unset` is offered instead of deleting the line, so the comment and the `key =` line of the template stay.
- Global keys show `global` origin only for keys allowed in the global file; verdict keys never show it (CFG-14).
- A file rendered from a preset shows `preset <name>` in the context line (from its `# Preset:` header); per-key
  preset origin is not known once rendered (plan 05 CFG-07).

### 4.6 Validation

Three levels, all through the code of the loader (UIP-06):

1. Field: the converter of the `ArgumentSpec` (type, range, enum), on each keystroke; the field shows the message.
2. File: 300 ms after the last change, a `read` job renders the draft text and loads it with
   `sources/configs/project.py:load_config_text` (phases 1 to 4 of plan 05 §7) with the path of the file, so
   messages cite `<path>:<line>:` as the command line does.
3. Binding: the same job binds the loaded configuration with `sources/engine/plan.py:build_plan` (unknown rule,
   selector, argument or check, no active rule left), as `init` does (SETUP-36). No analysis runs.

- The Problems strip lists every problem of the last validation with `Go to`; `Save` is disabled while one exists.
- The loader stops at its first problem (plan 05 LIMIT); the strip says `First problem only: fix it to see the
  next.` when the loader reported one.
- A stale validation result (older draft generation) is dropped, as check results are (UI-05).

### 4.7 Schema version

| File `version`                 | Behaviour                                                                                      |
|--------------------------------|------------------------------------------------------------------------------------------------|
| `1`                            | `[limits]` and `[watch]` show `needs schema 2` with `Upgrade to 2`; their fields are read-only |
| `2` (`PROJECT_CONFIG_VERSION`) | Every 2.2.0 section editable                                                                   |
| `3` (3.0.0)                    | Schema 3 keys and sections editable (section 9)                                                |
| Higher than known              | File invalid (phase 3); editor opens in raw mode with the loader message                       |

- `Upgrade to <n>` is a pending change of `[jccs] version` (shown in the diff) with the note `JCCS older than 2.2.0
  refuses a schema 2 file` (plan 05 LIMIT; `3.0.0` for schema 3). Downgrading is not offered.
- Adding a key of a newer schema (filling `[limits]` in a version 1 file) offers the upgrade inline instead of
  failing the validation.

### 4.8 Raw mode

`t` switches between structured and raw mode for the current file (UIP-07).

- Raw mode is a `TextArea` with the INI highlighter of `sources/ui/widgets/ini_editor.py` (section headers, keys,
  values, comments, continuation lines, and the line of the current problem), line numbers and soft-wrap off.
- The same validation as section 4.6 runs on the text; the problem line is marked in the gutter and its message is
  shown under the editor.
- Raw edits replace the draft text as a whole (one change in `changes`). Switching back to structured mode re-parses
  the text; a syntax error (phase 1) keeps raw mode with `Fix the syntax error to use the structured editor`.
- Raw mode is the only mode for a file the structured editor cannot represent (higher schema, syntax error, unknown
  section) and for keys that `IniEditor` does not edit (interpolation `%%` is shown as written).

### 4.9 Diff, save, revert

- `v` or `Diff`: `DiffPreviewModal` of the whole file (base text against draft text). Configuration changes are
  accepted as a whole: no per-hunk acceptance, because a partial set can be invalid (UIP-08; plan 01 section 11
  keeps per-hunk acceptance for fixes).
- `Ctrl+S` or `Save`: validation must be clean; then the diff modal; `Apply` runs a `config-write` job:
  `sources/configs/editor.py:edit_config_file(path, change)` (UI-08) writes atomically, reloads, and restores the
  original text on any error. Before writing, the job compares the SHA-256 of the file on disk with `base_hash`
  (section 4.10).
- After the write: the draft restarts from the written text, configuration and catalogue reload, a check runs
  (UIJ-05); toast `.JCCS/.jccs.ini saved (2 changes)`.
- `u` or `Revert`: `ConfirmModal` `Discard 2 unsaved changes?` (Enter cancels, UIN-07), then the draft restarts
  from the disk text.
- Leaving the Project tab keeps the draft (it is per session, not per screen); quitting asks (plan 01 section 13).

### 4.10 External changes

The file is compared with `base_hash` when the sub-tab gains focus, every 2 s while it is shown, before each save,
and when live mode reports a configuration change (UIP-09).

| Disk state              | Draft empty                                                         | Draft with changes                                                                                                                                                                                           |
|-------------------------|---------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Changed                 | Reload silently; toast `Reloaded .JCCS/.jccs.ini (changed on disk)` | Banner `Changed on disk since you started editing` with `Compare` (diff disk against base), `Reload and discard` (`ConfirmModal`), `Keep editing`; save refused until reload (no merge, plan 17 section 9.2) |
| Deleted                 | Editor shows the absent state (section 4.1)                         | Banner `Deleted on disk`; `Save` recreates the file after `ConfirmModal`                                                                                                                                     |
| Unreadable (permission) | Raw view of nothing; `ErrorModal` with the system error             | Same banner; save refused                                                                                                                                                                                    |

### 4.11 Another configuration file (`-c`)

- `c` or `-c file...`: `FilePickerModal` (file or directory). The value goes through
  `sources/configs/project.py:resolve_config_argument` (a directory means `<dir>/.jccs.ini` or
  `<dir>/.JCCS/.jccs.ini`); a path without a file is refused with the message of the command line.
- The choice applies to the session like `jccs ui -c` (UIP-10): checks use it (`CheckOptions.config_file`), the
  editor edits it, the context line says `project file not read`. It is kept in the run settings of the project in
  `state.json` (UIN-08). `Use the project file` returns to discovery.
- A draft of the previous file stays in the session; switching back shows it.

### 4.12 Global configuration

`f` switches the editor to `<global>/config.ini` (UIP-11).

| Section     | Keys (as plan 05 §12.2 and the UI plans)                                 | Built          |
|-------------|--------------------------------------------------------------------------|----------------|
| `[jccs]`    | `history`; `group_by`, `explain` when their global layer exists (CFG-12) | `history` only |
| `[watch]`   | `interval`, `debounce`, `notify`, `notify_on`, `clear`                   | yes            |
| `[history]` | `limit`                                                                  | yes            |
| `[ui]`      | `theme`, `mouse` (plan 17), `keys`, `bell` (plan 01 sections 3.3 and 9)  | with `jccs ui` |
| `[prompt]`  | `symbols`                                                                | with CFG-17    |
| `[addons]`  | `disable` (3.0.0)                                                        | 3.0.0          |

- The editor offers exactly the keys of `sources/constants.py:GLOBAL_SECTIONS` of the running version; the table
  above is what that constant holds once every row is built.
- A verdict key typed in raw mode is a problem `Project-only key: fail_on changes the verdict and is read from the
  project file only (CFG-14)`, with `Move to the project file` (a pending change of both drafts).
- Each field says `applies to every project on this machine unless the project file sets the key`.
- Missing file: the editor starts empty with `No config.ini: built-in defaults`; the first save creates the global
  directory (`0700`) and the file (`0600`), as plan 13 §2.3 creates its files.
- No global directory (`HOME` unset and no `JCCS_GLOBAL_DIR`): the Global choice is disabled with that reason.
- Invalid file: banner `Ignored by every command: <reason>` (plan 05 §7) and raw mode at the problem line.
- Validation: the global reader (`load_global_config`) on the draft text, written to a temporary file
  (`ProjectBackend.validate`); a text entry point next to `load_config_text` is a TODO (UIJ-07, section 12).
- Plan 05 §12.1 says JCCS never writes `config.ini`. The UI writes it only when the user saves this editor or uses
  `Save theme as default` (plan 17 section 9.3) or `Save symbols as default` (plan `09-system.md`): a user edit
  through a tool, never a write JCCS decides on its own (UIP-11). Plan 05 needs the same wording (open question 2).

### 4.13 States

| State                                                | Display                                                                                                             |
|------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| Invalid project file at start                        | `jccs ui` exits 3 before the app starts (U12)                                                                       |
| File becomes invalid while open (edited outside)     | Banner with the loader message; last good configuration still used for checks (U13); editor in raw mode at the line |
| Read-only file or directory                          | Editor read-only, banner `Read-only: <path> (permission denied)`; `Save` disabled                                   |
| Write fails (disk full, permission)                  | `ErrorModal` with the system error; the file is restored by `edit_config_file`; draft kept                          |
| A write job of another kind is running               | `Save` queued (write group, plan 02 section 4); button shows `Waiting for <job>`                                    |
| Configuration of the CLI changed it at the same time | Section 4.10                                                                                                        |

## 5. Init

### 5.1 Principle

The Init sub-tab is a multi-step form for `jccs init`. It never lets the command ask: it collects every answer,
then runs the building blocks of `sources/setup/project_init.py` (`plan_answers`, `apply_init`) with every flag
explicit and `-y` (UIJ-06, UIP-12). The equivalent command line is shown at the bottom of every step and is
copyable (`y` on it), so that the same set-up can be repeated in a terminal:

```text
jccs init -r ~/epitech/corewar --preset epitech --hooks git --completion --gitignore -y
```

The planning logic of `jccs init` (state of the configuration, parent project, hook state, completion and prompt
steps) is reachable without the wizard and without the flags object (UIJ-07): `inspect_init(root, services) ->
InitInspection`, `plan_answers(answers, services) -> InitPlan` (over `plan_init`) and `apply_init`.

### 5.2 Steps

| Step | Title      | Content                                                                                        | Flags                                 |
|------|------------|------------------------------------------------------------------------------------------------|---------------------------------------|
| 1    | Directory  | Root (picker), checks of section 5.3                                                           | `-r`                                  |
| 2    | Preset     | Preset list with descriptions, preview, `Keep the current configuration` when it applies (5.4) | `--preset`, `--force`                 |
| 3    | Git hook   | `none`, `git`, `pre-commit` with detection (5.5)                                               | `--hooks`, `--force`                  |
| 4    | Shell      | Completion install, prompt instructions (5.6)                                                  | `--completion`, `--prompt`, `--force` |
| 5    | Git ignore | Lines to add to the root `.gitignore` (5.7)                                                    | `--gitignore`, `--no-gitignore`       |
| 6    | Review     | Dry run: the action list, the rendered configuration, refusals (5.8)                           | `--dry-run`                           |
| 7    | Result     | Actions done, next steps (5.9)                                                                 | -                                     |

- Steps are a vertical list on the left (number, title, state `done`, `needs attention`, `skipped`); the form of the
  step is on the right. Any done step can be reopened by click or `Alt+<number>`.
- `Alt+N` next, `Alt+B` back, `Ctrl+S` apply (Review only), `Escape` leaves the wizard (answers kept for the session).
- Nothing is written before Apply (SETUP-06): every step reads only.
- When the root is already set up, the wizard starts with the current state as answers: current preset kept, hook
  kind found, completion and prompt state, and Review then shows only `keep` lines until something changes.

### 5.3 Step 1: directory

The step runs `inspect_init` in a `read` job and shows:

| Check                        | Display                                                                                             |
|------------------------------|-----------------------------------------------------------------------------------------------------|
| Not a directory, missing     | Error under the field; Next disabled (the CLI exits 2)                                              |
| Parent project               | Warning `A parent directory is already a JCCS project: <path>; this creates a nested project` (I15) |
| Git work tree                | `inside a git work tree (<top>)` or `not a git work tree`; drives steps 3 and 5                     |
| Configuration state          | `absent`, `untouched` (with its preset), `edited` (plan 16 §3.4), `.JCCS without .jccs.ini`         |
| Custom rules, journals, logs | Counted and listed as `never touched by init`                                                       |

### 5.4 Step 2: preset

```text
+- jccs 2.2.0 -- ~/epitech/corewar -- not set up ---------------------------------------------------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Configuration  Init*  Presets  Maintenance  Paths                                                                    |
+----------------------+-----------------------------------------------------------------------------------------------+
| 1 Directory    done  | Preset                                       | Preview  (o) description  ( ) .jccs.ini        |
|>2 Preset             | (o) epitech  built-in  The Epitech C c..     | epitech  built-in                              |
| 3 Git hook           | ( ) relaxed  built-in  For a project th..    | The Epitech C coding style, strict, with the   |
| 4 Shell              | ( ) strict   built-in  Stricter than ep..    | rejection limits of the Epitech automated      |
| 5 Git ignore         | ( ) school   global    Settings shared b..   | tests (TA). Every stable rule and heuristic    |
| 6 Review             | ( ) team     global    Rules of the team..   | check; any minor, major or fatal finding       |
| 7 Result             |              built on: school                | fails the run, info findings never do.         |
|                      | ( ) old      global    invalid: [rule:C-F9]  |                                                |
|                      | ( ) none     -         The built-in defaults | fail_on = minor   max_errors = 0               |
|                      | ( ) Preset file...                           | strict_heuristics = true                       |
|                      |                                              | [limits] Epitech TA: fatal 0, major 0,         |
|                      |                                              | minor 3                                        |
|                      | Current configuration: absent. It will be created.                                            |
+----------------------+-----------------------------------------------------------------------------------------------+
| jccs init -r ~/epitech/corewar --preset epitech --hooks none --gitignore -y                                          |
+----------------------------------------------------------------------------------------------------------------------+
| alt+n next  alt+b back  space choose  t preview mode  esc leave  ? help                                              |
+----------------------------------------------------------------------------------------------------------------------+
```

- The list comes from `sources/configs/preset.py:available_presets` (the data of `--list-presets`, SETUP-34): name,
  source, first description line, `built on:` chain, and invalid presets with their error (shown, not selectable).
  A global preset that shadows a built-in name is listed `invalid: shadowed by the built-in preset` (plan 16 §2.4).
- `none` gives the built-in defaults; `Preset file...` opens `FilePickerModal` for a `.ini` file, validated at once
  (exit 3 messages of `PresetError` shown under the choice).
- The preview shows the full description and a summary of the keys the preset sets, or, with `t`, the rendered
  `.jccs.ini` (`render_config_template(rules, preset)`) and, when a file exists, its diff with the current file.
- Default choice: `epitech` (SETUP-38); for an untouched file rendered from a preset, that preset; for an edited
  file, `Keep the current configuration` (SETUP-30).
- Edited file and a preset chosen: the step shows `The configuration was edited. Replacing it needs --force; a
  backup is kept: .JCCS/.jccs.ini.bak.1` with a `Replace it (--force)` checkbox; Next stays disabled until it is
  checked or `Keep` is chosen (I1 becomes a form state, never an exit 2).
- 3.0.0: addon presets follow, qualified (`python:pep8`), with the source `addon:python` (section 9).

### 5.5 Step 3: git hook

| Choice       | Available                                 | Detection shown                                                                                                                                                                                            |
|--------------|-------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `none`       | always                                    | -                                                                                                                                                                                                          |
| `git`        | inside a git work tree (I2)               | Hook path from `git rev-parse --git-path hooks/pre-commit`; state of the file: absent (`create`), identical (`keep`), JCCS marker (`replace`), foreign (`needs --force`: backup `pre-commit.bak`)          |
| `pre-commit` | always; warning outside a work tree (I14) | State of `.pre-commit-config.yaml`: absent (`create`), entry present (`keep`, note when its `rev` differs), insertable (`insert`), refused layout (`cannot edit`: the block to paste is shown with `Copy`) |

- Outside a work tree, `git` is disabled with the tooltip `Run git init first, or use pre-commit` (plan 16 §3.5).
- A foreign hook shows the first 5 lines of the existing file and the `Replace it (--force)` checkbox (I3).
- `pre-commit` adds the next step `Run pre-commit install` when the framework's hook is not installed (SETUP-11).

### 5.6 Step 4: shell

| Control    | Content                                                                                                                                                                                                                                                                                                            |
|------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Completion | Checkbox, default off (as the wizard default). Shows the shell of `$SHELL`, the target path (plan 16 §3.7 table), its state (`create`, `keep`, `replace`, foreign: `needs --force`), and the rc line that will be printed. Disabled with the reason when `$SHELL` is not bash, zsh or fish or `HOME` is unset (I9) |
| Prompt     | Checkbox, default off. Shows the instructions `init --prompt` prints for the shell (plan 16 §3.8); `already loaded: keep` when the rc file runs the snippet; for an unsupported shell the list of shells (I10)                                                                                                     |

- Both read rc files only, never write them (SETUP-35); the step says `JCCS never edits your shell files`.
- System > Shell (plan `09-system.md`) installs completion for any shell without setting up a project; this step
  is the `init` path for the shell of `$SHELL` only, like the command.

### 5.7 Step 5: git ignore

- Checkbox `Add the local state to the root .gitignore`, default on (`--gitignore`); off gives `--no-gitignore`
  (one control, so I4 cannot happen).
- Shows the lines that will be added (`.JCCS/cache/`, `.JCCS/logs/`, `.JCCS/status`, and an outside `cache_dir`),
  the lines skipped because git already ignores them (`git check-ignore`, plan 16 §3.9), or `not a git work tree:
  nothing to add` (the step is then `skipped`).

### 5.8 Step 6: review (dry run)

```text
+- jccs 2.2.0 -- ~/epitech/corewar -- not set up ---------------------------------------------------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Configuration  Init*  Presets  Maintenance  Paths                                                                    |
+----------------------+-----------------------------------------------------------------------------------------------+
| 1 Directory    done  | Review: 9 actions, nothing is written until Apply.      [ Actions ] [ .jccs.ini ] [ Copy ]    |
| 2 Preset       done  | create    .JCCS/                           -                                                  |
| 3 Git hook     done  | create    .JCCS/.jccs.ini                  preset epitech                                     |
| 4 Shell        done  | create    .JCCS/rules/                     -                                                  |
| 5 Git ignore   done  | create    .JCCS/.gitignore                 cache/, logs/, fix-journal/, status                |
|>6 Review             | append    .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status            |
| 7 Result             | backup    .git/hooks/pre-commit.bak        foreign hook kept (--force)                        |
|                      | replace   .git/hooks/pre-commit            jccs check --changed-only :staged --ci --cach..    |
|                      | create    ~/.zfunc/_jccs                   jccs --completion zsh                              |
|                      | print     ~/.zshrc                         add fpath=(~/.zfunc $fpath) before compinit        |
|                      |                                                                                               |
|                      | --force applies to every file jccs did not write: 1 backup listed above.                      |
+----------------------+-----------------------------------------------------------------------------------------------+
| jccs init -r ~/epitech/corewar --preset epitech --hooks git --completion --gitignore --force -y                      |
+----------------------------------------------------------------------------------------------------------------------+
| ctrl+s apply  alt+b back  y copy command  esc leave  ? help                                                          |
+----------------------------------------------------------------------------------------------------------------------+
```

- The list is `plan_init` run with `--dry-run` semantics in a `read` job: the same `Action` list, kinds and targets
  as `jccs init --dry-run` prints (plan 16 §3.3), in the same order.
- `.jccs.ini` shows the rendered file; `Copy` copies the dry-run text exactly as the command prints it.
- A refusal raised while planning (unknown preset file, invalid preset exit 3, unreadable `.pre-commit-config.yaml`,
  write target not writable) is shown at the top with `Go to step <n>`; Apply is disabled.
- `--force` is one flag for every conflict (plan 16): when one step checked `Replace it`, the review lists every
  backup it causes, all steps included.

### 5.9 Apply and result

- `Ctrl+S` on Review: `ConfirmModal` `Write 9 actions in ~/epitech/corewar?` (primary `Apply`), then a
  `config-write` job (write group) running `apply_actions` on the reviewed list. The list is planned again inside
  the job; when it differs from the reviewed one (a file changed meanwhile), the job stops before the first write
  and the Review step shows the new list with `Changed since review` (UIP-13).
- The job is not cancellable once started (plan 02 section 9). A failed action stops the run like exit 4 of the
  command: the Result step lists the actions done, the failed one with `Cannot write: <reason> (<file>).`, and the
  ones not run.
- Result: the action lines in the past form (`created`, `appended`, `backed up`), then the next steps of plan 16 §3.3
  with `Copy` on each command (`rm -f ~/.zcompdump*`, `pre-commit install`, the rc lines), then `Open project`
  (when the root is not the open project) and `Check now`.
- After the job: the project reloads (UIJ-05); a project that was `not set up` leaves that state; the first check
  runs only on `Check now` or `r` (section 2.5).

### 5.10 Flag and rule coverage

| Flag or rule (plan 16 §3.11)    | Control or behaviour in the wizard                                                     |
|---------------------------------|----------------------------------------------------------------------------------------|
| `-r`                            | Step 1                                                                                 |
| `--preset`                      | Step 2 (name, file, `none`)                                                            |
| `--list-presets`                | Step 2 list; Presets sub-tab                                                           |
| `--force`                       | `Replace it` checkboxes of steps 2, 3, 4                                               |
| `--hooks`                       | Step 3                                                                                 |
| `--completion`, `--prompt`      | Step 4                                                                                 |
| `--gitignore`, `--no-gitignore` | Step 5                                                                                 |
| `-y`                            | Always passed: the UI asked every question (UIJ-06)                                    |
| `--dry-run`                     | Step 6                                                                                 |
| I1, I2, I3, I9                  | Form states that block Next with the reason; never an exit code                        |
| I4, I18                         | Cannot happen (one control; listing is separate)                                       |
| I5, I17                         | Review lists backups; nothing written                                                  |
| I6, I7, I12                     | Not applicable: every flag is explicit                                                 |
| I8                              | Only listed presets or a validated file can be chosen; exit 3 messages shown in step 2 |
| I10, I14, I15                   | Warnings in their steps                                                                |
| I11                             | `--force` passed with nothing to replace: no effect, nothing shown                     |
| I13                             | `Escape` before Apply writes nothing                                                   |
| I16                             | Result step lists the failure                                                          |

## 6. Presets

### 6.1 List

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Configuration  Init  Presets  Maintenance  Paths                                                                     |
+-------------------------------------------------+--------------------------------------------------------------------+
| Name      Source    Built on  State             | team  global  ~/.JCCS-global/presets/team.ini                      |
| epitech   built-in  -         default           | Rules of the team: school settings, shorter functions,             |
| relaxed   built-in  -         ok                | no rule on the tests.                                              |
| strict    built-in  epitech   ok                | Built on: school                                                   |
|>team      global    school    ok                |                                                                    |
| school    global    -         ok                | ( ) Preset file  (o) Rendered .jccs.ini  ( ) Diff                  |
| old       global    -         invalid           | [jccs]                                                             |
|                                                 | fail_on = major                                                    |
| Write your own presets in                       | ...                                                                |
| ~/.JCCS-global/presets/<name>.ini               | [rule:C-F4]                                                        |
|                                                 | max_lines = 25                                                     |
| [+ New preset]                                  | [override:tests/**]                                                |
|                                                 | disable = functions                                                |
+-------------------------------------------------+--------------------------------------------------------------------+
| Enter view  n new  c duplicate  e edit  d delete  A apply to project  t view mode  ? help                            |
+----------------------------------------------------------------------------------------------------------------------+
```

- Rows come from `available_presets` (built-in, then global, then addon presets in 3.0.0), with the state `default`
  (`epitech`), `ok`, `invalid` (message in the detail), `shadowed` (global preset with a built-in name).
- The detail shows the header (name, source, path, description, chain), then one of three views (`t` cycles):
  `Preset file` (the file text, highlighted), `Rendered .jccs.ini` (`render_config_template` with this preset), `Diff
  with current config` (rendered text against the open project file; disabled without a project).
- Default focus: the list. Built-in and addon presets are read-only: `e` and `d` are disabled with the tooltip
  `Built-in presets are read-only; duplicate it as a global preset`.

### 6.2 Global preset editor

`n` (new, empty), `c` (duplicate the selected preset), `e` (edit a global preset), and `Save configuration as
preset` (from the Configuration sub-tab menu) open the editor (UIP-14):

| Part        | Content                                                                                                                                                                                                                                                                                                                      |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Header form | `name` (`PRESET_NAME_PATTERN`, not `none`, not a built-in name, unique among global presets), `description` (several lines), `extends` (select among built-in and global presets, or a path; the preset itself and any preset whose chain contains it are refused, depth at most `PRESET_EXTENDS_DEPTH`), `min_jccs_version` |
| Body        | The overlay sections, in the raw editor of section 4.8 (same highlighter); a `Structured` toggle opens the configuration field editor of section 4.4 on the overlay, where every field starts `not set`                                                                                                                      |
| Problems    | Validation as `load_preset_file` does (plan 16 §2.1): `[preset]` keys, the `.jccs.ini` loader on the text, each base of `extends`, then `build_plan` binding of the rendering                                                                                                                                                |
| Preview     | Rendered `.jccs.ini` of the preset as `init` would write it                                                                                                                                                                                                                                                                  |

- Save writes `<global>/presets/<name>.ini` atomically (`sources/setup/actions.py:write_atomic`, mode `0600`) in a
  `config-write` job after a `DiffPreviewModal`; the global `presets/` folder is created when missing (global
  directory `0700`). No command writes presets: the user writes them by hand (plan 16 §2.4), and the editor is that
  hand (UIP-14).
- Validation runs `load_preset_file` on the text written to a temporary file (`ProjectBackend`); a text entry point
  next to `load_preset_file` is a TODO (UIJ-07, section 12).
- Renaming a preset writes the new file, then removes the old one after `ConfirmModal`; presets that extend the old
  name are listed: `team extends school by name: it becomes invalid.`
- `d`: `ConfirmModal` `Delete ~/.JCCS-global/presets/school.ini? Presets built on it (team) become invalid. Projects
  that used it are not changed (the preset was rendered into their file).` Primary `Delete preset`, `Enter`
  cancels.

### 6.3 Apply to the project

`A` applies the selected preset to the open project: the Init wizard opens on the Review step with the command
`jccs init -r <root> --preset <name> --force --no-gitignore -y` planned as a dry run (UIP-15):

- `--force` because a preset on an edited file needs it (I1); the review shows the backup `.jccs.ini.bak.<n>`; on an
  untouched file it has no effect (I11).
- `--no-gitignore` and `--hooks none`, so that applying a preset changes only the configuration.
- After Apply: reload and a check (UIJ-05). Pending changes in the Configuration draft of that file block `A` with
  `Save or revert the 2 unsaved changes first`.

## 7. Maintenance

### 7.1 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Configuration  Init  Presets  Maintenance  Paths                                                                     |
+----------------------------------------------------------------------------------------------------------------------+
| Generated state of ~/epitech/my_ls/.JCCS                                    [ Clean (c) ] [ Back up and remove (C) ] |
|   cache/          12.4 MiB   result cache, rebuilt by the next check                                                 |
|   logs/           3 files    run logs                                                                                |
|   fix-journal/    2 journals backups of --fix runs: check --rollback cannot undo them once removed                   |
|   status          1 line     last result, read by the shell prompt                                                   |
|   kept: .jccs.ini, rules/ (2 custom rules), .gitignore                                                               |
+----------------------------------------------------------------------------------------------------------------------+
| Backups  ~/.JCCS-global/backups                    [x] this project only   [ Delete these (d) ]  [ Delete all (D) ]  |
| Key                  Backup              Origin                     Files  Size                                      |
|>my_ls-8c51b738       20261207T132618Z    ~/epitech/my_ls            4      6.1 KiB   latest  [ Restore (b) ]         |
|  my_ls-8c51b738      20261130T091200Z    ~/epitech/my_ls            3      5.8 KiB                                   |
|  my_ls-8c51b738      20261122T180501Z    ~/epitech/my_ls            3      5.8 KiB                                   |
|                                                                                                                      |
| Selected backup: .jccs.ini, rules/C/no_goto.ini, rules/C/max_args.ini, .gitignore                                    |
+----------------------------------------------------------------------------------------------------------------------+
| c clean  C back up and remove  b restore  d delete backups  D delete all  ? help                                     |
+----------------------------------------------------------------------------------------------------------------------+
```

### 7.2 Clean (`--clean`)

- The list of what will be removed is computed by a `read` job with the rules of `clean_generated` (the cache
  directory inside `.JCCS` whole, or only `cache.sqlite` and its `-wal`, `-shm`, `-journal` files outside it, then
  `GENERATED_ENTRIES`), through `sources/configs/cleanup.py:generated_entries`, which removes nothing (UIJ-07).
  Sizes and counts come from the same pass.
- `c`: `ConfirmModal` naming every entry and the warning about fix journals when there is at least one; primary
  `Clean`. Then a `maintenance` job runs `sources/configs/cleanup.py:clean_generated`; toast `cleaned ~/epitech/
  my_ls: .JCCS/cache, .JCCS/logs, .JCCS/status` (the message of the command).
- Nothing to clean: the button is disabled with `nothing to clean`.
- After the job: Fixes journals and Logs reload (UIJ-05); no check runs.

### 7.3 Back up and remove (`--clean-all`)

- `C`: `TypedConfirmModal` (UIN-07): what is saved (every entry except the generated ones), the backup folder
  `<global>/backups/<folder name>-<id>/<UTC time>/`, the retention note `Each project keeps its last 5 backups; the
  oldest (20261122T180501Z) is removed.` when a sixth would exist, then `Type my_ls to confirm`.
- The `maintenance` job runs `backup_project` then `remove_project_directory` (the command's order); a backup failure
  removes nothing (plan 05 INVARIANT). Toast `saved ... to ...; removed .JCCS; restore with Restore`.
- No global directory: the action is disabled with `No global directory: the backup cannot be written` (the command
  exits 4).
- After the job the project is in the `not set up` state (section 2.5): no check runs, so `.JCCS` is not recreated
  behind the user's back.
- `--clean` and `--clean-all` before a command (`jccs check --clean`) have no dedicated control: run the action, then
  the command; the console accepts the combined form (UIC-02).

### 7.4 Backups, restore, delete

- The table lists `<global>/backups/<key>/<stamp>/` folders (read job), newest first, with the origin recorded in
  `origin`, the file count and the size. `[x] this project only` keeps the keys whose origin is the open root, or
  whose folder name matches it (the matching of `--restore`); without a project, every key is listed.
- `b` Restore: offered on the latest backup of a key only, as `--restore <key>` restores the latest (UIP-16); older
  rows show `older backups cannot be restored by jccs; open the folder`. `ConfirmModal` lists the files that will be
  replaced (`.jccs.ini` and `rules/...` that exist in both) and the note when the origin differs from the open root
  (plan 05 LIMIT). The command never asks; the UI asks because files are replaced (UIJ-06). A `maintenance` job runs
  `find_backup` and `restore_project`; then the project reloads and, when `.JCCS` was absent, leaves the `not set up`
  state.
- `d` Delete backups of the selected key: `ConfirmModal` `Delete 3 backups of my_ls-8c51b738? This cannot be undone.`
  (`Enter` cancels). `D` Delete all: `TypedConfirmModal` with the totals (`Delete 12 backups of 4 projects? Type all
  to confirm.`). Jobs run `backup_keys_to_remove` and `remove_backups`, as `--clean-backups <key|all>`.
- Two keys with the same folder name are never ambiguous here: the UI always passes the full key.

## 8. Paths

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- FAILED 12 --------------------------- [?] -+
| 0 Projects 1 Overview 2 Findings 3 Rules 4 Insights 5 Fixes 6 Live 7 Pro..   |
+------------------------------------------------------------------------------+
| Configuration  Init  Presets  Maintenance  Paths                             |
+------------------------------------------------------------------------------+
| Name              Path                                      State            |
|>root              ~/epitech/my_ls                           dir              |
| jccs_directory    ~/epitech/my_ls/.JCCS                     dir              |
| config            ~/epitech/my_ls/.JCCS/.jccs.ini           file  2.1 KiB    |
| custom_rules      ~/epitech/my_ls/.JCCS/rules               dir   2 rules    |
| builtin_rules     ~/.local/share/pipx/venvs/jarbin-c-co...  dir              |
| logs              ~/epitech/my_ls/.JCCS/logs                dir   3 files    |
| fix_journal       ~/epitech/my_ls/.JCCS/fix-journal         dir   2          |
| cache             ~/epitech/my_ls/.JCCS/cache               dir   12.4 MiB   |
| -- global                                                                    |
| global_directory  ~/.JCCS-global                            dir   0700       |
| global_config     ~/.JCCS-global/config.ini                 absent           |
| presets           ~/.JCCS-global/presets                    dir   2 presets  |
| backups           ~/.JCCS-global/backups                    dir   1 key      |
| update_state      ~/.local/state/jccs/update.json           file             |
+------------------------------------------------------------------------------+
| y copy  o open  v reveal  P copy all as --paths text  ? help                 |
+------------------------------------------------------------------------------+
```

- Project rows are the entries of `sources/configs/project.py:project_paths` in their order, the output of
  `jccs --paths` (UIP-17). Global rows (global directory, `config.ini`, `presets/`, `backups/`, `logs/`, and the
  update state of plan 12 §8) follow under `-- global`; plan 05 has a TODO to add the first two to `--paths`, and
  they move into the first block when it does.
- State: `dir`, `file` and size, `absent`, `unreadable`; directories show a count when cheap (one `scandir`).
- `y` copies the path, `P` copies the whole table as `jccs --paths` prints it.
- `o` open: a file opens in `$VISUAL` or `$EDITOR` with `App.suspend` (UI-16), then the UI reloads what the file
  feeds (configuration, rules); a directory opens Logs (for `logs`), Fixes (for `fix_journal`), Presets (for
  `presets`), Maintenance (for `backups`), else is disabled.
- `v` reveal: runs `xdg-open <directory>` (argument list, no shell, detached) when `DISPLAY` or `WAYLAND_DISPLAY` is
  set; otherwise disabled with `No desktop session` (UIP-18).
- Invalid configuration: `--paths` exits 3; the sub-tab shows the loader message with `Open in Configuration` and the
  global rows only.

## 9. Addons (3.0.0)

The sub-tab ships since 3.0.0 (`sources/ui/tabs/project/addons.py:AddonsView`, UIP-19). Data:
`jccs addons --list --json` and `--show <name> --json` (plan 18 §6.2), run in the job thread by
`sources/ui/backend/addons.py:run_addons_command` in `read` jobs; `--check [<name>]` in a `read` job.

| Part            | Content                                                                                                                                                                                          |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Table           | Name, version, source (`installed`, `path`), API, state for the project (`enabled`, `required` by an enabled addon, `available`, `missing`, `invalid`, `disabled`), summary                      |
| Detail          | Manifest fields, languages and file kinds, primitives, fixers, rule count, presets, config keys, install command (`Copy`)                                                                        |
| Enable, Disable | Pending change of `[addons] enable` in the project draft (section 4.2), saved by the Configuration save path; no `[jccs] version = 3` offer, since a file below schema 3 is from JCCS 2.x (E139) |
| Settings        | The `[addon:<name>]` section of the draft in the field editor, fields from the manifest `config` specs                                                                                           |
| Check           | `Check` / `Check all` runs `addons --check`; broken addons show their error (exit 3 of the command)                                                                                              |
| Test            | `Test` / `Test all` runs `addons --test [<name>]` in a child `selftest` job; results like System > Self-test (rows, failures, exit 84)                                                           |
| Machine disable | Pending change of the global `[addons] disable` (global draft), with `applies to every project on this machine`                                                                                  |
| `--no-addons`   | When the UI runs with `--no-addons` or `JCCS_DISABLE_ADDONS=1`, a banner says so and every state is `disabled`                                                                                   |

- The Configuration editor gains in 3.0.0: `[rulesets]` (one choice per language among its rulesets, plan 22),
  `[jccs] languages` (list with the languages of the loaded packages),
  `[addons] enable` (list of `name` or `name<op>version`), `[addon:<name>]` (manifest specs), `[files]` (glob to
  `<language>` or `<language>:<kind>` rows). Their fields come from the same specs as the loader (UIP-05).
- Enabling an addon that is not installed is refused with its install command (the run would exit 4, ADD-18).
- Installing or removing an addon is never done by the UI, like `doctor --fix` (SETUP-17): the install command is
  shown for the terminal.
- The Init preset step and the Presets list show addon presets qualified (`python:pep8`, source `addon:python`).

## 10. Jobs, locks and reload

| Action                               | Kind (plan 02) | Group   | Backend                                                | Reload after                                           |
|--------------------------------------|----------------|---------|--------------------------------------------------------|--------------------------------------------------------|
| List projects                        | `read`         | `free`  | `HistoryStore` projects query, `state.json`            | -                                                      |
| Forget one, forget all               | `maintenance`  | `write` | history forget code path (plan 13 §9.4)                | Projects, Insights                                     |
| Validate a draft                     | `read`         | `free`  | `load_config_text`, `build_plan`; global text loader   | Problems strip                                         |
| Save configuration                   | `config-write` | `write` | `edit_config_file` (UI-08)                             | configuration, catalogue, then a check                 |
| Save global configuration            | `config-write` | `write` | `edit_config_file` on `config.ini`                     | global settings (theme, keys, watch defaults)          |
| Inspect, plan init (dry run)         | `read`         | `free`  | `inspect_init`, `plan_answers` (UIJ-07)                | -                                                      |
| Apply init, apply a preset           | `config-write` | `write` | `plan_answers`, `apply_init`                           | project, then a check only when `.JCCS` existed before |
| List presets                         | `read`         | `free`  | `available_presets`, `render_config_template`          | -                                                      |
| Save, rename, delete a global preset | `config-write` | `write` | `write_atomic`, `load_preset_file`                     | Presets, Init step 2                                   |
| Clean                                | `maintenance`  | `write` | `clean_generated`                                      | Fixes journals, Logs                                   |
| Back up and remove                   | `maintenance`  | `write` | `backup_project`, `remove_project_directory`           | project (`not set up`)                                 |
| Restore                              | `maintenance`  | `write` | `find_backup`, `restore_project`                       | project, then a check                                  |
| Delete backups                       | `maintenance`  | `write` | `backup_keys_to_remove`, `remove_backups`              | Maintenance                                            |
| Paths                                | `read`         | `free`  | `project_paths`                                        | -                                                      |
| Addons list, show, check (3.0.0)     | `read`         | `free`  | `run_addons_command` (`jccs addons` in the job thread) | -                                                      |

- Every write waits for a running check and blocks the next one (plan 02 section 4). A write started while a check
  runs shows `Waiting for the check to end` in its button and in the jobs panel.
- A command run from the console (`:init ...`, `:--clean`) reloads the same data as its dedicated control (UIJ-05).
- A command line run in another terminal during the session (another `jccs init`, `jccs --clean-all`) is seen by the
  external change detection of section 4.10 and by the project directory check done when the Project tab gains
  focus; the UI reloads and says `Changed outside the UI`.

## 11. Decisions

| ID       | Topic                 | Decision                                                                                                                                                                           | Status      |
|----------|-----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIP-01` | Projects sources      | History store rows plus the UI recent list of `state.json`; `Add` writes the recent list, never the store; supersedes the `Add a project` row of plan 17 section 9.3               | implemented |
| `UIP-02` | Opening a directory   | Decision table of section 2.5; a directory without `.JCCS` opens `not set up` and no check runs until asked; supersedes the "first check creates it" bullet of plan 17 section 5.1 | implemented |
| `UIP-03` | No directory creation | The UI creates no directory outside the actions of `init`, the global directory and `presets/`                                                                                     | implemented |
| `UIP-04` | Draft per file        | One `ConfigDraft` per configuration file for the session, shared by Configuration and Rules; extends UI-08                                                                         | partial     |
| `UIP-05` | Generated fields      | Editor fields come from the `ArgumentSpec` tuples of `sources/constants.py` and, in 3.0.0, manifest specs                                                                          | implemented |
| `UIP-06` | Validation            | Field converters, then `load_config_text` and `build_plan` on the draft text in a read job; save needs no problem                                                                  | implemented |
| `UIP-07` | Raw mode              | Raw INI editor with highlighting and the same validation; structured mode refused on a syntax error                                                                                | implemented |
| `UIP-08` | Whole-file diff       | Configuration diffs are accepted as a whole; per-hunk acceptance stays for fixes only                                                                                              | implemented |
| `UIP-09` | External changes      | Hash check on focus, every 2 s while shown, before save and on live-mode changes; reload or refuse, no merge                                                                       | implemented |
| `UIP-10` | `-c` in the session   | Choosing another configuration file behaves as `jccs ui -c`; kept in the run settings of the project                                                                               | implemented |
| `UIP-11` | Global file writes    | `config.ini` is written only on an explicit user save (editor, save theme, save symbols), created `0600` in a `0700` directory                                                     | implemented |
| `UIP-12` | Init as a form        | The wizard collects every answer, then runs `plan_init` and `apply_actions` with every flag explicit and `-y`; the command line is shown                                           | implemented |
| `UIP-13` | Review then apply     | Apply re-plans and stops before writing when the actions differ from the reviewed list                                                                                             | implemented |
| `UIP-14` | Global preset editor  | The UI writes `<global>/presets/<name>.ini` after the validation of `load_preset_file`; built-in and addon presets are read-only                                                   | implemented |
| `UIP-15` | Apply a preset        | `init --preset <name> --force --no-gitignore -y` (hooks none) through the Review step                                                                                              | implemented |
| `UIP-16` | Restore latest only   | Restore is offered on the latest backup of a key, as `--restore`; older backups are listed read-only                                                                               | implemented |
| `UIP-17` | Paths                 | `project_paths` rows in `--paths` order, then the global locations; copy, open, reveal                                                                                             | implemented |
| `UIP-18` | Reveal                | `xdg-open` with an argument list, only in a desktop session; never a shell                                                                                                         | implemented |
| `UIP-19` | Addons placeholder    | Addons sub-tab and schema 3 fields from 3.0.0; 2.2.0 code keeps the sub-tab list and the field generation open to them                                                             | partial     |

## 12. Invariants and limits

INVARIANT: browsing Projects, opening a directory and reading Configuration, Init steps 1 to 6, Presets, Maintenance
           lists and Paths write nothing (`JT_UI_JCCS_Project`, tree snapshot of the project, `HOME` and the global
           directory).
INVARIANT: every configuration write keeps the lines it does not change byte for byte (`IniEditor`) and is validated
           by reloading, with the original restored on failure (`edit_config_file`, `JT_UI_JCCS_Writes`).
INVARIANT: the Init sub-tab and `jccs init` with the shown command line write the same files (`JT_UI_JCCS_Parity`).
INVARIANT: no destructive action runs without a confirmation naming what it removes; mass removals need a typed
           confirmation (plan 01 UIN-07).
INVARIANT: a verdict key never enters the global file from the UI (CFG-14; the global editor refuses it).
LIMIT:     the loader reports one problem at a time (plan 05), so the Problems strip shows at most one loader problem.
LIMIT:     per-key preset origin is not known once a preset is rendered; only the `# Preset:` header is shown.
LIMIT:     older backups than the latest of a key cannot be restored from the UI, as from the command line.
LIMIT:     `Test glob` uses the file list of the last check; files added since are not matched until the next check.
LIMIT:     the external change check polls every 2 s; a change and a save inside that window are caught by the hash
           comparison of the save itself.
LIMIT:     a `Ruleset` save from Rules is refused while the Rules change set holds changes (plan 06 section 7.1).
TODO:      UIP-04: the rule settings edited in Rules stay in the Rules change set (plan 06 UIR-02,
           `sources/ui/tabs/rules/pane.py:Pane.changes`) and are not shown in Configuration; only the `Ruleset` action
           of Rules uses the shared draft (`CatalogueView.write_ruleset`).
TODO:      UIP-19: `[jccs] languages` is a plain list field, without the languages of the loaded packages to choose
           from, and `[files]` has no generated fields (`devs/docs/sources/ui.md` §17).
TODO:      add text entry points for the global configuration reader (`load_global_config`) and the preset loader
           (`load_preset_file`); `ProjectBackend` validates both drafts through a file in a temporary directory
           (UIJ-07).
TODO:      add `global_directory` and `global_config` to `--paths` (plan 05 §2 TODO,
           `sources/configs/project.py:project_paths`); Paths then shows them in the project block.

## 13. Open questions

1. Should `n` (New project) offer to create the directory, which no command does today? Proposed: no in 2.2.0.
2. Plan 05 §12.1 says JCCS never writes `config.ini`, while plan 17 writes `[ui] theme` and UIP-11 saves the global
   editor. Proposed wording for plan 05: "JCCS never writes it on its own; it writes it only when the user saves it
   from `jccs ui`".
3. Should restoring an older backup be added to the command line (`--restore <key>@<stamp>`), so that the UI can
   offer it with parity?
4. Should `Test glob` run a fresh discovery when the last check is older than the configuration change?
