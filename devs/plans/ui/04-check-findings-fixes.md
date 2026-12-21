# 04: Check, findings and fixes

Code:    sources/ui/run_settings.py, sources/ui/overlays/run_panel.py, sources/ui/tabs/overview/,
         sources/ui/tabs/findings/ (File screen: file_view.py, export dialog: export.py), sources/ui/tabs/fixes/,
         sources/ui/backend/check.py, sources/ui/backend/fixes.py, sources/fixers/session.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 03-visual-design.md,
         05-live-mode.md, 02-cli-specification.md, 05-configuration-system.md, 07-automatic-fixing.md,
         08-output-and-reporting.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0
Prefix:  UIK-

Every `check` option in `jccs ui`: the run settings and the run panel, the Overview, Findings and Fixes tabs, the
File screen, report exports, the fix session and rollback, with their states, keys, gestures, confirmations and jobs.

## 1. Purpose and scope

Plan 17 runs `check` with a fixed set of options (section 3.3: no targets, no `--only`) and replaces the selection
flags by the filters of the Findings screen (UI-03). The coverage matrix (`00-coverage.md` section 4.2) asks for a
control for every `check` flag. This plan gives each one its control and defines the screens that show a report and
fix it.

In scope:

- the run settings model, its translation to `CheckOptions` and to an equivalent `jccs check` command line;
- the run panel (`R`): every analysis option of a run, presets, reset, differences from the configuration;
- the Overview, Findings and Fixes tabs, the File screen, the export dialog;
- the fix session (accept or skip each safe fix, later passes, verification) and the fix journals (rollback);
- the states, keys, mouse gestures, confirmations, jobs, locks and reloads of these screens.

Out of scope: live mode (`05-live-mode.md`), the Explain viewer (plan 06), Insights (plan 07), the configuration
editor and the `-c` switch (plan 08), the shell, keymap rules and modals (plan 01), the job model (plan 02), colours,
symbols and widgets (plan 03, named here generically: badge, tile, gauge, toggle, select, list editor, banner).

Console-only flags (UIC-07) are not covered: `-s`, `--super-silent`, `--extreme-silent`, `--ci`, `--exit-zero`,
`--stdin`, `--stdin-filename`, and since 3.6.0 `--timeout` (a CI time budget; a UI run is cancelled instead).
`--unsafe-fixes` was console only up to 3.6.1; since 3.7.0 it is the Include unsafe fixes checkbox of Fixes > Session
(plan 31, FIXQ-03).

## 2. Run settings

### 2.1 Model

`sources/ui/run_settings.py:RunSettings` is a frozen dataclass that holds every option of one check run that the
command line takes and the open project does not fix. The project root and the configuration file come from the open
project (plan 08), never from the run settings. A field set to `None` follows the configuration, or the built-in
default when the configuration has no key for it.

| Field            | Values                              | UI default                | `CheckOptions` or use                       | Flag                        |
|------------------|-------------------------------------|---------------------------|---------------------------------------------|-----------------------------|
| `scope`          | `whole`, `paths`, `changed`, `list` | `whole`                   | selects the fields below                    | -                           |
| `paths`          | project-relative files and dirs     | `()`                      | `targets`                                   | `PATH ...`                  |
| `changed_ref`    | git ref or `:staged`                | `None`                    | `restrict_to` (`changed_files`)             | `--changed-only`            |
| `list_paths`     | project-relative paths              | `()`                      | `targets`                                   | `--stdin-filelist`          |
| `list_nul`       | bool                                | `false`                   | how a loaded list file is split             | `--null`                    |
| `include`        | globs                               | `()`                      | `include`, added to `[jccs] include`        | `--include`                 |
| `exclude`        | globs                               | `()`                      | `exclude`, added to `[jccs] exclude`        | `-e`                        |
| `only`           | `(category, rule)` pairs or `None`  | `None`                    | `only`                                      | `-R`                        |
| `overrides`      | `(rule, argument, value)` triples   | `()`                      | `argument_overrides`                        | `-S`                        |
| `fail_on`        | severity or `None`                  | `None`                    | `fail_on`                                   | `--fail-on`                 |
| `strict`         | bool or `None`                      | `None`                    | `strict_heuristics`, `fail_on = info`       | `--strict`                  |
| `max_errors`     | int >= 0 or `None`                  | `None`                    | `max_errors`                                | `--max-errors`              |
| `cache`          | `config`, `directory`, `off`        | `config`                  | `use_cache`, `cache_directory`              | `--cache DIR`, `--no-cache` |
| `cache_dir`      | path                                | `None`                    | `cache_directory`                           | `--cache DIR`               |
| `record_history` | bool                                | `false`                   | recording step of `check`                   | `--no-history` when false   |
| `run_log`        | bool                                | `false`                   | run log of `check`                          | `--no-log` when false       |
| `log_format`     | `jar`, `json`                       | `jar`                     | run log format                              | `-j`                        |
| `show_log`       | bool                                | `false`                   | opens the log after the run (System > Logs) | `--show-log`                |
| `trace`          | `off`, `verbose`, `super`           | `off`                     | trace lines in the job log                  | `-V`, `--super-verbose`     |
| `min_severity`   | severity                            | `info`                    | `hide_below`                                | `--min-severity`            |
| `since_last`     | bool                                | `false`                   | `compare_since_last`                        | `--since-last`              |
| `group_by`       | `flat`, `file`, `rule`, `severity`  | `flat`                    | Findings layout; text exports               | `--group-by`                |
| `top`            | int >= 1 or `None`                  | `None`                    | Findings groups; text exports               | `--top`                     |
| `explain`        | bool or `None`                      | `None` (`[jccs] explain`) | exports (`ReportView.explanations`)         | `--explain`                 |
| `summary_only`   | bool                                | `false`                   | Findings summary view; exports              | `--summary-only`            |

The fields form two groups (UIK-01):

| Group    | Fields                                                                     | A change                                     |
|----------|----------------------------------------------------------------------------|----------------------------------------------|
| analysis | `scope` to `trace`                                                         | marks the report stale; the next run uses it |
| display  | `min_severity`, `since_last`, `group_by`, `top`, `explain`, `summary_only` | applies at once to the shown report, no run  |

`fail_on`, `strict` and `max_errors` are analysis fields: the verdict is part of the report, and a run with the cache
on costs little (plan 09). The panel still previews their effect on the current report without a run (section 3.5).

### 2.2 Translation

- `RunSettings.to_check_options()` returns the `CheckOptions` of the run, with the `config_file` of the project and
  `create_project_directory = True` (plan 17 section 3.3). Paths of `list` mode become `targets`, as
  `sources/subcommands/check/handler.py:read_options` does with `--stdin-filelist`.
- `RunSettings.to_argv()` returns the equivalent command line, shown in the run panel, in the Overview last-run box,
  in the Jobs panel and on the Copy actions. It always carries `--no-history` unless `record_history`, `--no-log`
  unless `run_log`, and every display flag that differs from the command-line default (`--min-severity info` in the
  UI default). In `list` mode the line ends with `--stdin-filelist < <file>` when the list came from a file, or
  `--stdin-filelist` and the note `(N paths on stdin)` when it was pasted.
- The equivalent command line, run in the project root, gives the same verdict, the same counted findings and the
  same written files as the UI run (UIK-02, `JT_UI_JCCS_Parity`).
- The UI keeps the full report of `check_project` in memory. `min_severity` and `since_last` are applied when the
  report is shown and exported, in the order of plan 08 section 4.1; the report itself never loses a diagnostic.

### 2.3 Sources and differences

Every field of the run panel shows its source:

| Source    | Meaning                                                | Shown as                                                        |
|-----------|--------------------------------------------------------|-----------------------------------------------------------------|
| `default` | Built-in default, no configuration key                 | `default: <value>`                                              |
| `config`  | Project configuration (or the `-c` file), with its key | `config: <value>` and the key in the tooltip (`[jccs] fail_on`) |
| `run`     | Set in the panel for this project                      | `*` marker and `[reset]`                                        |
| `preset`  | Set by the applied preset, unchanged since             | `*` marker and the preset name in the tooltip                   |

- A field set in the panel to the value its configuration or default gives is stored as `None`, so it never counts as
  a difference and follows later configuration changes (UIK-05).
- The panel title shows `N differ from the config`; the Overview last-run box shows the same count with the hint `R`.
  Display fields count only when they differ from the UI defaults.
- A collapsed section shows its summary and a `*` when one of its fields differs.

### 2.4 Lifetime and persistence

- Run settings belong to a project. They are kept for the session and in `<global>/ui/state.json` (UIN-08) under the
  project id, with the presets of section 2.5.
- On project open, restored settings that differ from the configuration give one banner on Overview:
  `Run settings restored from the last session: 3 differ from the configuration. R shows them, F9 resets them.`
- `record_history` is never restored: it is `false` at each start (UIK-03).
- Restored values that no longer apply are dropped, each with one line in the banner: a path that does not exist, a
  rule selector or override argument the catalog no longer has, a ref git does not know (the scope falls back to
  `whole`).

### 2.5 Presets

A run preset is a named set of run settings, stored per project in `state.json` (`projects.<id>.run_presets`). Run
presets are unrelated to the configuration presets of `init` (plan 08, CFG-07) and are never written to the project
(UIK-04).

| Preset            | Fields set                                  | Kind     |
|-------------------|---------------------------------------------|----------|
| `Configuration`   | none: every field follows the configuration | built-in |
| `Staged files`    | `scope = changed`, `changed_ref = :staged`  | built-in |
| `Strict`          | `strict = true`                             | built-in |
| `Major and fatal` | `fail_on = major`, `min_severity = major`   | built-in |
| user presets      | any                                         | user     |

- `F2` opens the presets menu: Apply, Save as, Rename, Delete (user presets only), with the applied preset checked.
- Apply replaces every field, display fields included; the selector then shows the name, and `(modified)` after any
  change.
- Save as (`Ctrl+S`): `InputModal`, name of 1 to 40 characters, unique per project; an existing name asks
  `Replace preset "<name>"?` (`ConfirmModal`, primary `Replace`).
- Delete: `ConfirmModal` `Delete preset "<name>"?` (destructive, `Enter` cancels, UIN-07).
- Built-in presets cannot be renamed or deleted; the `Staged files` preset is disabled outside a git repository.
- Applying a preset never runs a check by itself (section 2.6 applies to every analysis change).

### 2.6 When settings apply

- A change of an analysis field marks the report stale (section 8): the header verdict gets the suffix `(stale)` and
  the notification line says `Run settings changed: r runs the check with them`. No check starts until `r`, `F5`,
  the `Run` button, or a live run (live mode runs at once on a change of analysis settings, plan 05).
- A change of a display field re-filters or regroups the shown report in the event loop (plan 17 performance budgets).
- `r` with invalid settings (section 2.9) runs nothing: toast `Run settings invalid: <field>` and the run panel opens
  on that field.

### 2.7 Reset

- `F8` resets the focused field, `[reset]` resets its row: the field goes back to `None` (or the UI default for
  display fields).
- `F9` or `Reset` resets every field. When at least one field differs, `ConfirmModal`
  `Reset 3 run settings to the configuration?` (primary `Reset`, `Enter` accepts: no file or data is lost).

### 2.8 Writing settings to the configuration

`Write to configuration` (`Ctrl+W`) turns run values into configuration values, for the fields that have a project
key (UIK-06):

| Field        | Written key                                                          |
|--------------|----------------------------------------------------------------------|
| `include`    | `[jccs] include` (run globs appended)                                |
| `exclude`    | `[jccs] exclude` (run globs appended)                                |
| `fail_on`    | `[jccs] fail_on`                                                     |
| `strict`     | `[jccs] strict_heuristics`, and `fail_on = info`                     |
| `max_errors` | `[jccs] max_errors`                                                  |
| `cache`      | `[jccs] cache`, `[jccs] cache_dir`                                   |
| `explain`    | `[jccs] explain`                                                     |
| `group_by`   | `[jccs] group_by` (not for `flat`)                                   |
| `overrides`  | `[rule:<id>]` arguments, through `rule_settings.set_setting` (UI-08) |

- A modal lists the differing writable fields with check boxes (all checked), then `DiffPreviewModal` shows the diff
  of the project file (or the `-c` file), then a `config-write` job writes it with
  `sources/configs/editor.py:edit_config_file` (validation by reload, original restored on failure, UI-08).
- After the write the written fields return to `None`; the configuration now gives the same values.
- `scope`, `only`, `record_history`, logs, trace and the other display fields are never written: they have no project
  key, or a key whose meaning differs (`[rules] enable` adds rules where `-R` replaces the set; `[jccs] history`
  also stops the recording of `jccs check`). Verdict keys go to the project file only (CFG-14).

### 2.9 Validation and refused combinations

The panel never builds a command line that `check` refuses (UIK-07, `JT_UI_JCCS_Check:JT_run_settings_never_refused`).
Each conflict rule of plan 02 sections 4.4 and 4.5 is enforced by the controls:

| Rule         | Control behaviour                                                                                                    |
|--------------|----------------------------------------------------------------------------------------------------------------------|
| `K4`         | `Write a run log` off disables the log format and `Open the log after each run`                                      |
| `K5`         | Cache is one choice among `Project cache`, `Directory`, `Off`                                                        |
| `K6`         | Scope is one choice; in `changed` and `list` modes the paths field is `Limit to paths` (intersection)                |
| `K8`         | `Strict` on locks `Fail on` at `info`, tooltip `--strict counts every severity`                                      |
| `K10`        | `Max errors` and `Max annotations` accept integers >= 0 only                                                         |
| `K11`        | The rule selector lists the catalog only; a stored selector that no longer matches is dropped (section 2.4)          |
| `K12`        | No rule selected: `Run` disabled, field error `No active rule.`                                                      |
| `K13`        | Override on a rule that is not active: allowed, warning under the row `C-F4 is disabled: the override has no effect` |
| `K15`        | Unknown ref: field error `Unknown git ref`, `Run` disabled; unreadable list file: error in the file picker           |
| `K20`, `K21` | Group by and top apply to text exports only, and are disabled with `Summary only` (section 5.10)                     |
| `K30`        | `Top` accepts integers >= 1, empty means all                                                                         |
| `K31`        | Baseline is shown disabled; parallel is a field (3.3.0); timeout is console-only (3.6.0) (section 3.7)               |
| `K35`        | `NUL-separated` exists only in `list` mode                                                                           |
| `K38`        | Empty list: `Run` disabled, field error `The list holds no path.`                                                    |
| `K36`, `K37` | `--stdin` is not offered (console only, UIC-07)                                                                      |
| `K22`        | `--since-last` is a display setting; the Fixes diff ignores it (section 7.3)                                         |

A field error marks its row and its section header, keeps the panel open on `Escape` (the error is kept, the last
valid value stays in effect), and disables `Run`.

## 3. Run panel

`R` (or the palette entry `Run with options...`) opens the run panel: right drawer of 60 columns (UIN-10),
full height of the content; below 100 columns it takes the whole width. Focus goes to the first field of the first
section that differs, else to `Scope`. `Escape` or `R` closes it; focus returns to the opener (UIN-04).

Sections are collapsible: `Scope` and `Outcome` are open by default, every other section opens when it differs from
the configuration. A collapsed header shows a one-line summary. The bottom block is fixed: the equivalent command
line (section 2.2, wrapped, `y` copies it) and the buttons `Run`, `Save preset`, `Reset`, `Write to config`.

At 120x40, over the Overview:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- limits: rejected --------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+---------------------------------------------------------+------------------------------------------------------------+
| FAILED   12 findings >= minor exceed max_errors 0       | Run settings                    3 differ from the config   |
|                                                         | Preset [ Staged files (modified)        v ]   F2 presets   |
| Score 87 / 100  B                                       | ---------------------------------------------------------- |
|                                                         | v Scope                                     changed since *|
| FATAL 0  MAJOR 5  MINOR 12  INFO 3                      |   ( ) Whole project                                        |
| REVIEW 2  HIDDEN 0  NEW 3  FIXED 1                      |   ( ) Paths                             [ 0 paths   Edit ] |
|                                                         |   (o) Changed since [ :staged            ] Pick   12 files |
| Top rules            Top files                          |   ( ) Paths from a list                 [ Paste ] [ Load ] |
|  C-L3   5             src/parse.c   6                   |       Limit to paths [ src/                          ] [x] |
|  C-F4   3             src/main.c    3                   | > Files      include +1 (lib/**), exclude +0            *  |
|  C-G7   2             include/my.h  2                   | > Rules      every enabled rule (87)                       |
|                                                         | > Overrides  1: C-F4 max_lines 25                       *  |
| (dimmed while the panel is open)                        | v Outcome                                                  |
|                                                         |   Fail on     [ major  v ]  config: minor   *  [reset]     |
|                                                         |   Strict      [ ]           config: false                  |
|                                                         |   Max errors  [ 0       ]   config: 0                      |
|                                                         |   Limits (Epitech TA): fatal 0, major 0, minor 3  config   |
|                                                         |   Current report with these settings: FAILED, 5 counted    |
|                                                         | > Display    min info, flat, no top, since-last off        |
|                                                         | > Advanced   cache project, history off, no run log        |
|                                                         | ---------------------------------------------------------- |
|                                                         | jccs check --no-history --no-log --changed-only :staged    |
|                                                         |   --include 'lib/**' --fail-on major                       |
|                                                         |   -S functions number_of_lines max_lines 25        y copy  |
|                                                         | [ Run F5 ]  [ Save preset ^S ]  [ Reset F9 ]  [ Write ^W ] |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
|                                                         |                                                            |
+---------------------------------------------------------+------------------------------------------------------------+
| Run settings changed: r or F5 runs the check with them                                                               |
| F5 run  F2 presets  ^S save preset  F8 reset field  F9 reset all  ^W write to config  y copy  Esc close              |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24, full width:

```text
+- jccs -- ~/epitech/my_ls -- FAILED 12 --------------------------------- [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+------------------------------------------------------------------------------+
| Run settings  3 differ          Preset [ Staged files (modified)   v ]       |
| v Scope    (o) Changed since [ :staged        ] Pick  12 files          *    |
|            ( ) Whole  ( ) Paths  ( ) From a list    Limit [ src/      ]      |
| > Files      include +1, exclude +0                                       *  |
| > Rules      every enabled rule (87)                                         |
| > Overrides  1                                                            *  |
| v Outcome  Fail on [ major v ] config minor *  Strict [ ]  Max errors [ 0 ]  |
|            Current report with these settings: FAILED, 5 counted             |
| > Display    min info, flat                                                  |
| > Advanced   cache project, history off, no run log                          |
| jccs check --no-history --no-log --changed-only :staged --include 'lib/**'   |
|   --fail-on major -S functions number_of_lines max_lines 25         y copy   |
| [ Run F5 ] [ Save preset ^S ] [ Reset F9 ] [ Write ^W ]                      |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| Run settings changed: r runs the check with them                             |
| F5 run  F2 presets  ^S save  F9 reset  ^W write  Esc close                   |
+------------------------------------------------------------------------------+
```

### 3.1 Scope

| Mode              | Control                                                                                                                | Flag                         |
|-------------------|------------------------------------------------------------------------------------------------------------------------|------------------------------|
| Whole project     | -                                                                                                                      | none                         |
| Paths             | List editor; `a` adds with `FilePickerModal` (multi-select, files and directories, rooted at the project), `d` removes | `PATH ...`                   |
| Changed since     | Ref field with completion, `Pick` opens the ref list, count of changed files                                           | `--changed-only`             |
| Paths from a list | `Paste` (text area, one path per line) or `Load` (file picker), `NUL-separated` toggle, count                          | `--stdin-filelist`, `--null` |

- `Changed since` and `Paths from a list` show the field `Limit to paths` (list editor): positional PATHs that
  intersect with the changed files or the list (K6, W11).
- The ref list (`ChoiceModal`) holds, in this order: `:staged` (`files in the index`), `HEAD` (`uncommitted
  changes`), local branches by last commit date, the 20 newest tags, remote branches. A typed ref is validated with
  `sources/integrations/git/repository.py:verify_ref` in a `read` job, 300 ms after the last keystroke; the count
  comes from `changed_files` in the same job. Outside a git repository the mode is disabled, tooltip
  `Not a git repository`.
- Paths of `Paths` and of a list must exist inside the project; a missing or outside path is a row error
  (`does not exist`, `outside the project`) and disables `Run`, with the button `Remove missing`. Paths are stored
  project-relative.
- Context menus set the scope directly (plan 01 section 7): `Check only this file` (file row, File screen) sets
  `Paths` to that file and runs; `Check changed files` (palette) sets `Changed since HEAD` and runs.

### 3.2 Files

- Two list editors, `Include globs` and `Exclude globs`. Above each, the configuration list, read-only
  (`From [jccs] include: src/**`). The run globs are added to it (`CheckOptions.include`, `exclude`); removing a
  configuration glob is done in Project > Configuration (plan 08).
- Glob syntax is the one of `docs/reference/configuration-file.md`; an empty entry is refused.
- A preview line `38 of 42 files analysed` is computed in a `read` job (discovery and glob match, no analysis), 300 ms
  after the last change.

### 3.3 Rules

- Ruleset (3.0.0, plan 22): one field per checked language, a choice among the rulesets of that language
  (`epitech`, `linux`, `gnu` for C), default the configuration value; a change gives `--ruleset <language>=<set>`
  and is an analysis setting (the report becomes stale). The rule tree below follows the chosen set.
- Toggle `Only these rules`. Off: the configuration decides the active rules. On: a tree of categories and rules (code,
  title, tags `off` for a rule disabled in the configuration, `preview`, `custom`, `addon:<name>` in 3.0.0) with
  tri-state check boxes.
- `Space` toggles, `/` searches (code, id, title), `+` selects all, `-` selects none. A whole category becomes
  `-R <category> '*'`; other selections become `-R <category> <rule>` pairs (3.0.0: qualified selectors
  `jccs:epitech/<category>/*` and rule codes, SET-04).
- The count line says `12 of 87 rules`. Selecting a rule the configuration disables runs it: `-R` replaces the
  enabled set (plan 02 section 4.2); the row says `disabled in the config, runs with --only`.
- Shortcuts that fill it: `Check only this rule` (finding and rule context menus) sets `Only these rules` to that rule
  and runs; `Only rules of the shown findings` (button) selects the rules of the rows Findings shows.

### 3.4 Overrides

- A table of rows `Rule`, `Argument`, `Value`, `Config / default`. `a` adds a row, `d` deletes it, `Enter` edits a
  cell. `Rule` completes from the catalog, `Argument` is a select of the arguments of the rule, `Value` is validated
  with the `ArgumentSpec` of the argument (same validator as the Rules editor, plan 06).
- Overrides apply to runs only; `Write to configuration` moves them to `[rule:<id>]` (section 2.8).

### 3.5 Outcome

- `Fail on`: select `info`, `minor`, `major`, `fatal`, with `config: <value>`.
- `Strict`: check box; on, it locks `Fail on` at `info` (K8).
- `Max errors`: integer >= 0.
- `Limits`: read-only line from `[limits]` (`Limits (Epitech TA): fatal 0, major 0, minor 3`), or `No limits set`,
  with the link `Edit in Project > Configuration`; limits are configuration only (CFG-14, CFG-20).
- Preview: `Current report with these settings: FAILED, 5 counted`, computed on the current report with
  `sources/engine/outcome.py:describe_outcome` in the event loop (no analysis, UIK-28). The preview is hidden when the
  report is stale for another reason (scope, files, rules).

### 3.6 Display

The display fields of section 2.1, shared with Findings: a change in one place shows in the other at once. `Min
severity` (select), `Since last` (toggle), `Group by` (select), `Top` (integer, enabled in group modes), `Explain in
exports` (toggle, `config: <value>`), `Summary only` (toggle).

### 3.7 Advanced

| Control                     | Values                                       | Notes                                                                                                                                                                                   |
|-----------------------------|----------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Cache                       | `Project cache`, `Directory` (picker), `Off` | A relative directory is relative to the project root, the working directory of UI jobs (UIJ-03)                                                                                         |
| Record in history           | check box, off                               | Disabled with the reason when `[jccs] history = false` in either file, or without a global directory; a recorded full run becomes the `--since-last` reference and the `stats` snapshot |
| Write a run log             | check box, off                               | `.JCCS/logs/`, same file as `check` (UIK-10)                                                                                                                                            |
| Log format                  | `JAR-LOG`, `JSON`                            | `-j`                                                                                                                                                                                    |
| Open the log after each run | check box                                    | `--show-log`: opens System > Logs on the file (plan 09)                                                                                                                                 |
| Trace                       | `Off`, `Verbose`, `Super verbose`            | Trace lines in the job log (Jobs panel), the text `check -V` writes on stderr                                                                                                           |
| Configuration file          | read-only path                               | `Change...` opens Project > Configuration (plan 08)                                                                                                                                     |
| Baseline                    | disabled                                     | `Not available yet: baselines need plan 06 (CLI-17)`                                                                                                                                    |
| Parallel workers            | `auto` or an integer >= 1                    | `-p`, `--parallel` (3.3.0), only when set; never makes the report stale (the worker count never changes the result)                                                                     |
| Timeout                     | absent                                       | Console-only since 3.6.0: a time budget of CI runs; a run of the UI is cancelled instead                                                                                                |

The trace lines are built from the report by the functions `run_check` uses (`describe_cache`, the timing laps, the
outcome reason), so the job log equals the stderr of the equivalent command line at that level, colours removed.

### 3.8 Keys and mouse

| Key                | Action                                                      |
|--------------------|-------------------------------------------------------------|
| `Tab`, `Shift+Tab` | Next, previous field                                        |
| `Enter`            | Open or close a section header; edit a field; open a picker |
| `Space`            | Toggle a check box or a radio button                        |
| `F5`               | Run with these settings; the panel stays open               |
| `F2`               | Presets menu                                                |
| `Ctrl+S`           | Save as preset                                              |
| `F8`, `F9`         | Reset the focused field, reset every field                  |
| `Ctrl+W`           | Write to configuration                                      |
| `y`                | Copy the equivalent command line (outside text fields)      |
| `Escape`, `R`      | Close                                                       |

Mouse: click a header to fold it, a field to edit it, `[reset]` to reset a row, a button to run it; click the command
line to copy it. Hover a disabled control shows why it is disabled.

## 4. Overview

Default focus: the quick actions row. At 120x40:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- limits: rejected --------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+-------------------------------------+---------------------------------------+----------------------------------------+
|  FAILED                             |  Score  87 / 100   B                  |  Limits (Epitech TA)      REJECTED     |
|  12 findings >= minor exceed        |  [###################-----]  strict   |   fatal   0 / 0    ok                  |
|  max_errors 0                       |  density 1.5 per kLOC                 |   major   5 / 0    over   [#####]      |
|  limits: Epitech TA rejects         |  trend +4 since 2026-11-30            |   minor  12 / 3    over   [#####]      |
+----------------------------------------------------------------------------------------------------------------------+
|  FATAL 0     MAJOR 5     MINOR 12    INFO 3      REVIEW 2    HIDDEN 0    NEW 3       FIXED 1                         |
|  counted     counted     counted     shown       manual 2    below info  since #412  since #412                      |
+----------------------------------------------------------------------------------------------------------------------+
|  Counted over the last 30 runs                                                    run #412 2026-12-08 18:02          |
|  ▁▂▂▃▃▃▅▅▆▆▆▇▇▇▇▆▆▆▅▅▅▄▄▃▃▃▂▂▂▂                                                                                      |
+----------------------------------------------------------+-----------------------------------------------------------+
|  Top rules                               counted         |  Top files                                   counted      |
|   C-L3  Spaces                         5                 |   src/parse.c                                 6           |
|   C-F4  Number of lines                3                 |   src/main.c                                  3           |
|   C-G7  Trailing spaces                2                 |   include/my.h                                2           |
|   C-L2  Indentation                    1                 |   src/utils.c                                 1           |
|   C-O3  Coherence of files             1                 |                                                           |
+----------------------------------------------------------+-----------------------------------------------------------+
|  Last run                                                |  Scope and settings                                       |
|   run #3   10:12:04   0.42 s                             |   whole project, 42 files analysed, 0 skipped             |
|   cache: 40 of 42 files reused                           |   .JCCS/.jccs.ini, 87 active rules                        |
|   not recorded in history                                |   3 run settings differ from the config (R)               |
|   new since run #412 (last full run)                     |   min severity info, since-last off                       |
+----------------------------------------------------------------------------------------------------------------------+
|  [ r Run ]  [ R Options ]  [ f Fix 14 safe fixes ]  [ X Export ]  [ w Live ]  [ E Explain C-L3 ]                     |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
+----------------------------------------------------------------------------------------------------------------------+
| 3 new findings: C-L3 x2, C-F4                                                                                        |
| r run  R options  f fix all safe  X export  w live  Tab next tile  Enter open  ? help                                |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24 the trend chart and the last-run box shrink to one line each:

```text
+- jccs -- ~/epitech/my_ls -- FAILED 12 --------------------------------- [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+--------------------------------------+---------------------------------------+
| FAILED  12 counted > 0               | Score 87 / 100  B   density 1.5       |
| Limits Epitech TA: REJECTED          | trend +4 since 2026-11-30             |
|  fatal 0/0 ok  major 5/0 over        |                                       |
|  minor 12/3 over                     |                                       |
+------------------------------------------------------------------------------+
| FATAL 0  MAJOR 5  MINOR 12  INFO 3  REVIEW 2  HIDDEN 0  NEW 3  FIXED 1       |
+--------------------------------------+---------------------------------------+
| Top rules                            | Top files                             |
|  C-L3  Spaces              5         |  src/parse.c                    6     |
|  C-F4  Number of lines     3         |  src/main.c                     3     |
|  C-G7  Trailing spaces     2         |  include/my.h                   2     |
+------------------------------------------------------------------------------+
| run #3 10:12:04 0.42 s  whole project  42 files  3 settings differ (R)       |
| [ r Run ] [ f Fix 14 ] [ X Export ] [ w Live ]                               |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| 3 new findings: C-L3 x2, C-F4                                                |
| r run  R options  f fix  X export  w live  ? help                            |
+------------------------------------------------------------------------------+
```

| Part               | Content                                                                                           | Click or `Enter`                      |
|--------------------|---------------------------------------------------------------------------------------------------|---------------------------------------|
| Verdict            | `PASSED` or `FAILED`, outcome reason (`Outcome.reason`), limits sentence (`limits_sentence`)      | Findings, counted rows                |
| Score              | Score, grade, gauge, density, trend since the reference (plan 13), `strict` when on               | Insights > Score                      |
| Limits             | One row per limited severity: findings / tolerated, `ok` or `over`, bar; `ACCEPTED` or `REJECTED` | Project > Configuration at `[limits]` |
| Severity tiles     | FATAL, MAJOR, MINOR, INFO, REVIEW, HIDDEN, NEW, FIXED (below)                                     | Findings filtered on the tile         |
| Trend              | Counted over the last 30 recorded runs (plan 17 section 5.2)                                      | Insights > History                    |
| Top rules          | 5 rules with most counted findings, code, title, count                                            | Findings filtered on the rule         |
| Top files          | 5 files with most counted findings                                                                | File screen of the file               |
| Last run           | Run number, time, duration, cache reuse (`describe_cache`), recorded or not, since-last reference | Jobs panel                            |
| Scope and settings | Scope, files analysed and skipped, configuration file, active rules, settings that differ         | Run panel                             |
| Quick actions      | `r Run`, `R Options`, `f Fix N safe fixes`, `X Export`, `w Live`, `E Explain <top rule>`          | the action                            |

- Severity tiles: FATAL, MAJOR, MINOR and INFO show their count and `counted` when the severity is at or above
  `fail_on`; REVIEW shows the review items with their `manual` and `heuristic` counts; HIDDEN counts the
  diagnostics hidden by `min_severity`; NEW and FIXED give the since-last counts and the reference run (section 5.4).
  A click filters Findings on the tile; NEW turns `since_last` on; FIXED is not clickable (its rows are gone), its
  tooltip says `N findings of run #412 are gone`.
- `f Fix N safe fixes` is hidden when the report has no safe fix.
- The limits panel and the verdict use the same `LimitsVerdict` as `check` (`judge_limits`, `ratios`), so the counts
  equal the text line of plan 08 section 9.1. No information is given by colour only: `ok`, `over`, `counted` are
  words (UI-12).
- `f` keeps plan 17: `ConfirmModal` `Write 14 safe fixes to 5 files? A journal is kept (jccs check --rollback).`
  with a second button `Review first`, which opens Fixes > Session instead (UIK-18). The write is the `--fix` path
  through the fix session with every fix accepted (section 7.1).

Keys: `r`, `R`, `w`, `E` global; `f` fix all safe; `X` export (section 5.10); `Tab` moves between tiles, panels and
buttons, `Enter` opens the focused one.

## 5. Findings

Default focus: the table. At 120x40, flat:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- limits: rejected --------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| [F] [M] [m] [i] [review]  min: info  rule: ________  category: ________  path: src/____  fix: any  search: _______   |
| group: flat   top: -   [ ] new since last (run #412)                                                 1 marked        |
+----------------------------------------------------------------------------------------------------------------------+
| Mk Live Sev     Code        Location            Message                                          Fix   New   Cnt     |
|>        MAJOR   C-F4        src/parse.c:12:1    the body of 'parse' is 27 lines long (max 20)          new   yes     |
| m  new  MINOR   C-L3:comma  src/parse.c:40:9    no space before a comma and one space after it   safe  new   yes     |
|         MINOR   C-G7        src/main.c:3:18     trailing space(s)                                safe        yes     |
|         MINOR   C-L2        src/main.c:20:1     indentation is not a multiple of 4               safe        yes     |
|         INFO    C-G1        src/utils.c:1:1     file header is missing the project name                              |
|         REVIEW  C-O3        include/my.h:1:1    file mixes unrelated functions (to review)                           |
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
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                      14 of 17 shown  0 hidden below info  3 filtered |
+----------------------------------------------------------------------------------------------------------------------+
| why: A short function does one thing and can be read without scrolling.        no safe fix: move steps into helpers  |
| see: E explain C-F4  (functions/number_of_lines, major, counted because fail-on is minor)                            |
+----------------------------------------------------------------------------------------------------------------------+
| Live run #8: 1 new finding (C-L3 in src/parse.c)                                                                     |
| Enter open  e explain  n new  b group  t top  < > min  m mark  f fix  X export  = summary  x clear  ? help           |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24, grouped by rule with `top 2` and `new` on:

```text
+- jccs -- ~/epitech/my_ls -- FAILED 12 --------------------------------- [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+------------------------------------------------------------------------------+
| [F][M][m][i][rv] min:info  group: rule  top: 2  [x] new  search: ____        |
+------------------------------------------------------------------------------+
|    Sev    Location          Message                               Fix New    |
| v C-L3 layout_inside_a_function_scope/spaces (5 counted)                     |
|>   MINOR  src/parse.c:40:9  no space before a comma and one ...  safe new    |
|    MINOR  src/parse.c:41:12 missing space after keyword          safe new    |
|    MINOR  src/main.c:8:5    missing space after keyword          safe        |
| > C-F4 functions/number_of_lines (3 counted)                                 |
| ... 7 more rules hidden (top 2)                                              |
| > To review (2)                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                  New since run #412: 3 new, 1 fixed          |
+------------------------------------------------------------------------------+
| why: Spaces make the structure of an expression readable.                    |
+------------------------------------------------------------------------------+
| 3 new findings: C-L3 x2, C-F4                                                |
| Enter open  Space fold  b group  t top  n new  X export  ? help              |
+------------------------------------------------------------------------------+
```

### 5.1 Columns

| Column     | Content                                                        | Default          | Drop order when narrow |
|------------|----------------------------------------------------------------|------------------|------------------------|
| `Mk`       | `m` when marked (section 5.8)                                  | shown            | never                  |
| `Live`     | `new` when the row is new in the latest live run (plan 05)     | live             | 5                      |
| `Sev`      | `FATAL`, `MAJOR`, `MINOR`, `INFO`, `REVIEW` (review items)     | shown            | never                  |
| `Code`     | Epitech code, with `:<check>` when the rule has several checks | shown            | never                  |
| `Location` | `path:line:col`                                                | shown            | never                  |
| `Message`  | Diagnostic message, truncated with an ellipsis                 | shown            | truncated last         |
| `Fix`      | `safe` when a safe fix exists                                  | shown            | 4                      |
| `New`      | `new` when not in the since-last reference (section 5.5)       | with a reference | 3                      |
| `Cnt`      | `yes` when the diagnostic counts toward failure                | shown            | 6                      |
| `Rule`     | Rule id (`functions/number_of_lines`)                          | hidden           | 1                      |
| `Category` | Category                                                       | hidden           | 2                      |
| `Language` | Language (3.0.0, only with addons, UI-17)                      | hidden           | 1                      |

- Right-click or `.` on the header row opens the column menu (show, hide, reset widths). Shown columns and widths are
  kept per project (UIN-08).
- Click a header sorts by it, a second click reverses (plan 17); `s` and `S` cycle and reverse (plan 01 section
  3.2). Default order: severity (fatal first), then path, line, column.
- The full message, the rule title and the counted reason are in the tooltip and the detail line (UI-12).

### 5.2 Filter bar

| Filter       | Control                                                   | Key       | Kind          |
|--------------|-----------------------------------------------------------|-----------|---------------|
| Severity     | Toggles `F`, `M`, `W`, `i` (fatal, major, minor, info)    | `F M W i` | view          |
| Suppressed   | Toggle `suppressed <n>`, hidden while the report has none | `u`       | view          |
| Review       | Toggle `review`                                           | `v`       | view          |
| Min severity | Select `min: <level>`                                     | `<`, `>`  | display (2.1) |
| Rule         | Field, completion from the catalog, comma-separated codes | -         | view          |
| Category     | Field, completion                                         | -         | view          |
| Path         | Field, prefix or glob                                     | -         | view          |
| Language     | Select (3.0.0, only with addons, UI-17)                   | -         | view          |
| Fix          | Select `any`, `safe`, `none`                              | -         | view          |
| Search       | Field: message, code, path; substring, case-insensitive   | `/`       | view          |
| New          | Toggle `new since last`                                   | `n`       | display       |

- View filters combine with AND, re-filter 150 ms after the last keystroke, and run no check (plan 17 section 5.3).
  They are UI-only: exports in `Report` mode ignore them (section 5.10).
- `x` clears the view filters and `new`; it keeps `min_severity` (a run-wide display setting).
- The count line: `14 of 17 shown  0 hidden below info  3 filtered`. `hidden` counts `min_severity`, `filtered` the
  view filters.
- Language filter, 3.0.0: present only when the project enables addons; its values are the languages of the report
  (plan 18). Without addons the bar is unchanged (ADD-13).

### 5.3 Minimum severity

The minimum severity is the `--min-severity` of the command line, applied live (UIK-11, supersedes plan 17 section
5.3 "`--min-severity` does not exist in the UI"):

- `<` lowers it, `>` raises it; the select in the bar and the run panel do the same.
- Semantics are those of `sources/engine/api.py:hide_below`: every diagnostic below the level is hidden, counted ones
  included (since 3.3.0; before, the level was lowered to `fail_on` and the select showed `min: major (minor:
  fail-on)`); internal `jccs/*` diagnostics are never hidden.
- The UI default is `info`, so every diagnostic is shown on first open, as plan 17 intended; the equivalent command
  line carries `--min-severity info`.
- The severity toggles `F M W i` stay as view filters on top of it (UIK-12): `min` decides what the report shows and
  exports, the toggles what the table lists. The minor toggle is `W` because `m` marks rows (UIK-17).

### 5.4 Since last run

- `n` toggles `since_last`: the table keeps the diagnostics whose fingerprint is not in the reference.
- Reference: the snapshot of the last recorded full run of the project (`read_reference`, plan 13), read before each
  run, as `check` reads it before the analysis (UIK-13). UI runs are not recorded by default (UI-06), so the reference
  stays the last full `jccs check` run; a UI run recorded with `Record in history` becomes the next reference.
- The `New` column shows `new` on every row not in the reference whenever a reference exists, toggle on or off.
- A one-line banner above the table states the reference when the toggle is on:

| Case                          | Banner                                                                                        |
|-------------------------------|-----------------------------------------------------------------------------------------------|
| Reference found               | `New since run #412 (2026-12-08 18:02, jccs 2.2.0): 3 new, 1 fixed`                           |
| No previous full run          | `No previous full run: every finding is new.`                                                 |
| Different rule selection      | adds `The reference used a different rule selection: new and fixed may include rule changes.` |
| Partial run (scope not whole) | adds `Fixed counts only the analysed files.`                                                  |

- `New` and `Fixed` count the severities shown by `min_severity` (K25), with `compare_since_last` on the report
  filtered by `hide_below`, as `check` does.
- `new since last` (this section) and the `Live` column (new since the previous live run, plan 05) are different
  references and never share a column.

### 5.5 Group by and top

- `b` cycles `flat`, `file`, `rule`, `severity`; the `Group` select of the bar and the run panel do the same. The UI
  default is `flat` (a sortable table); text exports without a group mode use `[jccs] group_by` (section 5.10)
  (UIK-14).
- Group modes show a grouped table: one header row per group, then its rows. Header text and order follow plan 08
  section 4.4: `file` in natural path order with header `<path> (<n>)`; `rule` by most findings, then code, header
  `<code> <rule id> (<n>)`; `severity` in the order fatal, major, minor, info. The count is followed by
  `counted` when every row of the group counts.
- Review items form one last group `To review (<n>)`, flat inside, in every group mode (the text renderer groups them
  again; the table keeps one group to stay readable).
- Folding: `Space` or `Enter` on a header toggles it; `Left` folds the group of the selected row and moves to its
  header; `Right` unfolds; `z` folds every group, `Z` unfolds every group; click a header toggles it. Folded groups
  are kept by group key across reports and live runs.
- `s` sorts the rows inside each group; groups keep the order above.
- `t` sets `top`: `InputModal` (integer >= 1, empty for all), also in the bar and the run panel. It keeps the `N`
  largest groups ranked as plan 08 section 4.5 (counted findings, then review items, then name) and adds a last row
  `... 7 more rules hidden (top 2)`; clicking it, or `Enter` on it, clears `top`. In `flat` mode `top` is disabled,
  tooltip `Top needs a group mode`.
- The count line still counts every shown diagnostic, hidden groups included (plan 08 section 4.5).

### 5.6 Detail line and explanations

- The two lines under the table describe the selected row: `why: <lead of the rationale>` and the fix state
  (`safe fix: f fixes it`, `no safe fix: <advice>`) on the first line; `see: E explain <code>` with the rule id, the
  severity and the counted reason (`counted because fail-on is minor`) on the second (plan 15 texts).
- The detail line is always shown in the UI. The `--explain` flag only changes exports, through `Explain in exports`
  (run panel, export dialog), default `[jccs] explain`.
- `e` or `E` opens the Explain viewer on the selected code (plan 06); double-click on the code cell does the same.
- Rules without a rationale show their summary (plan 17 TODO on rationales).

### 5.7 Summary view

`=` switches the table to the summary view, the content of `--summary-only`: totals per severity (shown, counted,
hidden), review items, files analysed and skipped, then a per-rule table (code, title, worst severity, findings,
counted) and a per-file table (path, findings, counted), both sortable. `=` again, or `Escape`, returns to the table.
Clicking a rule or file row returns to the table filtered on it (UIK-16).

### 5.8 Multi-select

- `m` marks or unmarks the row, `Ctrl+A` marks every shown row, `Escape` clears the marks first (a second `Escape`
  leaves the tab). Mouse: `Ctrl+click` marks a row, `Shift+click` marks the range from the last marked row; terminals
  that do not report modifiers keep the keys.
- With marks, the detail line becomes the action bar: `3 marked: f fix 2 safe  y copy locations  X export marked
  e explain  . more`.

| Action                              | Effect                                                                                                              | Job            |
|-------------------------------------|---------------------------------------------------------------------------------------------------------------------|----------------|
| Fix marked (`f`)                    | `DiffPreviewModal` of the safe fixes of the marked rows (per hunk), then the write of section 7.4                   | `fix` (write)  |
| Copy locations (`y`)                | `path:line:col` lines                                                                                               | -              |
| Copy rows (`Y`)                     | One text line per row, as the flat text layout                                                                      | -              |
| Export marked (`X`)                 | Export dialog with `Rows: Marked rows` (section 5.10)                                                               | `export`       |
| Explain (`e`)                       | Explain viewer with the codes of the marked rows as tabs                                                            | -              |
| Filter to these rules               | Rule filter set to their codes                                                                                      | -              |
| Check only these files              | Run settings scope `Paths` set to their files, then a run                                                           | `check`        |
| Disable these rules for these files | `[override:<path>] disable = <rules>` per file, `DiffPreviewModal`, write (answers plan 17 open question 3, UIK-26) | `config-write` |

`f` without marks fixes the selected row: `DiffPreviewModal` of its fix alone; on a row without safe fix it does
nothing and the footer says `No safe fix for C-F4`.

### 5.9 Keys and mouse

| Key           | Action                            | Key      | Action                               |
|---------------|-----------------------------------|----------|--------------------------------------|
| `Enter`       | File screen at the row            | `e`      | Explain the selected code            |
| `F M W i`     | Severity toggles                  | `v`      | Review toggle                        |
| `u`           | Suppressed toggle (3.5.0)         |          |                                      |
| `<`, `>`      | Lower, raise the minimum severity | `n`      | Since-last toggle                    |
| `b`           | Cycle group mode                  | `t`      | Top N                                |
| `Space`       | Fold a group header               | `z`, `Z` | Fold, unfold every group             |
| `m`, `Ctrl+A` | Mark, mark all shown              | `f`      | Fix the selection or the marked rows |
| `X`           | Export dialog                     | `=`      | Summary view                         |
| `x`           | Clear view filters                | `/`      | Search field                         |
| `y`, `Y`      | Copy location, copy row           | `.`      | Context menu                         |

Mouse: double-click a row opens the File screen; click a header sorts; click a group header folds it; right-click a
row or header opens its context menu; hover a code cell shows the rule title and the rationale lead (plan 17).

### 5.10 Export dialog

`X` (Findings, Overview), the palette entry `Export report`, or a context menu opens `ExportModal` (UIK-15):

```text
+- Export report -------------------------------------------------------------------------- Esc -+
| Targets                                                                                        |
|   Format      Path                                                     Exists                  |
| > [ sarif v ] [ jccs.sarif                                     ] ...      yes                  |
|   [ html  v ] [ .JCCS/report.html                              ] ...      no                   |
|   a add target  d remove target                                                                |
+------------------------------------------------------------------------------------------------+
| Rows          (o) Report, as jccs check   ( ) Rows shown (14)   ( ) Marked rows (1)            |
| Applied       min severity info, since-last off (Findings)                                     |
| Content       [ ] Summary only                [x] Explanations   (sarif, html)                 |
| Text layout   group [ file v ]  top [   ]     disabled: no text target                         |
| GitHub        max annotations [   ]           disabled: no github target                       |
+------------------------------------------------------------------------------------------------+
| jccs check --no-history --min-severity info --explain --report sarif:jccs.sarif                |
|   --report html:.JCCS/report.html                                                    y copy    |
| The report predates no change: it matches the files on disk.                                   |
+------------------------------------------------------------------------------------------------+
| [ Export  Ctrl+S ]   [ Copy to clipboard ]   [ Cancel ]                                        |
+------------------------------------------------------------------------------------------------+
```

| Control      | Values                                                                                                                                                            | Flag                             |
|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------|
| Targets      | Rows of format (`text`, `json`, `junit`, `sarif`, `github`, `html`) and path; `a` adds, `d` removes                                                               | `--report FORMAT:PATH`           |
| Path         | Field and `...` (`FilePickerModal`); default `jccs-report.<ext>` in the project root                                                                              | -                                |
| Rows         | `Report, as jccs check` (default), `Rows shown`, `Marked rows`                                                                                                    | -                                |
| Applied      | Read-only: `min_severity` and `since_last` of the Findings tab                                                                                                    | `--min-severity`, `--since-last` |
| Summary only | Check box                                                                                                                                                         | `--summary-only`                 |
| Explanations | Check box, default `[jccs] explain`; disabled for junit and github (`ignored by this format`)                                                                     | `--explain`                      |
| Text layout  | Group (`file`, `rule`, `severity`, default the Findings mode or `[jccs] group_by`) and top; enabled only with a text target and without `Summary only` (K20, K21) | `--group-by`, `--top`            |
| GitHub       | Max annotations (integer >= 0, empty for unlimited); enabled only with a github target                                                                            | `--max-annotations`              |

- One export writes every target. Rendering is `sources/outputs/registry.py:render_report` and writing
  `sources/outputs/report.py:write_atomically` (plan 02 UIJ table), in one `export` job (free group).
- Two targets on the same path, or a path that is a directory, is a row error (K9). An existing file asks
  `Replace 1 existing file? jccs.sarif` (`ConfirmModal`, primary `Replace`).
- `Report, as jccs check` renders the current report through the display pipeline of plan 08 section 4.1; the dialog
  shows the equivalent command line (`jccs check --no-history <run settings> --report ...`), which gives the same
  files for the same tree, except time fields. `Rows shown` and `Marked rows` render a report restricted to those
  diagnostics with the same renderer; they have no command-line equivalent and the dialog says so.
- `Copy to clipboard` (one text, json or github target, at most 1 MB; native clipboard tool, then OSC 52) copies
  instead of writing.
- With a stale report (section 8) the dialog shows `The report predates <reason>. F5 runs the check first.` and a
  `Run and export` button that runs the check, then exports.
- Result: toast `Report written: jccs.sarif (sarif, 14 findings)` with the action `Copy path`; with several targets
  `3 reports written`. A failed write is an error toast and an `ErrorModal` with the path and the reason; the other
  targets are still written (plan 08 section 11).
- `Ctrl+S` exports, `Escape` cancels. The last targets are kept per project for the session.

## 6. File screen

Opened by `Enter` on a finding, a top file, the palette `Open file:`, a context menu `Open`, or `o` in Fixes. It
replaces the tab content and `q` returns to the opener. Default focus: the diagnostics list.

At 120x40 (two panes; 160 columns or more show source, diagnostics and explanation side by side, plan 17 section
6.1):

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- src/parse.c -- 4 findings, 2 safe fixes ------------------------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+------------------------------------------------------------+---------------------------------------------------------+
| src/parse.c  4 findings  2 safe  line 12 of 88             | Diagnostics                         2 of 4  filters off |
+------------------------------------------------------------+---------------------------------------------------------+
|   10      }                                                |>12:1   MAJOR  C-F4  body of 'parse' is 27 lines  new    |
|   11                                                       | 40:9   MINOR  C-L3  space before a comma    safe new    |
|   12 M *  int parse(char const *line)                      | 41:18  MINOR  C-G7  trailing space(s)       safe        |
|   13      {                                                | 70:1   INFO   C-G1  header misses the project           |
|   14          char *token = NULL;                          |                                                         |
|  ...                                                       |                                                         |
|   40 m+*      add(a , b);                                  |                                                         |
|   41 m+       return 0;                                    |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |                                                         |
|                                                            |---------------------------------------------------------|
|                                                            | Why  C-F4 Number of lines (functions/number_of_lines)   |
|                                                            | A short function does one thing and can be read without |
|                                                            | scrolling.                                              |
|                                                            | Advice: move steps into helper functions.               |
|                                                            | Fix: no safe fix.                                       |
|                                                            | E full explanation  y copy location                     |
+------------------------------------------------------------+---------------------------------------------------------+
| File changed on disk since the last check: r re-runs it                                                              |
| n N next/prev  f fix preview  . menu  o editor  e explain  ^G line  { } file  / search  q back                       |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24 the panes stack; `Tab` cycles source, diagnostics and why:

```text
+- jccs -- src/parse.c -- 4 findings ------------------------------------ [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+------------------------------------------------------------------------------+
| src/parse.c  4 findings  2 safe            [ source | diagnostics | why ]    |
+------------------------------------------------------------------------------+
|   10      }                                                                  |
|   11                                                                         |
|   12 M *  int parse(char const *line)                                        |
|   13      {                                                                  |
|  ...                                                                         |
|   40 m+*      add(a , b);                                                    |
|   41 m+       return 0;                                                      |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| >12:1 MAJOR C-F4 body of 'parse' is 27 lines long (max 20)           new     |
| why: A short function does one thing and can be read without scrolling.      |
+------------------------------------------------------------------------------+
|                                                                              |
| n N next  f fix  o editor  e why  Tab pane  q back                           |
+------------------------------------------------------------------------------+
```

### 6.1 Source and gutter

- `SourceView` (plan 17): read-only, syntax colouring, lazy rendering. The gutter has the line number and three
  one-character cells: the highest severity of the line (`F`, `M`, `m`, `i`, `?` for a review item), `+` when a safe
  fix exists on the line, `*` when a diagnostic of the line is new since last (section 5.4) (UIK-19).
- The selected diagnostic is underlined from its column to its end column (or the end of the line); other diagnostics
  of the line are listed in the tooltip of the gutter.
- A file that is not valid UTF-8 or holds a NUL byte is not shown: the source pane says
  `Not shown: the file is not valid UTF-8. Its diagnostics are listed.` (the same files the fix engine refuses, plan 07
  section 7).

### 6.2 Diagnostics and explanation

- The diagnostics list shows every diagnostic of the file kept by `min_severity`, in line order, with `safe` and `new`
  tags. Rows that the Findings view filters hide are listed with the tag `filtered`; `a` toggles `Apply Findings
  filters`, which hides them.
- The why pane shows the rule title, the rationale, the advice, the fix state and `E full explanation`. It follows the
  selected diagnostic.

### 6.3 Fixes from the File screen

- `f`: `DiffPreviewModal` of every safe fix of the file, one hunk per fix, `y` / `n` per hunk, `a` accept all
  remaining (plan 17 section 5.4). Closing with at least one accepted hunk asks
  `Write 3 fixes to src/parse.c? A journal is kept (jccs check --rollback).`; then the write of section 7.4 with a
  session restricted to the file.
- `.` on a diagnostic with a safe fix, entry `Fix this`: the same modal with that fix alone.
- `Keep a journal` follows the Fixes tab check box (section 7.4); without a journal the question says so.

### 6.4 Open in an editor

- `o` suspends the app (`App.suspend`, UI-16) and runs `$VISUAL`, else `$EDITOR`, split with `shlex.split`, never
  through a shell. Editors known to accept `+<line>` (`vi`, `vim`, `nvim`, `nano`, `emacs`, `micro`, `kak`, `hx`)
  get `+<line> <path>`; others get `<path>`.
- Neither variable set: `ErrorModal` `Set $VISUAL or $EDITOR to open files from jccs ui.`; editor not found:
  `ErrorModal` with the command and the reason.
- On return: in live mode the poller sees the change (plan 05); otherwise a check runs (plan 17).

### 6.5 Changes on disk

- While the File screen is shown, the file is stat-ed every second and when the app regains focus; a different
  `(st_mtime_ns, st_size)` from the one of the report means a change (UIK-19).
- Changed: banner `File changed on disk since the last check: r re-runs it` (live mode: `File changed: a live run
  follows`). The source is re-read and shown; markers keep their lines, dimmed and tagged `stale` until the next run.
- Deleted: banner `File deleted from disk`; the last source stays shown, fixes are disabled, `q` returns.
- Unreadable when opening (permissions): `ErrorModal`, back to the opener (plan 17).

### 6.6 Keys and mouse

| Key                       | Action                                             | Key           | Action                                   |
|---------------------------|----------------------------------------------------|---------------|------------------------------------------|
| `n`, `N`                  | Next, previous diagnostic                          | `f`           | Fix preview of the file                  |
| `e`, `E`                  | Explain the selected code                          | `o`           | Open in the editor at the line           |
| `Ctrl+G`                  | Go to line (`InputModal`)                          | `/`           | Search in the source; `Enter` next match |
| `{`, `}`                  | Previous, next file with findings (Findings order) | `a`           | Apply the Findings filters to the list   |
| `y`, `Y`                  | Copy `path:line:col`, copy the source line         | `.`           | Context menu                             |
| `Ctrl+Left`, `Ctrl+Right` | Move the splitter (plan 17)                        | `q`, `Escape` | Back                                     |

Mouse: click a gutter marker selects the diagnostics of the line; click a diagnostic scrolls the source to it;
double-click a diagnostic opens the Explain viewer; drag the splitter; right-click a line or diagnostic opens its
context menu (`Fix this`, `Explain`, `Copy location`, `Disable this rule for this file`, `Check only this file`).

## 7. Fixes

The Fixes tab (`5`) has two sub-tabs, `Session` and `Journals` (`[` and `]`, UIC-04).

### 7.1 Fix session

`sources/fixers/session.py:FixSession` is the shared API of plan 07 section 12.6 (FIX-11); `check -i` and the UI map
their inputs onto it. The UI needs:

| Member                        | Use                                                                                                                    |
|-------------------------------|------------------------------------------------------------------------------------------------------------------------|
| `FixSession.build(report)`    | Pass-1 candidates of every analysed file: the safe fixes that pass verification alone, sorted by path and start offset |
| `items(path)`                 | Ordered items of a file: fix, `FixKey`, state, pass, hunk text, rejection reason                                       |
| `decide(key, decision)`       | `accept`, `skip` or `pending`; recomputes the file in memory                                                           |
| `decide_file(path, decision)` | Same for every item of a file, later passes included (`a`, `z`)                                                        |
| `decide_all(decision)`        | Same for every file (`A`, `Z`)                                                                                         |
| `diff(accepted_only)`         | Unified diff of the project (`sources/fixers/diff.py:project_diff`)                                                    |
| `apply(backup)`               | Writes the accepted fixes with the journal, as `run_fixes`; returns a `FixRun`                                         |

Item states (UIK-20):

| State      | Mark  | Meaning                                                                              |
|------------|-------|--------------------------------------------------------------------------------------|
| `pending`  | `[ ]` | Not decided; at apply time a pending fix is not written (plan 07 `q` semantics)      |
| `accepted` | `[y]` | Written at apply time                                                                |
| `skipped`  | `[n]` | Not written; never offered again in a later pass of this session (`fix_key`, FIX-12) |
| `rejected` | `[!]` | Refused by verification, alone or with the accepted fixes of its file; reason shown  |

- Accepting a fix recomputes its file in memory, in a `fix` job of the free group (section 9): the accepted fixes of
  the file are applied together with the verification of plan 07 section 6; when the set fails, it is reduced fix by
  fix as `fix_file` does, and the fixes left out become `rejected`. The fixes that the new text enables (pass 2 to
  `MAX_PASSES`) are added under the file as `pending`, tagged `pass N`.
- Decisions can be changed at any time, unlike the forward-only questions of `check -i`. A change recomputes the file
  from its original content with the decisions kept by `FixKey`; items that no longer exist disappear.
- Accepting every fix gives the same files as `jccs check --fix` with the same run settings (plan 07 section 12.1,
  `JT_UI_JCCS_Parity`).
- The session covers the analysed files of the current report (the run scope, plan 07 section 11) and the active rules
  (`--only`); `min_severity`, `since_last` and the view filters of Findings do not limit it.

### 7.2 Session sub-tab

At 120x40:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- limits: rejected --------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Session | Journals                                                                                                   |
| 14 safe fixes in 5 files   6 accepted  2 skipped  5 pending  1 rejected      [x] Keep a journal     [ Apply 6  ^S ]  |
| 2 files have uncommitted git changes: src/main.c, src/parse.c (the journal keeps their originals)                    |
+----------------------------------------------------+-----------------------------------------------------------------+
| v src/parse.c                      3 acc  1 pend   | src/parse.c  fix 2 of 4  C-L3:comma  40:9  pass 1               |
|>   [y] 40:9   C-L3  space before a comma           | no space before a comma and one space after it                  |
|    [ ] 41:18  C-G7  trailing space(s)              |                                                                 |
|    [y] 52:1   C-L2  indentation                    | @@ -39,5 +39,5 @@                                               |
|    [y] 53:1   C-L2  indentation        pass 2      |      int  x = 0;                                                |
| v src/main.c                       2 acc  1 skip   | -    add(a , b);                                                |
|    [y] 3:18   C-G7  trailing space(s)              | +    add(a, b);                                                 |
|    [n] 8:5    C-L3  missing space after keyword    |      return 0;                                                  |
|    [y] 9:1    C-A3  final newline                  |                                                                 |
| > include/my.h                     1 acc           |                                                                 |
| v src/utils.c                      4 pending       |                                                                 |
|    [!] 10:1   C-L4  brace placement   rejected     | Verification: accepted with the fixes above                     |
|        verification: function count changed        |                                                                 |
|    [ ] 22:4   C-L3  spacing                        |                                                                 |
| > lib/list.c                       2 pending       |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
|                                                    |                                                                 |
+----------------------------------------------------+-----------------------------------------------------------------+
|                                                                                                                      |
| y accept  n skip  a accept file  A accept all  z skip file  Z skip all  d diff  D --fix --diff  ^S apply  ? help     |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24 the hunk pane goes under the tree:

```text
+- jccs -- ~/epitech/my_ls -- FAILED 12 --------------------------------- [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+------------------------------------------------------------------------------+
| Session | Journals    6 acc 2 skip 5 pend 1 rej  [x] Journal  [ Apply 6 ^S ] |
+------------------------------------------------------------------------------+
| v src/parse.c                                                 3 acc  1 pend  |
|    [y] 40:9   C-L3  space before a comma                                     |
|>   [ ] 41:18  C-G7  trailing space(s)                                        |
|    [y] 52:1   C-L2  indentation                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
| > src/main.c                                                  2 acc  1 skip  |
+------------------------------------------------------------------------------+
| @@ -41,1 +41,1 @@                                                            |
| -    return 0;                                                               |
| +    return 0;                                                               |
|                                                                              |
+------------------------------------------------------------------------------+
|                                                                              |
| y n accept/skip  a A accept  d diff  ^S apply  ? help                        |
+------------------------------------------------------------------------------+
```

- Left: the tree, one node per file (sorted path order, plan 07 section 12.2) with its counts, then its items in
  offset order; later-pass items follow their file. Right: the hunk of the selected item, 3 lines of context, against
  the in-memory text of its file before that fix (plan 07 section 12.2), with location, code, message and pass.
- Toolbar: totals by state, `Keep a journal` check box, `Apply N` button (disabled when nothing is accepted).
- Dirty files: `sources/subcommands/check/fixing.py:dirty_files` lists the files with uncommitted git changes; the
  line under the toolbar names them (plan 07 section 7, item 7). It is informational.
- The session is built when the tab opens and after each check (section 7.5); building shows a progress line
  `Collecting safe fixes: 12 of 42 files`.

### 7.3 Diff views

- `d`: the diff of the accepted fixes only, what `Apply` writes.
- `D`: the diff of every safe fix of the run settings, the output of `jccs check --fix --diff` with the same settings
  (the view shows that command line). `since_last` has no effect on it (K22).
- Both open the full-screen `DiffView` (plan 17 widget) with `/` search, `{` and `}` to move between files, `y` to
  copy the hunk, and `Ctrl+S` to save the diff as a file (`FilePickerModal`, default `jccs-fixes.diff`, `export`
  job).

### 7.4 Apply

- `Ctrl+S` or `Apply N` opens `ConfirmModal`:

| Journal | Question                                                                  | Default button     |
|---------|---------------------------------------------------------------------------|--------------------|
| kept    | `Write 6 fixes to 3 files? A journal is kept (jccs check --rollback).`    | `Write` (`Enter`)  |
| off     | `Write 6 fixes to 3 files without a journal? JCCS cannot roll them back.` | `Cancel` (`Enter`) |

- Then a `fix` job of the write group runs `FixSession.apply(backup)`: the journal is written before the first file
  (no file written when the journal fails, plan 07 section 9), files are written atomically with the hash guard
  (plan 07 section 8).
- `Keep a journal` maps to `--no-backup` when off. It is on at each start and never persisted; turning it off asks
  `Write fixes without a journal for this session?` (`ConfirmModal`, destructive) (UIK-22).
- Result panel (replaces the hunk pane until the next selection) and toast:

| Result                             | Shown                                                                                                     |
|------------------------------------|-----------------------------------------------------------------------------------------------------------|
| Written                            | Toast `6 fixes written to 3 files (journal 20261209T091204Z-a1b2c3)` with the action `Show journal`       |
| Rejected at the final verification | Items `[!]` with the reason; the `jccs/fix-rejected` diagnostics appear in Findings (plan 17 section 9.1) |
| File modified since it was read    | Warning toast `1 file changed on disk and was not written: src/main.c`; its items stay accepted           |
| Write failure                      | Error toast and `ErrorModal` `cannot rewrite <path>: <reason>`; the other files are written               |
| Journal failure                    | `ErrorModal` with the reason and the hint `Turn off Keep a journal to write without one`; nothing written |

- After the job, a check runs (UIJ-05) and the session is rebuilt from the new report: skipped keys stay skipped,
  the remaining fixes are `pending`.

### 7.5 Stale session

- The session records the report generation and the hash of each file it read. A new report (manual run, live run,
  write) or a changed file makes it stale (UIK-23).
- Without any decision, the session is rebuilt at once.
- With decisions, a banner says `The project changed since this session was built (2 files). b rebuilds it and keeps
  your decisions.`; `b` rebuilds, keeping decisions by `FixKey`.
- `Apply` on a stale session rebuilds the changed files first, then shows the confirmation with the line
  `2 files were rebuilt; 1 new fix is pending and is not written.` The hash guard of the writer stays the last
  safety net.

### 7.6 Mapping of the interactive answers

| `check -i` (plan 07 section 12.3) | Fixes > Session                                                       |
|-----------------------------------|-----------------------------------------------------------------------|
| `y`                               | `y` (or `Space`, `Enter`, click on the mark): accept                  |
| `n`                               | `n`: skip                                                             |
| `a`                               | `a`: accept every pending fix of the file, later passes included      |
| `A`                               | `A`: accept every pending fix of every file                           |
| `q`                               | `Ctrl+S`: apply the accepted fixes; pending ones are not written      |
| `?`                               | `?`: help of the screen                                               |
| Ctrl-C                            | Nothing to undo: nothing is written before `Apply`                    |
| -                                 | `z`, `Z`: skip the rest of the file, skip every pending fix (UI only) |
| -                                 | `u`: back to pending (UI only)                                        |

`q` keeps its shell meaning (back, or quit on a tab root, plan 01), never "apply"; `N` stays the global
notifications key (UIK-21).

Other keys: `j`, `k`, arrows move; `{`, `}` previous and next file; `Right`, `Left` unfold and fold a file node; `o`
opens the File screen at the fix; `b` rebuilds a stale session. Mouse: click a mark cycles `pending`, `accepted`,
`skipped`; click a file node folds it; double-click an item opens the File screen; buttons as labelled.

### 7.7 Journals sub-tab

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 -- limits: rejected --------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Session | Journals                                     The 5 newest journals are kept (jccs check --fix, UI applies) |
+--------------------------------------------------------------+-------------------------------------------------------+
| ID                         Created            Files          | Files of 20261209T091204Z-a1b2c3                      |
|>20261209T091204Z-a1b2c3    today 10:12:04         3  latest  |  src/parse.c     C-L3, C-L2       restorable          |
| 20261208T170233Z-9f00e1    yesterday 18:02        1          |  src/main.c      C-G7, C-A3       edited since        |
| 20261205T080001Z-44d2aa    2026-12-05 09:00       7          |  include/my.h    C-G7             restorable          |
| 20261204T101204Z-0c0c0c    2026-12-04 11:12       2  damaged |                                                       |
|                                                              | 2 restorable, 1 edited since the fix (kept)           |
|                                                              | [ Roll back 2 files  u ]   Enter diff   c copy command|
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
|                                                              |                                                       |
+--------------------------------------------------------------+-------------------------------------------------------+
| Rolled back 2 files; 1 kept (edited since the fix)                                                                   |
| u roll back  Enter diff  y copy ID  c copy command  [ ] sub-tab  ? help                                              |
+----------------------------------------------------------------------------------------------------------------------+
```

- Left: the journals of `.JCCS/fix-journal/` (`sources/fixers/journal.py:list_journals`), newest first: id, creation
  time, number of files, `latest` on the newest, `damaged` when the manifest is missing or invalid.
- Right: the files of the selected journal, their rules and their state, computed in a `read` job on selection:

| State          | Condition (SHA-256 of the current file) | Rollback                    |
|----------------|-----------------------------------------|-----------------------------|
| `restorable`   | equals the recorded after hash          | restored                    |
| `original`     | equals the recorded before hash         | nothing to do (`unchanged`) |
| `edited since` | equals neither                          | kept, reported              |
| `missing`      | the file does not exist                 | kept, reported              |

- `u` or `Roll back N files`: `ConfirmModal` that lists the restorable files and, when there are some, the kept ones:
  `Roll back 2 files from 20261209T091204Z-a1b2c3? 1 file edited since the fix is kept: src/main.c.` Primary
  `Roll back`, `Enter` cancels (destructive, UIN-07). Disabled with `Nothing to restore` when no file is restorable
  (UIK-25, supersedes the `R` key of plan 17 section 5.7: `R` is the global run panel key, UIN-02).
- The `rollback` job (write group) calls `sources/fixers/journal.py:rollback`. Toast `Rolled back 2 files` (info), or
  `Rolled back 2 files; 1 kept (edited since the fix)` (warning: the command line exits 4 in that case). Then a check
  runs (UIJ-05).
- `Enter` on a file opens `DiffView` of the original against the fixed content; `c` copies the command line
  `jccs check --rollback <id>`; `y` copies the id.
- A damaged journal: rollback disabled, selecting it shows its error in the right pane.
- Empty state: `No fix journal. A journal is written each time fixes are applied with Keep a journal on; the 5 newest
  are kept.`

## 8. States

| State                 | Overview                                                                                                                                                        | Findings                                         | File                          | Fixes                            |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------|-------------------------------|----------------------------------|
| No project            | Tab disabled (plan 01 section 2)                                                                                                                                | disabled                                         | -                             | disabled                         |
| First run, loading    | Tiles and panels show a spinner; trend from history                                                                                                             | `Running the first check...` and a spinner       | -                             | `Waiting for the first check...` |
| Running, report shown | Header spinner; data of the previous report stays                                                                                                               | same; rows stay selectable                       | same                          | Session building after the run   |
| Empty (no finding)    | Large `PASSED`, score; top lists `Nothing to fix.`                                                                                                              | `No finding. The project passes.`                | `No finding in this file.`    | `No safe fix to apply.`          |
| Empty by filters      | -                                                                                                                                                               | `No finding matches the filters. x clears them.` | -                             | -                                |
| No file analysed      | `No file analysed. Check the scope and the include globs (R).`                                                                                                  | same                                             | -                             | `No safe fix to apply.`          |
| Stale report          | `(stale)` after the verdict, banner with the reason and `r`                                                                                                     | count line ends with `(stale)`                   | `stale` markers (section 6.5) | Stale session (section 7.5)      |
| Run error             | Error banner: message, hint, `Show log`, `Run doctor`; previous report kept, marked stale                                                                       | same banner                                      | same banner                   | Apply disabled until a good run  |
| Invalid configuration | Banner `Invalid configuration: <loader message>` with `Open configuration` (plan 08); previous report kept, marked stale; `r` gives the same banner until fixed | same banner                                      | same banner                   | Apply disabled                   |
| Write in progress     | `Writing fixes...` in the header                                                                                                                                | same                                             | same                          | Toolbar disabled, progress       |

- Stale reasons, in the banner: `run settings changed`, `files changed on disk` (File screen, live mode),
  `configuration changed` (after a `config-write`, until the check that follows ends), `fixes written`.
- A run error is the `failed` job state (UIJ-01): exit 1, 3 or 4 of the equivalent command line. The previous report
  stays usable and stale (UIK-27). No `ErrorModal` opens by itself; the banner opens it.

## 9. Jobs, locks and reloads

| Action                                    | Kind           | Group                        | Equivalent command line                                                                                    | Reload after (UIJ-05)                     |
|-------------------------------------------|----------------|------------------------------|------------------------------------------------------------------------------------------------------------|-------------------------------------------|
| Run (`r`, `F5`, `Run`)                    | `check`        | `analysis`                   | `jccs check <run settings>`                                                                                | report, Overview, Findings, File, session |
| Ref check and changed-file count          | `read`         | `free`                       | `git rev-parse`, `git diff --name-only` (not jccs)                                                         | panel fields                              |
| Files preview (include, exclude)          | `read`         | `free`                       | -                                                                                                          | panel line                                |
| Export                                    | `export`       | `free`                       | `jccs check ... --report FORMAT:PATH` (Report rows)                                                        | nothing                                   |
| Session build, recompute, diff views      | `fix`          | `analysis`, shared file lock | `jccs check --fix --diff <run settings>` (`D`)                                                             | session                                   |
| Apply (session, File, Findings, Overview) | `fix`          | `write`                      | `jccs check --fix [--no-backup] <run settings>` when every fix is accepted, else `jccs check --fix -i ...` | check, then session, journals             |
| Journal list and file states              | `read`         | `free`                       | -                                                                                                          | journals pane                             |
| Rollback                                  | `rollback`     | `write`                      | `jccs check --rollback <id>`                                                                               | check, journals                           |
| Write to configuration, disable for files | `config-write` | `write`                      | `jccs rule --set ...` for overrides; none for `[jccs]` keys                                                | configuration, catalog, check             |
| Open in editor                            | -              | -                            | -                                                                                                          | check when not live                       |

- Session builds and diff views write nothing: they run in the `analysis` group and share the file lock, like a
  check, so they never read a file a write job is writing (UIK-24, refines the `fix` row of plan 02 section 3, which
  puts every `fix` job in the write group).
- A run cancels the previous run (UI-05); a run started while a write job holds the lock waits for it.
- Apply, rollback and config writes queue behind each other and are never cancelled once started (UIJ-08).

## 10. Confirmations

| Action                              | Modal                                   | Text                                                                                                                    | `Enter`     |
|-------------------------------------|-----------------------------------------|-------------------------------------------------------------------------------------------------------------------------|-------------|
| Reset every run setting             | `ConfirmModal`                          | `Reset 3 run settings to the configuration?`                                                                            | Reset       |
| Replace a preset                    | `ConfirmModal`                          | `Replace preset "<name>"?`                                                                                              | Replace     |
| Delete a preset                     | `ConfirmModal`                          | `Delete preset "<name>"?`                                                                                               | Cancel      |
| Write settings to the configuration | choice, then `DiffPreviewModal`         | fields to write, then the diff of the file                                                                              | Apply       |
| Fix all safe (Overview `f`)         | `ConfirmModal`                          | `Write 14 safe fixes to 5 files? A journal is kept (jccs check --rollback).`, buttons `Write`, `Review first`, `Cancel` | Write       |
| Apply the session                   | `ConfirmModal`                          | section 7.4                                                                                                             | section 7.4 |
| Fix from File, Findings             | `DiffPreviewModal`, then `ConfirmModal` | `Write 3 fixes to src/parse.c? ...`                                                                                     | Write       |
| Turn off the journal                | `ConfirmModal`                          | `Write fixes without a journal for this session?`                                                                       | Cancel      |
| Rollback                            | `ConfirmModal`                          | section 7.7                                                                                                             | Cancel      |
| Replace export files                | `ConfirmModal`                          | `Replace 1 existing file? jccs.sarif`                                                                                   | Replace     |
| Disable rules for files             | `DiffPreviewModal`                      | diff of the configuration file                                                                                          | Apply       |

## 11. Coverage

Every row of `00-coverage.md` section 4.2 owned by this plan, and its control:

| Flag                                    | Control                                                     | Section   |
|-----------------------------------------|-------------------------------------------------------------|-----------|
| `[PATH ...]`, `-r`                      | Scope `Paths`, `Limit to paths`; root from the open project | 3.1       |
| `-e`, `--include`                       | Files: exclude and include globs                            | 3.2       |
| `-R`, `--only`                          | Rules: `Only these rules`                                   | 3.3       |
| `-S`, `--override`                      | Overrides                                                   | 3.4       |
| `-V`, `--super-verbose`                 | Advanced: Trace (job log)                                   | 3.7       |
| `-j`, `--no-log`, `--show-log`          | Advanced: run log, format, open after run                   | 3.7       |
| `-f`, `-o`, `--report`                  | Export dialog targets                                       | 5.10      |
| `--fail-on`, `--strict`, `--max-errors` | Outcome                                                     | 3.5       |
| `--min-severity`                        | Findings `min`, run panel Display                           | 5.3       |
| `--changed-only`                        | Scope `Changed since`, ref picker with `:staged`            | 3.1       |
| `--baseline`, `-p`, `--timeout`         | Baseline disabled; `-p` a field; `--timeout` console-only   | 3.7       |
| `--summary-only`                        | Findings summary view, export option                        | 5.7, 5.10 |
| `--cache`, `--no-cache`                 | Advanced: Cache                                             | 3.7       |
| `--explain`                             | Detail line (always), `Explain in exports`                  | 5.6, 5.10 |
| `--since-last`                          | Findings `n`, Overview NEW tile                             | 5.4       |
| `--group-by`, `--top`                   | Findings group mode and top, export text layout             | 5.5, 5.10 |
| `-i`, `--interactive`                   | Fixes > Session                                             | 7.1, 7.6  |
| `--no-history`                          | Advanced: Record in history                                 | 3.7       |
| `--stdin-filelist`, `--null`            | Scope `Paths from a list`, `NUL-separated`                  | 3.1       |
| `--max-annotations`                     | Export dialog, github targets                               | 5.10      |
| `--fix`, `--diff`, `--no-backup`        | Fixes > Session: Apply, `D`, `Keep a journal`; Overview `f` | 7.3, 7.4  |
| `--rollback`                            | Fixes > Journals: Roll back                                 | 7.7       |

`-c` belongs to plan 08; the console-only flags to UIC-07.

## 12. Decisions

| ID       | Topic              | Decision                                                                                                                                                                                         | Status      |
|----------|--------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIK-01` | Run settings       | `RunSettings` holds every run option; analysis fields mark the report stale, display fields apply at once                                                                                        | implemented |
| `UIK-02` | Equivalent command | Every run, export and fix shows the `jccs check` line that gives the same verdict and files                                                                                                      | implemented |
| `UIK-03` | Persistence        | Run settings persist per project in `state.json`; `record_history` is never restored; restoring warns                                                                                            | implemented |
| `UIK-04` | Run presets        | Named per project in `state.json`, four built-in; unrelated to `init` presets, never written to the project                                                                                      | implemented |
| `UIK-05` | Differences        | Source shown per field; a value equal to the configuration is stored as `None`                                                                                                                   | implemented |
| `UIK-06` | Write to config    | Only fields with a project key, chosen by the user, through a diff preview and `edit_config_file`                                                                                                | implemented |
| `UIK-07` | Conflicts          | The controls prevent every K-rule refusal; invalid settings block runs                                                                                                                           | implemented |
| `UIK-08` | Run panel          | Right drawer with Scope, Files, Rules, Overrides, Outcome, Display, Advanced; supersedes UI-03 for runs (the `ui` flags are unchanged) and the "no targets, no only" rule of plan 17 section 3.3 | implemented |
| `UIK-09` | History            | UI runs are not recorded unless `Record in history` is checked for the run (refines UI-06)                                                                                                       | implemented |
| `UIK-10` | Run log            | No run log by default; opt-in writes the `check` log; supersedes "the only log the UI writes" of plan 17 section 10 for opted-in runs                                                            | implemented |
| `UIK-11` | Minimum severity   | Live display filter with `hide_below` semantics, UI default `info`; supersedes plan 17 section 5.3 on `--min-severity`                                                                           | implemented |
| `UIK-12` | Severity toggles   | `F M W i` stay view filters on top of the minimum severity                                                                                                                                       | implemented |
| `UIK-13` | Since last         | Reference = last recorded full run, read before each run; `New` column whenever a reference exists                                                                                               | implemented |
| `UIK-14` | Group by           | Table default `flat`; grouped table with folding, review items last; top only in group modes                                                                                                     | implemented |
| `UIK-15` | Export             | Dialog with several targets, every format and its options; key `X` (`x` is clear filters, plan 01 section 3.2); rows Report, shown or marked                                                     | implemented |
| `UIK-16` | Summary view       | `=` shows the `--summary-only` content as sortable tables                                                                                                                                        | implemented |
| `UIK-17` | Multi-select       | Marks with `m`; fix, copy, export, explain, filter, check, disable for files                                                                                                                     | implemented |
| `UIK-18` | Overview fix all   | `f` keeps the plan 17 confirmation and adds `Review first`                                                                                                                                       | implemented |
| `UIK-19` | File screen        | Gutter severity, safe fix, new; stat every second for changes; editor run without a shell                                                                                                        | implemented |
| `UIK-20` | Fix session        | `FixSession` (FIX-11) with pending, accepted, skipped, rejected; later passes appended; decisions revisable; pending is not written                                                              | implemented |
| `UIK-21` | Fix keys           | `y n a A z Z u`, `Ctrl+S` applies; `q` and `N` keep their shell meaning                                                                                                                          | implemented |
| `UIK-22` | Journal toggle     | `Keep a journal` is on at each start, never persisted; turning it off asks                                                                                                                       | implemented |
| `UIK-23` | Stale session      | Rebuilt silently without decisions, banner with `b` otherwise; apply rebuilds changed files first                                                                                                | implemented |
| `UIK-24` | Fix previews       | Session builds and diffs are `fix` jobs in the `analysis` group with a shared lock; only apply is a write (refines UIJ-08)                                                                       | implemented |
| `UIK-25` | Rollback           | Per-file states before rollback; key `u`; supersedes the `R` key of plan 17 section 5.7                                                                                                          | implemented |
| `UIK-26` | Disable for files  | Writes `[override:<path>]` through a diff preview; answers plan 17 open question 3                                                                                                               | implemented |
| `UIK-27` | Errors             | A failed run keeps the previous report, stale, with a banner; no modal opens by itself                                                                                                           | implemented |
| `UIK-28` | Outcome preview    | Fail on, strict and max errors are previewed on the current report with `describe_outcome`                                                                                                       | implemented |

## 13. Invariants and limits

INVARIANT: the equivalent command line of a run gives the same verdict, counted findings and written files as the UI
           run (`JT_UI_JCCS_Parity`).
INVARIANT: the run panel never produces a combination that `check` refuses
           (`JT_UI_JCCS_Check:JT_run_settings_never_refused`, `JT_run_panel_invalid_blocks_run`).
INVARIANT: display settings never change the verdict; the report in memory keeps every diagnostic.
INVARIANT: no fix is written without `Apply` (or a fix action) and its confirmation; every write goes through the fix
           session, the writer and the journal unless `Keep a journal` is off (`JT_UI_JCCS_Writes`).
INVARIANT: accepting every fix of a session writes the same files as `jccs check --fix` (`JT_UI_JCCS_Parity`).
INVARIANT: an export in `Report` mode equals the `--report` file of its command line, time fields aside
           (`JT_UI_JCCS_Findings:JT_export_report_equals_cli`).
INVARIANT: `RunSettings.to_argv` parses back to the same options
           (`JT_UI_JCCS_Check:JT_run_settings_every_flag_round_trip`).
LIMIT:     `Rows shown` and `Marked rows` exports have no command-line equivalent.
LIMIT:     the File screen detects a change through `(st_mtime_ns, st_size)` once per second; an edit that keeps both
           is missed until the next run.
LIMIT:     a hunk of the session shows its fix against the text before it; the final text can differ when later
           fixes touch nearby lines (plan 07 LIMIT).
LIMIT:     run presets and run settings live in the global directory: they are personal, not shared with the team.
TODO:      hover tooltip of a code cell (section 5.9): no table cell has a tooltip; the detail line gives the rule
           title and the rationale lead.

## 14. Open questions

1. Should run presets also exist in the global directory, shared by every project (a `Staged files` preset made once)?
2. Settled in 3.7.0 (plan 31, FIXQ-03): the session offers the unsafe fixes behind an Include unsafe fixes checkbox,
   off by default, each unsafe fix skipped until it is accepted on its own.
3. Should export targets be kept across sessions per project, like the run settings?
