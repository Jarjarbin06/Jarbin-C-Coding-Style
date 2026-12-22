# 06: Rules and explain

Code:    sources/ui/tabs/rules/, sources/ui/overlays/explain.py, sources/ui/backend/rules.py,
         sources/ui/widgets/rule_tree.py, sources/ui/widgets/rule_file_area.py, sources/configs/, sources/rules/,
         sources/explain/
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 15-explanations.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0
Prefix:  UIR-

The Rules tab (`3`) of `jccs ui`: the catalogue of every rule and check, the detail and the settings editor of one
rule, the custom rule files and their editor, the Explain browser, and the Explain viewer overlay (`E`), so that every
action of `jccs rule` and every flag of `jccs explain` has a control (plan `00-coverage.md` sections 4.4 and 4.5).

## 1. Purpose and scope

Plan 17 section 5.5 decides one Rules screen: a tree with toggles and an argument form, saved to `.JCCS/.jccs.ini`
through `sources/configs/rule_settings.py` (UI-08). It leaves out custom rules, import and export, validation,
severities, globs, overrides, the JSON payloads and a browser of explanations. This plan replaces section 5.5 with a
tab of five sub-tabs and defines the Explain viewer that every tab opens.

In scope:

- the Rules tab: Catalogue, Detail, Editor, Custom, Explain (sections 2 to 9);
- the Explain viewer overlay (section 10);
- states, keys, mouse, confirmations, jobs and reloads of these screens (sections 11 to 14);
- the code moves that let `sources/ui/` reach the logic of `jccs rule` without importing `sources/subcommands/`
  (section 15).

Out of scope: the rule file format and the explanation model (plans 03 and 15, used as they are), the configuration
editor of the other sections of `.jccs.ini` (plan `08-project-and-setup.md`), colours and widgets (plan
`03-visual-design.md`), the Findings context menu entries that call this plan's actions (plan
`04-check-findings-fixes.md`).

## 2. Layout of the Rules tab

3.0.0 (plan 22): the catalogue tree gains two levels above the categories, package then ruleset
(`jccs` > `epitech` (selected) / `linux` / `gnu`, then `project` for custom rules, then each addon). Rules of a set
that is not selected show the state `not selected`; `Space` on one of them records `[rule:<id>] enabled = true`
for that rule only (`rule --enable <id>`, SET-09), saved through the usual diff preview. The `Ruleset` action (`L`)
on a package or ruleset node (the tree has no language level) changes `[rulesets] <language>` of the configuration
through the draft of plan 08 (`ConfigurationView.propose_change`: validation, diff preview, save); it is refused
while the change set of section 7 holds changes. Every ID shown, copied or written is qualified; codes stay the
short form.

### 2.1 Sub-tabs

| Sub-tab   | Content                                                      | Default focus | Mirrors                                |
|-----------|--------------------------------------------------------------|---------------|----------------------------------------|
| Catalogue | Tree category > rule > check, filters, toggles, preview pane | tree          | `rule --list`, `--search`              |
| Detail    | Everything about the selected rule, read-only                | first block   | `rule --show`, `explain`               |
| Editor    | Project settings of the selected rule                        | first field   | `rule --set`, `--enable`, `--disable`  |
| Custom    | Custom rule files of the project and the file editor         | file list     | the file actions of `rule` (section 8) |
| Explain   | Every code of `explain --list`, grouped, with a preview      | list          | `explain --list`                       |

- `[` and `]` switch sub-tabs (plan 01 section 3.1); clicking a sub-tab label switches too.
- One rule is selected for the whole tab (UIR-01): selecting a rule in Catalogue, Explain or Custom makes Detail and
  Editor show that rule. With no selection, Detail and Editor show `Select a rule in the Catalogue.`
- The sub-tab bar shows the number of pending changes on the right (`3 unsaved`, section 7) and, in Custom, the
  number of modified file buffers (`1 unsaved file`).

### 2.2 Responsive rules

- 120 columns or more: Catalogue shows the tree (62%) and the preview pane (38%); Detail two columns; Editor the
  form (62%) and the pending pane (38%); Custom the file list (25%) and the editor (75%); Explain the list (62%) and
  the preview (38%).
- 80 to 119 columns: one pane each. `p` toggles the Catalogue preview and the Editor pending pane, `l` toggles the
  Custom file list; Detail stacks its columns; Explain hides its preview.
- Below 80x24: `Terminal too small` (plan 17 section 6.1).
- Columns of the tree drop from the right when narrow, in this order: Origin, Detection, Fix, Status (section 4.2).
- The splitters of plan 17 UI-10 separate the panes; their sizes are kept per sub-tab for the session.

## 3. Data and loading

### 3.1 Rules model

`sources/ui/backend/rules.py:RulesModel` is the immutable view the five sub-tabs render. A `read` job (plan 02
section 3) builds it with `RulesBackend.build_model` (`model_body`):

| Field           | Source                                                                                           |
|-----------------|--------------------------------------------------------------------------------------------------|
| `catalog`       | `sources/rules/catalog.py:RuleCatalog.load` with the custom rules directory of the project       |
| `config`        | `load_project_config` of `.JCCS/`, or `load_project_config_file` of the session `-c` file        |
| `config_text`   | Text of the configuration file and its SHA-256 (conflict detection, section 7.5)                 |
| `states`        | Active plan of the project (`build_plan`), the same as `rule --list` (`RuleState`)               |
| `origins`       | Origin of the enabled state, severity and each argument value of every rule (section 3.2)        |
| `overrides`     | `[override:<glob>]` sections in file order, with the selectors each one enables or disables      |
| `custom_files`  | Every `*.ini` under the custom rules directory, with its load result (valid or the error)        |
| `hits`          | Findings per rule id and per check id in the current report of the session (plan 17 section 3.3) |
| `run_overrides` | `-S` argument overrides of the session run settings (Run panel, plan 04), not saved              |

- The model is built when the tab is first shown, after each `config-write` job, after `Ctrl+R`, and when the
  watcher of section 3.4 sees a change. Building it never writes: unlike `jccs rule`, loading does not call
  `ensure_project_directory` (the first write does, section 7.4).
- While the first build runs, the tree shows a skeleton of 12 dim lines and the footer says `Loading rules...`.
  Later builds keep the old model on screen until the new one is ready (no flicker).

### 3.2 Origins

Every value shown in Catalogue, Detail and Editor carries its origin, the place that decides it (UIR-05):

| Value          | Origins, highest first                                                                                                 |
|----------------|------------------------------------------------------------------------------------------------------------------------|
| Rule enabled   | `run` (`-R` of the Run panel), `[rule:<id>] enabled`, `[rules] enable` or `disable`, `default` (stable on, others off) |
| Check enabled  | `[rule:<id>] check.<id>.enabled`, `[rules] disable = <code>:<check>`, `default` (on)                                   |
| Per-file state | `[override:<glob>]` entries naming the rule, its category or a check; listed, never folded into the rule state         |
| Severity       | `[rule:<id>] check.<id>.severity`, `[rule:<id>] severity`, `rule file` (check, then rule)                              |
| Argument value | `override` (Run panel `-S`, not saved), `project` (`[rule:<id>] <argument>`), `rule file` (custom rule), `default`     |

- `project` names the file: `.JCCS/.jccs.ini`, or the `-c` path when the session uses one.
- A value whose origin is not the lowest one is marked `*` in the tree and the forms; its tooltip names the origin
  and the value it hides (`25 (project); default 20`).
- The origin of a custom rule argument is `rule file`, never `default`: its default lives in a project file the user
  can edit in the Custom sub-tab.

### 3.3 Read-only conditions

| Condition                                            | Effect                                                                                                 |
|------------------------------------------------------|--------------------------------------------------------------------------------------------------------|
| Built-in rule (and addon rule, 3.0.0, plan 17 UI-17) | Rule file read-only; settings editable; Custom shows the file read-only with `D duplicate`             |
| Configuration file not writable                      | Every toggle and field disabled, banner `.JCCS/.jccs.ini is read-only: <reason>`                       |
| Configuration invalid                                | Built-in values, settings read-only, banner with the loader message and `Open configuration` (plan 08) |
| Custom rules directory not writable                  | New, Duplicate, Import, Save, Delete and Reset disabled with the reason as tooltip                     |
| An `install` job runs (plan 02 section 4)            | Every write action disabled with `Update in progress`                                                  |

A disabled control always says why on hover and in the footer (plan 01 section 4).

### 3.4 Watcher

While the Rules tab is shown, a timer stats the configuration file and the custom rule files every 2 s (size and
mtime, then the SHA-256 when they changed), and once when the tab is shown (UIR-21). A change made outside the UI
(editor, `jccs rule` in another terminal):

- without pending changes or modified buffers: the model is rebuilt and a toast says `.JCCS/.jccs.ini changed on
  disk; reloaded`;
- with pending changes: a banner `The configuration changed on disk.  [Reload and reapply]  [Discard mine]` stays
  until the user picks one (section 7.5);
- with a modified buffer of the same custom file: a banner in the editor `no_todo.ini changed on disk.  [Load disk
  version]  [Keep mine]`; `Keep mine` makes the next save a conflict confirmed with a diff of disk against buffer.

Live mode (plan 05) polls the same files for its own re-runs; the two never share state.

## 4. Catalogue

### 4.1 Tree

`sources/ui/widgets/rule_tree.py:RuleTree` is a tree table with three levels:

- Category: name, Epitech prefix (`C-F`), number of rules shown, sum of hits. Custom categories follow the built-in
  ones (plan 03 section 5.2 order), then `extensions`.
- Rule: tri-state box, code, title, columns of section 4.2. A rule whose code differs from its id shows the id in the
  tooltip.
- Check: shown only for rules with more than one check, or when the single check is configured; box, check id,
  severity, detection, hits.

Tri-state boxes (UIR-04):

| Node     | `[x]`                  | `[-]`                                | `[ ]`                   |
|----------|------------------------|--------------------------------------|-------------------------|
| Category | every rule shown is on | some rules shown are on or partly on | every rule shown is off |
| Rule     | on with every check on | on with at least one check off       | off                     |
| Check    | on                     | -                                    | off                     |

`Space` or a click on the box changes the state and records pending changes (section 7):

| Node and state        | Result                                                                                                    |
|-----------------------|-----------------------------------------------------------------------------------------------------------|
| Rule `[x]`            | `[rule:<id>] enabled = false` (`rule --disable`)                                                          |
| Rule `[ ]`            | `[rule:<id>] enabled = true` (`rule --enable`), also for a preview rule                                   |
| Rule `[-]`            | Every check on: `check.<id>.enabled = true` for each check off (`rule --set ... check.<id>.enabled true`) |
| Check                 | `check.<id>.enabled` flipped                                                                              |
| Category `[x]`        | `--disable` of each rule of the category that the current filters show and that is on                     |
| Category `[-]`, `[ ]` | `--enable` of each rule shown that is off                                                                 |

- A category toggle acts only on the rules the filters show, so the user decides the scope by filtering first; the
  pending pane lists every rule it touches. It never writes `[rules] disable = <category>`.
- When a change only restores the value the file already holds, the pending change is dropped (section 7.1).
- A toggle that would contradict a `[rules]` entry still writes `[rule:<id>] enabled`, which wins over `[rules]`
  (`docs/reference/configuration-file.md`); the tooltip says `overrides [rules] disable = functions`.

### 4.2 Columns

| Column | Content                                                                                | Sort key                              |
|--------|----------------------------------------------------------------------------------------|---------------------------------------|
| Box    | Tri-state of section 4.1                                                               | enabled state                         |
| Code   | Rule code, or check id under a rule                                                    | natural order (`C-G9` before `C-G10`) |
| Title  | Rule title; check description under a rule                                             | text                                  |
| Sev    | Effective severity, `*` when its origin is not the rule file                           | fatal > major > minor > info          |
| Det    | `auto`, `heu`, `man`                                                                   | text                                  |
| Status | `preview`, `stable`, `deprecated`                                                      | text                                  |
| Origin | `builtin`, `custom`, `addon:<name>` (3.0.0)                                            | text                                  |
| Fix    | `safe` when a check has a safe fix                                                     | text                                  |
| Hit    | Findings of the rule in the current report; `-` when off; blank before the first check | number                                |

Sorting (`s`, `S`, header click) sorts rules inside each category; categories keep their order.

### 4.3 Filters

The filter bar sits above the tree. Filters combine with AND and apply after a 150 ms debounce (plan 17 section 5.3).

| Filter    | Values                                                | Default | CLI equivalent       |
|-----------|-------------------------------------------------------|---------|----------------------|
| Search    | text                                                  | empty   | `--search <keyword>` |
| Category  | every category of the catalogue                       | all     | `--category <name>`  |
| Status    | preview, stable, deprecated (multi)                   | all     | -                    |
| Origin    | builtin, custom, addon (3.0.0) (multi)                | all     | -                    |
| State     | on, partly, off (multi)                               | all     | -                    |
| Severity  | fatal, major, minor, info (multi, effective severity) | all     | -                    |
| Detection | automatic, heuristic, manual (multi)                  | all     | -                    |
| Fixable   | any, safe fix, no safe fix                            | any     | -                    |

- Search has the semantics of `rule --search` (UIR-17): case-insensitive substring of the selectors (id, code,
  Epitech reference, aliases), title, summary and tags. A check node matches when its id or description contains the
  text; its rule is then shown expanded. The command palette keeps its own fuzzy search.
- The count line reads `46 rules, 12 shown (34 filtered)`; `x` clears every filter.
- With Search and Category only, the footer shows the equivalent command (`jccs rule --search lines --category
  functions`), copyable with `y` on the count line.
- At 80 columns the bar collapses to `/ <search>  filters: N active (f)`; `f` opens the filters in a `ChoiceModal`
  with one group per filter.

### 4.4 Preview pane

At 120 columns or more, the right pane shows the selected node: code, title, id, origin, enabled state with origin,
severity with origin, arguments with value and origin, the lead of the rationale (plan 15 section 4.1), and the
pending changes of that rule. A check node shows its own severity, detection, safe fix and referenced arguments.

### 4.5 Mockups

Catalogue at 120x40, a filter on `lines`, three pending changes:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
| [Catalogue]  Detail   Editor   Custom   Explain                                                          3 unsaved   |
| Search [lines______]  Category [all   v]  Status [all     v]  Origin [all     v]  State [all     v]                  |
| Severity [all  v]  Detection [all       v]  Fixable [any v]                   46 rules, 12 shown (34 filtered)       |
| ------------------------------------------------------------------------+------------------------------------------- |
|       Code  Title                  Sev    Det  Status  Origin  Fix  Hit |C-F4  Number of lines                       |
| v [-] files_organization  C-O (4)                                     0 |functions/number_of_lines  builtin          |
| > [x] global_scope  C-G (10)                                          4 |                                            |
| v [-] functions  C-F (9)                                              5 |Enabled   partly: 1 of 2 checks             |
|   [x] C-F1  Coherence of functions major  man  stable  builtin        0 |Severity  major (rule file major)           |
|   [x] C-F2  Naming functions       minor  heu  stable  builtin        2 |Detection automatic   Status stable         |
|   [x] C-F3  Number of columns      major  auto stable  builtin safe   0 |                                            |
| > [-] C-F4  Number of lines        major* auto stable  builtin        3 |Arguments                                   |
|         [x] body_lines             major  auto                        3 |  max_lines   25   project (default 20)     |
|         [ ] declaration_lines      minor  auto                        - |                                            |
|   [x] C-F5  Arguments              major  auto stable  builtin        0 |Why                                         |
|   [ ] C-F8  Comments in a function minor  auto stable  builtin        - |  A short function does one thing and       |
|   [x] C-F9  Nested functions       fatal  auto stable  builtin        0 |  can be read without scrolling.            |
|   [ ] F-X1  No TODO left           info   auto preview custom         - |                                            |
| > [x] layout_inside_a_function_scope  C-L (6)                         3 |Pending                                     |
| > [x] variables_and_types  C-V (4)                                    0 |  max_lines 20 -> 25                        |
| > [x] control_structures  C-C (3)                                     0 |  check declaration_lines: off              |
| > [x] header_files  C-H (4)                                           0 |                                            |
| > [x] advanced  C-A (4)                                               0 |Enter edit  i detail  e explain             |
| > [ ] my_rules  custom (2)                                            - |                                            |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| ------------------------------------------------------------------------+------------------------------------------- |
| 3 unsaved changes: C-F4 max_lines 20 -> 25, C-F4 declaration_lines off, C-F8 off   Ctrl+S save  d diff  u revert     |
+----------------------------------------------------------------------------------------------------------------------+
| Saved .JCCS/.jccs.ini: 2 changes (C-L3 severity, C-G7 disabled)                                                      |
| Space toggle  Enter edit  i detail  e explain  n new  D duplicate  c copy JSON  Ctrl+S save  ? help                  |
+----------------------------------------------------------------------------------------------------------------------+
```

Catalogue at 80x24:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- FAILED 12 --------------------------- [?] -+
|  0 Proj  1 Over  2 Find [3 Rule] 4 Insi  5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
| [Catalog] Detail Editor Custom Explain                                       |
| / lines       filters: 0 active (f)                    12 of 46 rules        |
| ---------------------------------------------------------------------------- |
|     Code  Title                     Sev     Status   Hits                    |
| > [x] global_scope  C-G (10)                            4                    |
| v [-] functions     C-F (9)                             5                    |
|     [x] C-F1  Coherence of funct..  major   stable      0                    |
|     [x] C-F2  Naming functions      minor   stable      2                    |
| >   [-] C-F4  Number of lines       major*  stable      3                    |
|         [x] body_lines              major               3                    |
|         [ ] declaration_lines       minor               -                    |
|     [ ] C-F8  Comments in a func..  minor   stable      -                    |
|     [ ] F-X1  No TODO left          info    preview     -                    |
| > [x] layout_inside_a_function_scope  C-L (6)           3                    |
|                                                                              |
| ---------------------------------------------------------------------------- |
| 3 unsaved  Ctrl+S save  d diff  u revert                                     |
+------------------------------------------------------------------------------+
|                                                                              |
| Space toggle  Enter edit  i detail  e explain  ? help                        |
+------------------------------------------------------------------------------+
```

### 4.6 Empty and special states

| State                              | Shown                                                                                                 |
|------------------------------------|-------------------------------------------------------------------------------------------------------|
| Loading (first build)              | Skeleton lines, `Loading rules...`                                                                    |
| Filters match nothing              | `No rule matches the filters. x clears them.`                                                         |
| No custom rule                     | The custom categories are absent; the Custom sub-tab offers `n` (section 8)                           |
| An invalid custom rule file        | Banner `1 custom rule file is invalid: <path>:<line>: <message>  [Open]`; the valid rules stay listed |
| Configuration invalid or read-only | Section 3.3 banners; boxes drawn dim and not focusable                                                |
| No report yet                      | Hit column blank, tooltip `No check has run in this session`                                          |

## 5. Detail

Detail is the read-only page of one rule, the union of `rule --show` and `explain <code>` for the project.

| Block          | Content                                                                                                             |
|----------------|---------------------------------------------------------------------------------------------------------------------|
| Identity       | Code, title, id, origin, rule file path (`read-only` for built-in and addon files), status, detection               |
| State          | Enabled with origin (section 3.2), per-check states, overrides naming the rule                                      |
| Metadata       | Severity and rule file severity, `applies_to`, `suppressible`, aliases, tags, lifecycle keys of plan 03 section 6.2 |
| Epitech        | `[epitech] ref`, document version, Banana support, manual part; absent for non-Epitech rules                        |
| Arguments      | Name, type, value, origin, default, range or choices, description (one row each)                                    |
| Checks         | Box, id, severity with origin, detection, safe fix, referenced arguments, hits                                      |
| Why, Rule, Fix | Rationale, summary, advice and safe-fix line, as `explain` prints them (plan 15 sections 6.3 to 6.5)                |
| Examples       | Same three modes as the Explain viewer (section 10.3); default first pair                                           |
| Turn off       | Plan 15 section 6.7 lines, each `Already disabled by` entry clickable (opens the Editor at that entry)              |
| See            | Documentation link (plan 15 section 4.2)                                                                            |
| Findings       | Hits in the current report; `Enter` on it opens Findings filtered on the rule                                       |

- Detail is a scrollable document; `Tab` moves between blocks; each block title is a link target of the palette
  (`Rule C-F4: Arguments`).
- `c` copies the JSON of `rule --show <id> --json` (`sources/rules/payload.py:rule_object`); `C` copies the JSON of
  `explain <code> --json`.

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  Catalogue  [Detail]  Editor   Custom   Explain                                                                      |
| C-F4  Number of lines                                  |Why                                                          |
| functions/number_of_lines                              |  A short function does one thing and can be read            |
|                                                        |  without scrolling. Long bodies hide several steps          |
| Origin      builtin                                    |  that deserve their own name.                               |
| File        sources/rules/categories/functions/        |Rule                                                         |
|             number_of_lines.ini (read-only)            |  The body of a function does not exceed 20 lines.           |
| Status      stable      Detection  automatic           |Fix                                                          |
| Severity    major       Rule file  major               |  No safe fix. Move steps of the body into helper            |
| Enabled     partly: declaration_lines off              |  functions.                                                 |
|             rule: default (stable rule)                |Examples  (first pair; v all, v again hidden)                |
| Applies to  c, h        Suppressible  yes              |  bad  long.c  (1 finding, lines 6 to 19 cut)                |
| Aliases     -           Tags   length                  |     1 > void count_up(void)                                 |
|                                                        |         ^ body_lines                                        |
| Epitech     C-F4  document v8  Banana: full            |     2   {                                                   |
| Manual part -                                          |       ...                                                   |
|                                                        |    23   }                                                   |
| Arguments                                              |  good  short.c                                              |
|   Name       Type  Value  Origin   Default             |     1   int main(void)                                      |
|   max_lines  int   25     project  20                  |     2   {                                                   |
|              min 1; lines of a function body           |     3       return 0;                                       |
|                                                        |     4   }                                                   |
| Checks                                                 |Turn off                                                     |
|   [x] body_lines         major  auto  @max_lines       |  Not disabled by any entry of .JCCS/.jccs.ini               |
|   [ ] declaration_lines  minor  auto  project          |See                                                          |
|                                                        |  github.com/.../functions.md#c-f4-number-of-lines           |
| Findings in the current report: 3 (Enter)              |                                                             |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| -------------------------------------------------------------------------------------------------------------------- |
| Enter edit settings  e explain viewer  o open doc link  c copy rule --show --json  D duplicate as custom             |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Enter edit  e explain  o open link  c copy JSON  D duplicate  i back to catalogue  ? help                            |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80 columns the two columns stack: identity, state, arguments, checks, then the explanation blocks.

## 6. Editor

### 6.1 Form

The Editor edits the `[rule:<id>]` section of the configuration file and the `[override:<glob>]` entries that name the
rule. Every field writes a pending change, never the file (section 7).

| Group     | Field                   | Widget                                                            | Key written                           |
|-----------|-------------------------|-------------------------------------------------------------------|---------------------------------------|
| Rule      | Enabled                 | three-way radio `inherit`, `on`, `off`; shows the inherited value | `enabled`, or removed for inherit     |
| Rule      | Severity                | select with `inherit` and the four levels                         | `severity`                            |
| Files     | Include                 | glob list (add, edit, remove, reorder)                            | `include`                             |
| Files     | Exclude                 | glob list                                                         | `exclude`                             |
| Checks    | Enabled, per check      | select `inherit`, `on`, `off`                                     | `check.<id>.enabled`                  |
| Checks    | Severity, per check     | select `inherit` and the four levels                              | `check.<id>.severity`                 |
| Arguments | One field per argument  | typed widget (section 6.2)                                        | `<argument>`                          |
| Overrides | Entries naming the rule | list with remove; add buttons (section 6.3)                       | `[override:<glob>] enable`, `disable` |

- `inherit` removes the key from the section (UIR-06). `jccs rule` has no action that removes one key; the pending
  pane shows such a change as `(no jccs rule command: removes <key> from [rule:C-F4])`, and the Equivalent commands
  list says so.
- Each field shows the effective value and its origin next to it, the default under it, and the description of its
  `ArgumentSpec` in the help line at the bottom of the form.
- `Ctrl+Backspace` in a field sets it back to `inherit` (default); the `[default]` button does the same.

### 6.2 Argument widgets and validation

Validation uses the `ArgumentSpec` of the argument or of the universal key, through the same function as
`rule --set` (`sources/configs/rule_settings.py:validate_setting`, plan 17 UI-08). It runs on every keystroke; a
value that fails shows the reason under the field in the error style and blocks Save (plan 17 section 5.5).

| Type       | Widget                                                                  | Checked as you type                                   |
|------------|-------------------------------------------------------------------------|-------------------------------------------------------|
| `int`      | input with `-` and `+` buttons, `Up` and `Down` step by 1               | integer, `min`, `max`                                 |
| `float`    | input                                                                   | number, `min`, `max`                                  |
| `bool`     | switch                                                                  | -                                                     |
| `enum`     | select of `choices`                                                     | -                                                     |
| `str`      | input                                                                   | -                                                     |
| `regex`    | input, monospace                                                        | compiles; length cap of plan 03 section 8.4           |
| `list`     | item list (one input per item, `+ add`, `x` remove, `Alt+Up/Down` move) | each item with `item_type`                            |
| `glob`     | input                                                                   | glob syntax of `docs/reference/configuration-file.md` |
| `path`     | input with a `FilePickerModal` button                                   | relative path; resolved as plan 03 section 6.4 says   |
| `template` | multi-line area of `\|` lines                                           | compiles to its anchored pattern                      |
| `word_set` | toggle `inline list` or `file:<path>`, then a list or a path picker     | words, or a readable file                             |

- The value written is the text the user typed, normalised as `rule --set` writes it (lists joined with `, `).
- A list or word set longer than 20 items opens in a modal editor with search, instead of inline.

### 6.3 Per-file overrides

Plan 17 open question 3 is answered yes (UIR-07): the Editor reads and writes `[override:<glob>]` sections.

- The list shows every override section, in file order, that names the rule, one of its checks, its category, or a
  selector that resolves to it (`RuleCatalog.resolve`), with the effect on this rule (`disables C-F4 for tests/**`).
  Entries that name the category or another selector are read-only here (`(category)`), since removing them changes
  other rules; `Open in configuration editor` jumps to them (plan 08).
- `+ disable C-F4 for a glob` asks a glob in an `InputModal` (suggestions: the directories of the project, the paths
  of the current findings of the rule, `tests/**`) and adds the rule code to the `disable` list of `[override:<glob>]`,
  creating the section at the end of the file when it does not exist. `+ enable for a glob` does the same with
  `enable`. A check can be chosen instead of the whole rule (`C-F4:body_lines`).
- `remove` removes the rule code (or check selector) from that list, and the section when it becomes empty.
- The helper line restates the order rule: `Overrides apply in file order; for a file matched by several, the last
  one wins.`
- New functions, without CLI command: `sources/configs/rule_settings.py:add_override_selector(editor, glob, key,
  selector)` and `remove_override_selector(editor, glob, key, selector)`. The pending pane shows them as
  `(no jccs rule command: [override:tests/**] disable += C-F4)`.

### 6.4 Mockup

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  Catalogue   Detail  [Editor]  Custom   Explain                                                          3 unsaved   |
| C-F4  Number of lines        writes .JCCS/.jccs.ini [rule:C-F4]         |Pending changes (3)                         |
|                                                                         |                                            |
| Rule                                                                    | 1 C-F4  max_lines        20 -> 25          |
|   Enabled    (*) inherit  ( ) on  ( ) off    now: on (stable)           | 2 C-F4  declaration_lines                  |
|   Severity   [major      v]  * inherit (rule file: major)               |         enabled  - -> false                |
|                                                                         | 3 C-F8  enabled  - -> false                |
| Files of this rule                                                      |                                            |
|   Include    (none: every file)                 [+ add glob]            |Equivalent commands                         |
|   Exclude    tests/**                       [x] [+ add glob]            | jccs rule --set functions                  |
|                                                                         |   number_of_lines max_lines 25             |
| Checks       Enabled      Severity                                      | jccs rule --set functions                  |
|   body_lines         [on  v]  [inherit v]   major                       |   number_of_lines check.                   |
|   declaration_lines  [off v]  [inherit v]   minor  *                    |   declaration_lines.enabled false          |
|                                                                         | jccs rule --disable functions              |
| Arguments                                                               |   comments_inside_a_function               |
|   max_lines  int >= 1    [25______]  project  [default]                 |                                            |
|              default 20; lines of a function body                       |Validation                                  |
|                                                                         | all fields valid                           |
| Per-file overrides (applied in file order, last wins)                   |                                            |
|   [override:tests/**]  disable = functions   (category)                 |[ Save Ctrl+S ] [ Diff d ] [ Revert u ]     |
|   [override:src/gen/]  disable = C-F4        [remove]                   |                                            |
|   [+ disable C-F4 for a glob]  [+ enable for a glob]                    |                                            |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
| -------------------------------------------------------------------------------------------------------------------- |
| Field max_lines: integer, at least 1. Enter accepts, Escape restores, Ctrl+Backspace resets to the default.          |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Tab next field  Space toggle  Ctrl+S save  d diff  u revert  Escape cancel field  ? help                             |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80 columns the pending pane is hidden; `p` shows it, and `d` shows the pending changes as a diff (section 7.3).

## 7. Pending changes and saving

### 7.1 Change set

All settings edits of the tab go into one change set per project (UIR-02), shared by Catalogue, Detail, Editor and the
Explain viewer actions:

```text
PendingChange(section, key, before, after, origin_widget)
ChangeSet: ordered by first change; a second change of the same (section, key) replaces the first;
           a change whose after equals the before read from the file is dropped.
```

- The pending pane lists the changes with their rule code, key, before and after (`-` for absent), and the
  equivalent `jccs rule` command when one exists.
- `u` reverts every pending change (plan 17); `Delete` on a row of the pending pane reverts that change only.
- The change set survives switching sub-tabs and tabs, and is lost on quit after the confirmation of plan 01
  section 13 (`Discard 3 unsaved changes and quit?`).
- Opening another project with pending changes asks `Discard 3 unsaved changes of ~/epitech/my_ls?` (plan 08).
- The change set belongs to the Rules tab (`sources/ui/tabs/rules/pane.py:Pane.changes`). Project > Configuration
  keeps its own draft per file (plan 08 UIP-04), which does not show these changes. The `Ruleset` action of section 2
  goes through that draft, and is refused while this change set holds changes, since both saves write the same file.

### 7.2 Mapping to the code paths

| Change                               | Function of `rule_settings` (plan 17 UI-08)         | Equivalent command                               |
|--------------------------------------|-----------------------------------------------------|--------------------------------------------------|
| Rule on, off                         | `toggle_rule`                                       | `jccs rule --enable` or `--disable <id>`         |
| Check on, off                        | `toggle_check`                                      | `jccs rule --set <id> check.<id>.enabled <bool>` |
| Severity, include, exclude, argument | `set_setting`                                       | `jccs rule --set <id> <key> <value>`             |
| Key back to inherit                  | `unset_setting`                                     | none                                             |
| Override add, remove                 | `add_override_selector`, `remove_override_selector` | none                                             |
| Rule reset                           | `reset_rule`                                        | `jccs rule --reset <id>`                         |

The section written is the existing one of the rule (written with its id or an alias), else `[rule:<id>]`
(`rule_settings.section_name`), as `rule --set` does.

### 7.3 Diff and save

1. `Ctrl+S`, `d` or the `Save` button applies the change set to an `IniEditor` of `config_text`, in change order.
2. `DiffPreviewModal` shows the unified diff of the configuration file and, above it, the change list. `d` opens the
   modal with `Apply` disabled (preview only); `Ctrl+S` opens it with `Apply` focused.
3. `Apply` starts a `config-write` job (plan 02 section 3, group `write`) whose argv is the list of equivalent
   commands; it calls `sources/configs/editor.py:edit_config_file`, which writes atomically, reloads the
   configuration, and restores the original text when the reload fails (plan 17 invariant).
4. On success: toast `Saved .JCCS/.jccs.ini: 3 changes`, the change set is cleared, the model is rebuilt, then a check
   runs (plan 02 UIJ-05).
5. On failure: the file is unchanged, `ErrorModal` with the loader message and the line, the change set is kept, and
   the change that caused the error is marked in the pending pane when the message names its key.

Per-hunk acceptance of the `DiffPreviewModal` is off for configuration saves: a hunk can mix changes, so the user
reverts single changes in the pending pane instead.

### 7.4 First write and file location

- The file written is `.JCCS/.jccs.ini`, or the session `-c` file (plan 17 section 9.2). `jccs rule` has no
  `--config` flag (its `-c` is `--create`) and always writes `.JCCS/.jccs.ini`; with a `-c` session, the Equivalent
  commands list carries the note `jccs rule writes .JCCS/.jccs.ini; this session writes <path>` (UIR-22).
- Without a `.JCCS` directory, the first save calls `ensure_project_directory` like `jccs rule`, and the toast names
  the created directory.

### 7.5 Conflicts

Before writing, the job compares the SHA-256 of the file with the one read into the model. When they differ (or when
the watcher of section 3.4 already saw it), the save stops with `ConfirmModal`:

```text
.JCCS/.jccs.ini changed on disk since it was loaded.
  Reapply  replay your 3 changes on the new file, then review the diff
  Discard  drop your changes and load the new file
  Cancel   keep your changes pending, write nothing
```

- Reapply rebuilds the model from the new file and replays the change set key by key (UIR-08). A change whose
  `before` differs from the new file value is marked `changed on disk too: <disk value>` in the diff; it is kept and
  the user may revert it before Apply. This supersedes the "no merge on conflict" part of plan 17 UI-08; the change
  set is key-level, so the replay is well defined.
- Discard asks a second confirmation (`Discard 3 unsaved changes?`, `Enter` cancels, plan 01 UIN-07).

## 8. Custom rules

### 8.1 Layout

The Custom sub-tab lists the custom rule files of the project (custom rules directory, `[paths] rules_dir`), grouped
by category, each with a state: `valid`, `invalid` (load error), `failing examples`, `modified` (buffer differs from
disk). Selecting a file opens it in the editor pane. Built-in and addon rules are not listed; their file opens
read-only from Detail (`F`) with the banner `Built-in rule file, read-only. D duplicates it as a custom rule.`

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  Catalogue   Detail   Editor  [Custom]  Explain                                                     1 unsaved file   |
| Custom rules (3)             |my_rules/no_todo  .JCCS/rules/my_rules/no_todo.ini  modified                           |
|   .JCCS/rules/               |   1  # JCCS rule definition (schema 3)                                                |
| v my_rules                   |   2  [rule]                                                                           |
|    > no_todo      valid      |   3  schema = 3                                                                       |
|      long_macros  modified   |   4  id = my_rules/no_todo                                                            |
| v functions                  |   5  code = F-X1                                                                      |
|      short_main   invalid    |   6  title = No TODO left                                                             |
|                              |   7  severity = info                                                                  |
| [+ New] [Import]             |   8  status = preview                                                                 |
|                              |   9  advice = Do the work or open an issue.                                           |
| Built-in (read-only)         |  10                                                                                   |
|   Duplicate one with D       |  11  [check:todo_comment]                                                             |
|   from the Catalogue.        |  12  kind = token_forbid                                                              |
|                              |  13  target = comment                                                                 |
|                              |  14  pattern = TODO                                                                   |
|                              |  15  message = '{value}' left in a comment                                            |
|                              |  16                                                                                   |
|                              |  17  [example:bad_1]                                                                  |
|                              |  18  kind = bad                                                                       |
|                              |  19  expect = 2:1:todo_comment                                                        |
|                              |  20                                                                                   |
|                              |  21  [example:bad_1:file:main.c]                                                      |
|                              |  22  code =                                                                           |
|                              |  23      |int main(void)                                                              |
|                              |  24      |{ /* TODO */                                                                |
|                              |-------------------------------------------------------------------------------------- |
|                              |Validation (live, 0.4 s ago): 1 problem, examples 1 of 2 passed                        |
|                              | 19: example 'bad_1': expected 2:1:todo_comment, got 2:3:todo_comment                  |
|                                                                                                                      |
|                                                                                                                      |
| -------------------------------------------------------------------------------------------------------------------- |
| Ctrl+S save (validates)  F9 validate now  Ctrl+Z undo  Ctrl+F find  Ctrl+Space complete  Escape file list            |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Ctrl+S save  F9 validate  Ctrl+Z undo  Ctrl+F find  Ctrl+Space complete  Escape file list  ? help                    |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24 the file list is hidden and `l` toggles it:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- FAILED 12 --------------------------- [?] -+
|  0 Proj  1 Over  2 Find [3 Rule] 4 Insi  5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
|  Catalog Detail Editor [Custom] Explain                                      |
| no_todo.ini  modified  1 problem          l list  F9 validate                |
|   11  [check:todo_comment]                                                   |
|   12  kind = token_forbid                                                    |
|   13  target = comment                                                       |
|   14  pattern = TODO                                                         |
|   15  message = '{value}' left in a comment                                  |
|   16                                                                         |
|   17  [example:bad_1]                                                        |
|   18  kind = bad                                                             |
| > 19  expect = 2:1:todo_comment                                              |
| ---------------------------------------------------------------------------- |
| 19: example 'bad_1': expected 2:1:todo_comment, got 2:3:todo_c..             |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
|                                                                              |
| Ctrl+S save  F9 validate  l list  ? help                                     |
+------------------------------------------------------------------------------+
```

### 8.2 Create from the template

`n` (or `+ New`, palette `New custom rule`) opens a modal:

| Field    | Widget                                                              | Validation (same as `rule --create`)                   |
|----------|---------------------------------------------------------------------|--------------------------------------------------------|
| Category | select of the existing categories, or a new name                    | snake_case (`IDENTIFIER_PATTERN`)                      |
| Name     | input                                                               | snake_case; not a built-in rule name; no existing file |
| Language | select `Not set (C)` and `RulesBackend.languages()` (3.0.0)         | a vanilla language (`--language`)                      |
| Preview  | read-only view of `RulesBackend.skeleton(category, name, language)` | -                                                      |

`Create` runs a `config-write` job with argv `jccs rule --create <category> <name> [--language <language>]`, which
writes the skeleton (a valid preview rule) through `sources/configs/custom_rules.py:create_rule` (section 15), then
opens the new file in the editor with the cursor on `title =`. The rule stays off until enabled (preview rules are
never active by default, plan 03 RULE-09); the toast says so and offers `Enable now`.

### 8.3 Duplicate a rule

`D` on any rule (Catalogue, Detail, Explain viewer, context menu `Duplicate as custom`) asks a confirmation that
names the copy; there is no name to choose (SET-14, `RulesBackend.duplicate_target`). The job runs
`jccs rule --duplicate <id>` (`custom_rules.duplicate_rule`): the copy is `project:<category>/<name>` with the code
`<custom prefix><code>` and the old code as alias, fixtures copied. A custom rule, or a copy whose file exists, is
refused with a toast. The copy opens in the editor.

### 8.4 File editor

`sources/ui/widgets/rule_file_area.py:RuleFileArea` is a Textual `TextArea` with line numbers, undo and redo
(`Ctrl+Z`, `Ctrl+Y`), find (`Ctrl+F`), soft tabs off (a tab key inserts `\t` only inside `|` lines; elsewhere it
moves focus, so `Tab` keeps its plan 01 meaning outside code lines), and a highlighter for the rule file dialect
(UIR-09):

| Token                                                                  | Style (plan 03 tokens)                                                      |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| `[section]` headers                                                    | section                                                                     |
| keys before `=`                                                        | key                                                                         |
| comment lines (`#` or `;` first)                                       | comment                                                                     |
| `\|` code lines                                                        | C highlighting of the text after `\|` (Pygments `c` lexer, as `SourceView`) |
| escapes `\t` `\r` `\s` `\\` in code lines                              | escape                                                                      |
| `@argument` references                                                 | reference; unknown names underlined as errors                               |
| values of enum keys (`severity`, `detection`, `status`, `kind`, `fix`) | value; unknown values underlined                                            |

- The highlighter is a line tokenizer over the text (no tree-sitter grammar and no extra dependency); it re-tokenizes
  changed lines only.
- Completion (`Ctrl+Space`): section names, keys of the current section from the loader key tables
  (`sources/rules/loader.py:RULE_KEYS` and the primitive schema of `kind`), enum values, primitive names, argument
  names after `@`.
- Hover on a key shows its comment from the template (`sources/rules/template.py:RULE_SKELETON`).
- `Escape` leaves the editor (focus goes to the file list); it never discards the buffer. While the editor has
  focus, letters are text: only `Ctrl` combinations, `F` keys and `Escape` act (plan 01 section 3.1).

### 8.5 Live validation

Validation runs the logic of `rule --validate` on the buffer, not on the file (UIR-10):

1. 300 ms after the last keystroke: parse and load (`sources/rules/validation.py:validate_rule_text(text, path)`,
   which wraps `load_rule_text` and the file-name check of `RuleActions.validate`). Problems appear in the validation
   pane as `<line>: <message> (<hint>)` and as underlines in the editor.
2. When step 1 passes, 800 ms after the last keystroke: the examples run (`run_rule_examples`) in a `read` job of the
   `free` group. A newer keystroke drops the result (generation number, plan 17 UI-05).
3. The pane title reads `Validation (live, 0.4 s ago): 1 problem, examples 1 of 2 passed`; `Valid, 2 examples
   passed` when clean.

- `F9` validates now (both steps, no debounce).
- When the examples of a file take more than 2 s, live example runs stop for that file and the title says
  `examples run on F9 and on save (slow)`.
- Fixtures (`fixture =`) are read relative to the file location, as the loader does; a fixture missing on disk is a
  problem of step 1.
- `Validate a file...` (palette, Custom toolbar) picks any `.ini` with `FilePickerModal` and shows the result of
  `rule --validate <path>` in a modal, without installing it (coverage of `--validate` on files outside the project).

### 8.6 Save

`Ctrl+S` in the editor:

| Validation result | Save                                                                                             |
|-------------------|--------------------------------------------------------------------------------------------------|
| Valid             | `DiffPreviewModal` of disk against buffer, then a `config-write` job writing the file atomically |
| Examples fail     | `ConfirmModal` `Save with 1 failing example? jccs test will report it.`, then as above           |
| Load error        | Refused: `Cannot save: line 12: <message>`; the buffer stays modified                            |

- A file with a load error would make every `check` of the project exit 3 (plan 05), so the UI never writes one.
  The buffer is kept for the session; quitting asks `Discard 1 unsaved rule file?`.
- After the write: the model is rebuilt, a check runs (UIJ-05), and the rule keeps its pending settings changes.
- Renaming the rule (`[rule] id`) in the buffer is refused at save with `The id must stay <category>/<name>; use D to
  copy under a new name.`, since the file name must match the id.

### 8.7 Delete and reset

- Delete (`Delete`, `custom_rules.delete_rule`, `rule --delete`): `ConfirmModal` `Delete my_rules/no_todo? Removes
  .JCCS/rules/my_rules/no_todo.ini and [rule:my_rules/no_todo] from .JCCS/.jccs.ini.`; `Enter` cancels.
- Reset (`U`, `rule_settings.reset_rule` and `custom_rules.reset_rule`, `rule --reset`): on a built-in rule,
  `Remove every setting of C-F4 from .JCCS/.jccs.ini?` with the configuration diff; on a custom rule, a
  `DiffPreviewModal` of the file against the template titled `Reset replaces the whole file with the template`, then
  the configuration diff.

- Delete keeps fixture files next to the rule file, as `rule --delete` does; the confirmation lists them as `kept`.
- Delete and reset of a built-in rule file are not offered; on a built-in rule, `Delete` shows `Built-in rules cannot
  be deleted; Space turns them off` (the hint of `rule --delete`).
- Both drop the pending changes of that rule after they succeed.
- `rule --reset` on a custom rule re-renders the template (`RuleActions.reset`); the UI asks with the diff because the
  file content is lost (UIR-13).

### 8.8 Import

`I` (or `Import`, palette `Import rule file`) opens `FilePickerModal` filtered on `*.ini`. Then:

1. A `read` job reads the file, its `[rule] id`, loads it and runs its examples (same checks as `rule --import`, then
   `--validate`), and lists the fixtures it references.
2. A modal shows the result: id, title, category, validation problems, fixtures found or missing, and the target path.
3. Outcomes:

| Case                                    | Behaviour                                                                                        |
|-----------------------------------------|--------------------------------------------------------------------------------------------------|
| Valid, target free, no selector clash   | `Import` runs a `config-write` job (`rule --import <path>`)                                      |
| Load error or missing fixture           | `Import` disabled; `Edit before import` opens the text in a new buffer at the target path        |
| Examples fail                           | `Import` asks `Import with 1 failing example?`                                                   |
| Name of a built-in rule                 | Refused like the CLI (`Rename the rule (id) before importing it.`); `Edit before import` offered |
| A custom rule with this id exists       | `Import as...` (new name, id rewritten), `Replace` (diff, confirmation, settings kept), `Cancel` |
| Code or alias clashes with another rule | Refused with the catalogue message; `Edit before import` offered                                 |

`Import as` and `Replace` have no `jccs rule` command; their argv shows `(no jccs rule command)` (UIR-11). `Edit before
import` never writes until the user saves the buffer (section 8.6).

### 8.9 Export and JSON

- `O` exports the selected rule (built-in or custom) with `FilePickerModal` (default name `<name>.ini` in the project
  root). The job runs `rule --export` semantics (`custom_rules.export_rule`): effective argument values written as
  defaults, failing examples removed with header comments, status lowered to preview when needed. An existing
  destination is refused like the CLI (`'<path>' already exists.`); the picker marks existing files and keeps the
  modal open (UIR-12).
- `c` copies the JSON of `rule --show --json` of the selected rule; on a category node or with the filter bar focused,
  `c` copies `rule --list --json` of the rules shown (with `--search` and `--category` applied when set, the other
  filters applied to the same payload). `Ctrl+S` on the Catalogue count line saves that JSON to a file (`export` job).
- Copies use OSC 52 (plan 17 LIMIT); when the payload is larger than 64 KiB, copying is replaced by a save to a file
  with a toast that says why.

## 9. Explain browser

The Explain sub-tab lists every entry of `explain --list` for the project (`sources/explain/render.py:list_entries`):
built-in rules, custom rules of the project, internal codes (UIR-16).

| Column | Content                                                      |
|--------|--------------------------------------------------------------|
| Code   | Code; rules that share a code appear once per rule           |
| Title  | Title                                                        |
| Kind   | `builtin`, `custom`, `internal` (3.0.0: `addon:<name>`)      |
| Sev    | Effective severity; `-` for internal codes                   |
| State  | `on`, `partly`, `off` in the project; `-` for internal codes |

- Groups (`g` cycles): by category (default: built-in categories in plan 03 order, then `Custom rules of this
  project`, then `Internal codes`), by severity, or flat in `explain --list` order.
- Search `/` matches code, title, rule id and aliases, case-insensitive substring; `Kind` filters the groups.
- The preview pane shows the title line, status line, lead of `Why` and of `Fix`.
- `Enter` or double-click opens the Explain viewer; `y` copies the code; `c` copies `explain --list --json`.

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  Catalogue   Detail   Editor   Custom  [Explain]                                                                     |
| Search [f4_______]  Group [category v]  Kind [all v]            48 codes, 4 match   jccs explain --list              |
| ------------------------------------------------------------------------+------------------------------------------- |
| Code                  Title                   Kind      Sev    State    |C-F4  Number of lines                       |
| v files_organization  C-O                                               |functions/number_of_lines                   |
|   C-O1                Contents of the repo..  builtin   major  on       |major  automatic  stable                    |
|   C-O3                File coherence          builtin   major  on       |                                            |
| v functions  C-F                                                        |Why                                         |
|   C-F1                Coherence of functions  builtin   major  on       |  A short function does one thing           |
| > C-F4                Number of lines         builtin   major  partly   |  and can be read without                   |
|   C-F8                Comments in a function  builtin   minor  off      |  scrolling.                                |
| v layout_inside_a_function_scope  C-L                                   |                                            |
|   C-L3                Spaces                  builtin   minor  on       |Fix                                         |
| v Custom rules of this project                                          |  No safe fix. Move steps of the            |
|   F-X1                No TODO left            custom    info   off      |  body into helper functions.               |
| v Internal codes                                                        |                                            |
|   jccs/encoding       Encoding                internal  -      -        |Enter full explanation (E)                  |
|   jccs/file-skipped   File skipped            internal  -      -        |                                            |
|   jccs/fix-rejected   Fix rejected            internal  -      -        |                                            |
|   jccs/internal-error Internal error          internal  -      -        |                                            |
|   jccs/syntax-error   Syntax error            internal  -      -        |                                            |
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
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Enter explain  / search  g group  c copy list JSON  y copy code  ? help                                              |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80 columns the preview pane is hidden; `Enter` opens the viewer as everywhere.

## 10. Explain viewer

### 10.1 Opening

| From                                             | Code explained                                                     | File context        |
|--------------------------------------------------|--------------------------------------------------------------------|---------------------|
| `E` anywhere with a selected finding or rule     | Code of the finding (with its check), or the rule                  | Path of the finding |
| `E` with nothing selected                        | `InputModal` `Explain code:` with completion from `explain --list` | none                |
| `e` in Findings, File, Rules (plan 17 keys)      | Same as `E`                                                        | as `E`              |
| Explain browser `Enter`, palette `Explain: C-F4` | The entry                                                          | none                |
| Hover tooltip `more` link                        | The code of the tooltip                                            | the row's path      |

An unknown code in the input modal shows the CLI error and hint inline (`Unknown rule or code 'C-F44'. Did you mean
'C-F4', 'C-F1' or 'C-F2'?`, plan 15 section 3.4); a category name shows its plan 15 message. Suggestions are
clickable.

### 10.2 Content

The viewer is the overlay of plan 01 section 6 (centred, 80% of the screen; below 100 columns it fills the content
area). It renders `sources/explain/build.py:build_explanations` with widgets, in the order and with the texts of
`explain` (plan 15 section 6), so that the copy of the text equals `jccs explain` output (UIR-14):

| Section           | Rendering                                                                                                                 |
|-------------------|---------------------------------------------------------------------------------------------------------------------------|
| Title, status     | As plan 15 section 6.2; `Source: <path>` for custom rules is a link to the Custom editor                                  |
| Why, Rule         | Wrapped to the viewer width; `Rule` omitted when the rationale fell back to the summary                                   |
| Arguments, Checks | One row each; values with origin; the selected check of a check selector marked `>`, others dim                           |
| Fix               | Safe-fix line and advice; `[Fix them]` opens the Fixes session on the rule when the report has fixable findings (plan 04) |
| Example(s)        | Section 10.3                                                                                                              |
| Turn off          | Snippets as text, `Already disabled by` lines, and the action buttons of section 10.5                                     |
| See               | Link; `o` opens it with `App.open_url`, `y` on it copies it                                                               |

- Several matches (plan 15 section 3.3): the explanations are stacked in CLI order with a jump line at the top
  (`2 rules match F-1: my_rules/a, my_rules/b`); `n` and `N` jump between them.
- Internal codes show title, status (`Detection: internal`), `Why`, `Fix`, and `See` the troubleshooting page; no
  Checks, Example or Turn off section (plan 15 section 10).

### 10.3 Examples

`v` cycles the example mode, shown in the section title:

| Mode       | Same as         | Content                                                             |
|------------|-----------------|---------------------------------------------------------------------|
| First pair | default         | First bad then first good example, truncated as plan 15 section 6.6 |
| All        | `--examples`    | Every example, untruncated; section titled `Examples`               |
| Hidden     | `--no-examples` | Section absent                                                      |

The mode is kept for the session. Marked lines carry `>` and a caret line with the check id, as in the CLI; C text
is highlighted like `SourceView`.

### 10.4 Effective values

- The project and configuration are those of the session: the open project root (`-r`) and the session `-c` file
  (`explain -c <path> -r <root>`), so the viewer equals `explain` run with the same `-c` and `-r` (UIR-15).
- Run settings of the session can override arguments for UI runs (`-S`, Run panel). When one applies to the rule, the
  Checks row adds `run override: max_lines = 30 (Run panel, not saved)`; the copied text and JSON leave it out, so
  they stay equal to `explain`.
- Pending changes of section 7 are not effective values; when the rule has some, a line says `3 unsaved changes
  in the Rules editor are not shown here`.
- Without a project, or with an invalid configuration, the status line says `(built-in values)` and a banner repeats
  the warning of plan 15 section 5 (E9).

### 10.5 Actions

| Action                  | Key, button                | Effect                                                                               |
|-------------------------|----------------------------|--------------------------------------------------------------------------------------|
| Open rule editor        | `Enter`                    | Closes the viewer, Rules tab, Editor sub-tab on the rule                             |
| Disable in this project | button                     | Pending `enabled = false` (or the selected check), then the save flow of section 7.3 |
| Disable for this file   | button (file context only) | Pending override `[override:<path>] disable += <code>`, then the save flow           |
| Disable for a glob      | button                     | `InputModal` with the glob suggestions of section 6.3, then as above                 |
| Duplicate as custom     | `D`                        | Section 8.3                                                                          |
| Copy JSON               | `c`                        | `explain <code> --json` payload of the current example mode (`render_json`)          |
| Copy text               | `Y`                        | `explain <code>` text output without styling                                         |
| Copy code               | `y`                        | The code                                                                             |
| Open link               | `o`                        | Documentation link in the browser                                                    |
| Examples mode           | `v`                        | Section 10.3                                                                         |
| Close                   | `Escape`, `E`, `q`         | Focus returns to the opener (plan 01 UIN-04)                                         |

- The disable actions go through the change set and the diff confirmation; they never write without it. Other
  pending changes of the change set are saved with them, and the diff shows them all.
- `Disable for this file` writes the project-relative path of the finding as the glob; plan 01 section 7 offers the
  same action from the Finding row menu and calls this code.
- Buttons are hidden for internal codes and shown disabled (with the reason) when the configuration is read-only.

### 10.6 Mockups

Explain viewer at 120x40 over the Explain browser:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 0.42 s -- FAILED 12 ----------------------------------------- [?] -+
|  0 Projects   1 Overview   2 Findings  [3 Rules]  4 Insights   5 Fixes   6 Live   7 Project   8 System               |
+----------------------------------------------------------------------------------------------------------------------+
|  Catalogue   Detail   Editor   Custom  [Explain]                                                                     |
| Search [f4_______]  Group [category v]  Kind [all v]            48 codes, 4 match                                    |
|                                                                                                                      |
|           +- Explain C-F4 -------------------------------------------------------------------------------+           |
|           | C-F4  Number of lines  (functions/number_of_lines)                                           |           |
|           | Severity: major   Detection: automatic   Status: stable, enabled in this project             |           |
|           |                                                                                              |           |
|           | Why                                                                                          |           |
|           |   A short function does one thing and can be read without scrolling. Long bodies hide        |           |
|           |   several steps that deserve their own name, and they are harder to test and review.         |           |
|           | Rule                                                                                         |           |
|           |   The body of a function is as short as possible and does not exceed 20 lines.               |           |
|           | Checks                                                                                       |           |
|           |   body_lines         major  automatic  max_lines = 25 (project; default 20)                  |           |
|           |   declaration_lines  minor  automatic  [disabled]                                            |           |
|           | Fix                                                                                          |           |
|           |   No safe fix. Move steps of the body into helper functions.                                 |           |
|           | Example  (first pair)                                       v: all / hidden                  |           |
|           |   bad   long.c  (1 finding, lines 6 to 19 cut)                                               |           |
|           |      1 > void count_up(void)                                                                 |           |
|           |          ^ body_lines                                                                        |           |
|           |        ...                                                                                   |           |
|           |   good  short.c                                                                              |           |
|           |      1   int main(void)                                                                      |           |
|           | Turn off                                                                                     |           |
|           |   [Disable in this project]  [Disable for src/parse.c]  [Disable for a glob...]              |           |
|           +----------------------------------------------------------------------------------------------+           |
|           | Enter open rule editor  v examples  c copy JSON  o open link  y copy code  Escape close      |           |
|           +----------------------------------------------------------------------------------------------+           |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
|                                                                                                                      |
+----------------------------------------------------------------------------------------------------------------------+
|                                                                                                                      |
| Escape close  ? help                                                                                                 |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24, opened from Findings:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- FAILED 12 --------------------------- [?] -+
|  0 Proj  1 Over [2 Find] 3 Rule  4 Insi  5 Fixe  6 Live  7 Proj  8 Syst      |
+------------------------------------------------------------------------------+
|                                                                              |
| +- Explain C-F4 -----------------------------------------------------------+ |
| | C-F4  Number of lines  (functions/number_of_lines)                       | |
| | Severity: major  Detection: automatic  Status: stable, on                | |
| | Why                                                                      | |
| |   A short function does one thing and can be read without                | |
| |   scrolling. Long bodies hide several steps that deserve...              | |
| | Checks                                                                   | |
| |   body_lines  major  automatic  max_lines = 25 (project)                 | |
| | Fix                                                                      | |
| |   No safe fix. Move steps of the body into helper functions.             | |
| | Example (first pair)                     PgDn more                       | |
| |                                                                          | |
| |                                                                          | |
| +--------------------------------------------------------------------------+ |
| | Enter editor  v examples  c JSON  Esc close                              | |
| +--------------------------------------------------------------------------+ |
+------------------------------------------------------------------------------+
|                                                                              |
| Escape close  ? help                                                         |
+------------------------------------------------------------------------------+
```

## 11. States

| State                                | Where                     | Behaviour                                                                       |
|--------------------------------------|---------------------------|---------------------------------------------------------------------------------|
| No project                           | Tab                       | Rules tab disabled (plan 01 section 2); `E` and the palette use built-in values |
| Loading                              | Catalogue, Explain        | Skeleton; other sub-tabs show `Loading rules...`                                |
| Empty filters                        | Catalogue, Explain        | Section 4.6 text                                                                |
| No selection                         | Detail, Editor            | `Select a rule in the Catalogue`                                                |
| No custom rule                       | Custom                    | `No custom rule yet. n creates one, I imports a file, D duplicates a rule.`     |
| Invalid custom rule file             | Catalogue, Custom         | Banner of section 4.6; file marked `invalid`; editor opens it with the problems |
| Invalid configuration                | Every sub-tab             | Built-in values, read-only, banner (section 3.3)                                |
| Read-only configuration or directory | Every sub-tab             | Controls disabled with the reason                                               |
| Read-only built-in rule file         | Custom editor, Detail     | View only; `D` offered                                                          |
| Pending changes                      | Sub-tab bar, pending pane | Count shown; leaving the project or quitting asks (section 7.1)                 |
| Modified buffer                      | Custom                    | `modified` mark; quitting asks `Discard 1 unsaved rule file?`                   |
| Conflict on disk                     | Every sub-tab             | Banners of section 3.4; save flow of section 7.5                                |
| Saving                               | Every sub-tab             | Controls frozen; `Saving .JCCS/.jccs.ini...` or `Waiting for the running check` |
| Write failed                         | Every sub-tab             | `ErrorModal`, nothing written, pending kept (section 7.3)                       |
| Validation running                   | Custom                    | Spinner in the validation title; edits stay possible                            |
| Update in progress                   | Every sub-tab             | Write actions disabled (`install` lock group)                                   |

## 12. Keys and mouse

Screen keys never reuse global keys (plan 01 UIN-02); list keys of plan 01 section 3.2 apply in the tree and lists.

### 12.1 Catalogue

| Key             | Action                                                     | Mouse                                       |
|-----------------|------------------------------------------------------------|---------------------------------------------|
| `Space`         | Toggle the node (section 4.1)                              | click the box                               |
| `Enter`         | Editor of the rule; expand or collapse a category          | double-click a rule; click a category arrow |
| `Right`, `Left` | Expand; collapse or go to the parent                       | click the arrow                             |
| `i`             | Detail of the rule                                         | -                                           |
| `e`             | Explain viewer (same as `E`)                               | hover the code: tooltip with the lead       |
| `<`, `>`        | Severity of the rule or check one level down, up (pending) | -                                           |
| `f`             | Filters modal (narrow layout)                              | click a filter                              |
| `/`             | Focus the search field                                     | click Search                                |
| `x`             | Clear every filter                                         | -                                           |
| `s`, `S`        | Sort on the next column, reverse the sort (section 4.2)    | click a column header                       |
| `y`             | Copy the equivalent `jccs rule` command of the filters     | -                                           |
| `L`             | Ruleset of a package or ruleset node (section 2)           | context menu                                |
| `p`             | Toggle the preview pane (narrow layout)                    | drag the splitter                           |
| `n`             | New custom rule                                            | `+ New` button in Custom                    |
| `D`             | Duplicate as custom                                        | context menu                                |
| `O`             | Export the rule file                                       | context menu                                |
| `I`             | Import a rule file                                         | context menu, Custom button                 |
| `U`             | Reset the rule                                             | context menu                                |
| `Delete`        | Delete a custom rule                                       | context menu                                |
| `c`             | Copy JSON (section 8.9)                                    | context menu                                |
| `d`             | Diff of the pending changes                                | `Diff` button                               |
| `Ctrl+S`        | Save the pending changes                                   | `Save` button                               |
| `u`             | Revert the pending changes                                 | `Revert` button                             |
| `h`             | Findings filtered on the rule                              | click the Hit cell                          |

The context menu of a rule node holds the entries of plan 01 section 7 (Show, Explain, Enable, Disable, Edit
arguments, Duplicate as custom, Export, Delete, Reset) plus `Copy as JSON`, `Disable for a glob`, `Show findings`.

### 12.2 Detail, Editor, Custom, Explain

| Sub-tab | Key                                        | Action                                                      |
|---------|--------------------------------------------|-------------------------------------------------------------|
| Detail  | `Enter`                                    | Editor; on the Findings line, Findings filtered on the rule |
| Detail  | `o`                                        | Open the documentation link                                 |
| Detail  | `F`                                        | View the rule file (read-only for built-in and addon rules) |
| Detail  | `h`                                        | Findings filtered on the rule                               |
| Detail  | `c`, `C`                                   | Copy `rule --show --json`, `explain --json`                 |
| Detail  | `v`                                        | Examples mode                                               |
| Editor  | `Tab`, `Shift+Tab`                         | Next, previous field                                        |
| Editor  | `Enter`, `Escape`                          | Accept, restore the field being edited                      |
| Editor  | `Ctrl+Backspace`                           | Field back to inherit                                       |
| Editor  | `Ctrl+S`, `d`, `u`                         | Save, diff, revert                                          |
| Editor  | `p`                                        | Toggle the pending pane (narrow layout)                     |
| Editor  | `Delete`                                   | Revert the selected change of the pending pane              |
| Custom  | `Enter`                                    | Edit the selected file                                      |
| Custom  | `Ctrl+S`, `F9`                             | Save, validate now                                          |
| Custom  | `Ctrl+Z`, `Ctrl+Y`, `Ctrl+F`, `Ctrl+Space` | Undo, redo, find, complete                                  |
| Custom  | `l`                                        | Toggle the file list (narrow layout)                        |
| Custom  | `V`                                        | Validate a file... (section 8.5)                            |
| Custom  | `n`, `I`, `O`, `U`, `Delete`, `c`          | As in the Catalogue, when the file list has focus           |
| Explain | `Enter`, `y`, `c`, `g`, `/`                | Viewer, copy code, copy list JSON, cycle grouping, search   |

Every button and clickable element has one of these keys (plan 17 UI-12); the help screen and the palette list them
from `sources/ui/keymap.py` (plan 01).

## 13. Confirmations

| Action                                      | Modal                                                                        | Default button |
|---------------------------------------------|------------------------------------------------------------------------------|----------------|
| Save settings                               | `DiffPreviewModal` with the change list                                      | `Apply`        |
| Conflict on save                            | `ConfirmModal` Reapply, Discard, Cancel                                      | `Cancel`       |
| Discard pending changes                     | `ConfirmModal` naming the count                                              | `Cancel`       |
| Save rule file with failing examples        | `ConfirmModal`                                                               | `Cancel`       |
| Save rule file                              | `DiffPreviewModal` disk against buffer                                       | `Apply`        |
| Delete custom rule                          | `ConfirmModal` naming the file, the section and the kept fixtures            | `Cancel`       |
| Reset rule                                  | `DiffPreviewModal` (file and configuration)                                  | `Cancel`       |
| Import with failing examples, Replace       | `ConfirmModal`; Replace shows the diff                                       | `Cancel`       |
| Category toggle touching more than 10 rules | `ConfirmModal` `Disable 12 rules of functions?` before recording the changes | `Cancel`       |

Every write also has the final diff of section 7.3 or 8.6; no write happens without one (plan 17 UI-07).

## 14. Jobs, locks and reload

| Action                                   | Job kind (plan 02) | Group   | Argv shown                              | Reload after                       |
|------------------------------------------|--------------------|---------|-----------------------------------------|------------------------------------|
| Build the rules model                    | `read`             | `free`  | `jccs rule --list --json`               | -                                  |
| Save settings                            | `config-write`     | `write` | the equivalent `jccs rule` commands     | model, configuration, then a check |
| Create, duplicate, import, delete, reset | `config-write`     | `write` | `jccs rule --create ...` and the others | model, catalogue, then a check     |
| Save a custom rule file                  | `config-write`     | `write` | `(no jccs rule command: writes <path>)` | model, catalogue, then a check     |
| Validate buffer or file                  | `read`             | `free`  | `jccs rule --validate <path>`           | validation pane                    |
| Export                                   | `export`           | `free`  | `jccs rule --export <id> <path>`        | nothing                            |
| Explain                                  | `read`             | `free`  | `jccs explain <code> [-c <path>]`       | viewer                             |

- Write jobs wait for a running check (shared `write_lock`, plan 02 section 4) and run one at a time; the screen shows
  them as queued.
- The check that follows a write uses the session run settings; with live mode on, the poller triggers it and the UI
  does not start a second one.
- A rules model build is cached by the SHA-256 of the configuration file and of every custom rule file; an unchanged
  set reuses the model.

## 15. Code moves

Plan 17 keeps `sources/ui/` away from `sources/subcommands/`; plan 02 UIJ-07 moves handler logic first, without
behaviour change. The logic of `jccs rule` and `jccs explain` lives in domain modules, which both the handlers and
`RulesBackend` call; the Rules tab imports neither handler (UIR-18):

| Logic of the handlers                                                | Lives in                                                                        |
|----------------------------------------------------------------------|---------------------------------------------------------------------------------|
| `RuleActions.set`, `toggle`, `reset` and the setting helpers         | `sources/configs/rule_settings.py`, `configs/editor.py:edit_config_file`        |
| `RuleActions.create`, `duplicate`, `delete`, `import_rule`, `export` | `sources/configs/custom_rules.py`                                               |
| `RuleActions.validate` problem list                                  | `sources/rules/validation.py:validate_rule_text`, `validate_rule_file`          |
| `rule --show --json` and `rule --list --json` payloads               | `sources/rules/payload.py:rule_object`, `render_rule_json`, `render_rules_json` |
| Rule states and configured values                                    | `sources/configs/rule_settings.py:rule_states`, `configured_values`             |
| Keyword match of `RuleActions.list`                                  | `sources/rules/catalog.py:matches_keyword`                                      |
| Project context of `jccs explain`                                    | `sources/explain/build.py:explain_context`                                      |

`sources/subcommands/rule/handler.py:RuleActions` and `run_explain` call these functions; the `jccs rule` and
`jccs explain` JarTests guard them. Functions without a command: `unset_setting`, `add_override_selector`,
`remove_override_selector`.

## 16. Coverage

Rows of plan `00-coverage.md` sections 4.4 and 4.5, and the control of this plan that covers each:

| Flag                                    | Control                                                            | Section  |
|-----------------------------------------|--------------------------------------------------------------------|----------|
| `rule --list`, `--category`, `--search` | Catalogue tree, Category filter, Search                            | 4        |
| `rule --show`                           | Detail                                                             | 5        |
| `rule --create`                         | Custom: New from the template                                      | 8.2      |
| `rule --set`, `--enable`, `--disable`   | Catalogue toggles, Editor fields                                   | 4, 6     |
| `rule --delete`, `--reset`              | Delete, Reset with confirmation                                    | 8.7      |
| `rule --duplicate`                      | Duplicate as custom                                                | 8.3      |
| `rule --validate`                       | Live validation, `F9`, `Validate a file...`                        | 8.5      |
| `rule --import`, `--export`             | Import, Export                                                     | 8.8, 8.9 |
| `rule --json`                           | Copy as JSON (`--list`, `--show`, `--search`, `--validate` result) | 8.9, 8.5 |
| `explain <code>`                        | Explain viewer                                                     | 10       |
| `explain --list`                        | Explain browser                                                    | 9        |
| `explain --examples`, `--no-examples`   | Examples mode                                                      | 10.3     |
| `explain -c`, `-r`                      | Effective values of the session project and configuration          | 10.4     |
| `explain --json`                        | Copy JSON; `explain --list --json` in the browser                  | 10.5, 9  |

The validation modal of `Validate a file...` has a `c` key that copies `rule --validate --json`.

## 17. Decisions

| ID       | Topic             | Decision                                                                                                      | Status      |
|----------|-------------------|---------------------------------------------------------------------------------------------------------------|-------------|
| `UIR-01` | Layout            | Five sub-tabs with one shared selection; supersedes the single screen of plan 17 section 5.5                  | implemented |
| `UIR-02` | Change set        | One change set per project, shared by every sub-tab and the viewer; one atomic write per save                 | implemented |
| `UIR-03` | Keys              | Section 12 keys; the plan 17 section 5.5 keys (`Space`, `Enter`, `Ctrl+S`, `u`, `e`, `/`) keep their meaning  | implemented |
| `UIR-04` | Tri-state toggles | Category toggles act on the rules the filters show, one `--enable` or `--disable` each; never `[rules]`       | implemented |
| `UIR-05` | Origins           | Values show their origin: `run` or `override`, `project`, `rule file`, `default`, and override entries        | implemented |
| `UIR-06` | Inherit           | Inherit removes the key (`unset_setting`); no CLI equivalent, shown as such                                   | implemented |
| `UIR-07` | Overrides         | Editor lists and edits the `[override:<glob>]` entries of the rule; answers plan 17 open question 3           | implemented |
| `UIR-08` | Conflicts         | Reapply the change set on the new file with a diff; supersedes the no-merge part of plan 17 UI-08             | implemented |
| `UIR-09` | Rule file editor  | `TextArea` with a line tokenizer for the rule dialect, Pygments C in code lines; no tree-sitter               | implemented |
| `UIR-10` | Live validation   | Load at 300 ms, examples at 800 ms, stale results dropped; load errors block save, failing examples ask       | implemented |
| `UIR-11` | Import conflicts  | Built-in name refused; existing id: Import as or Replace; clash or invalid: Edit before import                | implemented |
| `UIR-12` | Export            | Refuses an existing destination, like `rule --export`                                                         | implemented |
| `UIR-13` | Reset             | Resetting a custom rule shows the file diff against the template first                                        | implemented |
| `UIR-14` | Explain viewer    | Widgets over `build_explanations` with the `explain` sections and texts; copies equal the CLI                 | implemented |
| `UIR-15` | Effective values  | Session root and `-c`, as `explain -r -c`; run overrides shown apart, never copied                            | implemented |
| `UIR-16` | Explain browser   | Entries of `explain --list`, grouped by category, custom, internal                                            | implemented |
| `UIR-17` | Search            | Catalogue search uses `rule --search` semantics; fuzzy search stays in the palette                            | implemented |
| `UIR-18` | Code moves        | `rule` and `explain` handler logic moves to `configs/`, `rules/` and `explain/` modules (section 15)          | implemented |
| `UIR-19` | Read-only         | Built-in and addon rule files never editable; invalid or unwritable configuration is read-only                | implemented |
| `UIR-20` | No project        | Rules tab disabled (plan 01); the Explain viewer works with built-in values                                   | implemented |
| `UIR-21` | Watcher           | Configuration and custom rule files checked on show and every 2 s while the tab is shown                      | implemented |
| `UIR-22` | `-c` sessions     | Settings go to the session `-c` file (plan 17 section 9.2); commands note that `jccs rule` writes `.jccs.ini` | implemented |

## 18. Invariants and limits

INVARIANT: every settings write goes through `sources/configs/editor.py:edit_config_file`, so an invalid result is
           never left on disk (`JT_UI_JCCS_Rules:JT_rules_edit_config_file_restores`,
           `JT_rules_invalid_save_restores_file`).
INVARIANT: no write happens without a diff confirmation (`JT_UI_JCCS_Rules:JT_rules_toggle_diff_then_save`).
INVARIANT: the UI never writes a custom rule file that fails to load
           (`JT_UI_JCCS_Rules:JT_rules_custom_editor_validation_and_save`).
INVARIANT: a save of a change set that has a `jccs rule` equivalent for every change gives the same file as running
           those commands in order (`JT_UI_JCCS_Rules:JT_rules_save_parity`,
           `JT_UI_JCCS_Parity:JT_parity_rule_toggle_save`).
INVARIANT: the copied text and JSON of the Explain viewer equal `jccs explain` output with the same `-r`, `-c` and
           example mode (`JT_UI_JCCS_Explain:JT_explain_viewer_equals_cli`).
INVARIANT: built-in and addon rule files are never written (`JT_UI_JCCS_Rules`).
LIMIT:     unset of one key, overrides, `Import as` and `Replace` have no `jccs rule` command; the console cannot
           reproduce them (open question 1).
LIMIT:     a category toggle writes one `[rule:<id>] enabled` line per rule, which is longer than a `[rules]` entry.
LIMIT:     example runs of slow rules leave live validation to `F9` and save.
LIMIT:     deleting a custom rule keeps its fixture files, like `rule --delete`.
LIMIT:     `sources/ui/` still imports the `check`, `doctor`, `watch`, `test`, `update` and `addons` handlers
           (`devs/docs/sources/ui.md` §17); the Rules tab and `RulesBackend` import neither `rule` nor `explain`.
TODO:      plan 03 section 12 still says `--reset` re-renders a custom rule only with `--force`; the shipped Reset
           (UIR-13) and `RuleActions.reset` always re-render after the diff, and `rule` has no `--force`: align plan 03.
TODO:      the panes of the tab have no splitters (section 2.2); their widths are fixed.
TODO:      the SHA-256 cache of section 14 does not exist: the model is rebuilt after each configuration change,
           report and `Ctrl+R`; the watcher of section 3.4 avoids rebuilds by comparing size and mtime only.

## 19. Open questions

1. Should `jccs rule` gain `--unset <category> <rule> <key>` and an `--override <glob>` action, so that every UI change
   has a command? Proposed: yes for `--unset` in 2.2.0; overrides stay in the configuration editor of plan 08.
2. Should the Rules tab open read-only without a project (built-in values only), instead of being disabled?
   Proposed: no; the Explain viewer covers the read-only need.
3. Should the rule file editor offer a form view (one field per key) next to the text view? Proposed: no in 2.2.0.
