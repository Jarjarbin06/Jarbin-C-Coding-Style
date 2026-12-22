# 00: UI coverage

Code:    sources/ui/controls.py, sources/ui/shell/controls.py, sources/ui/overlays/run_panel_controls.py,
         sources/ui/tabs/
Plans:   17-terminal-ui.md, 02-cli-specification.md, flags.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0
Prefix:  UIC-

What plan 17 leaves out, and where every command, flag and common interaction of JCCS lives in `jccs ui`: the screen
map of the whole application and the coverage matrix that the tests enforce.

## 1. Purpose and scope

The goal is complete parity: everything a user can do with `jccs <command>` can be done from `jccs ui`, `jccs test`
included, without leaving the application (UIC-01). Parity has two layers:

1. A dedicated screen or control for each command and each flag that changes what a user does (this matrix).
2. The command console (`:`, plan `01-shell-and-navigation.md` section 8), which runs any `jccs` command line in
   process and shows its output, so that a flag added later is usable from the UI on the day it ships, before it has
   a dedicated control (UIC-02).

In scope: the audit of plan 17, the screen map, the matrix, the parity rule. Out of scope: the design of each screen
(plans 04 to 09 of this folder).

## 2. Audit of plan 17

Plan 17 decides the toolkit, the threading model, seven screens (Projects, Overview, Findings, File, Rules, History,
Fix journal), the writes, packaging, budgets and tests. Measured against the command line of 2026-12-09:

| Area             | Covered by plan 17                                                  | Missing                                                                                                                                                                                                                                                                     |
|------------------|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check` analysis | Run on start, `r`, live; findings, file, explanations               | Run options: `-R`, `-S`, `-e`, `--include`, PATHs, `--changed-only`, `--fail-on`, `--strict`, `--max-errors`, `--min-severity`, `--since-last` as a run mode, `--group-by`, `--top`, `--explain` toggle, `--no-cache`/`--cache`, `--no-history`, `-c` switching at run time |
| `check` outputs  | -                                                                   | `--report`, `-f`, `-o` exports (text, json, junit, sarif, github, html), `--summary-only`, `[limits]` verdict, logs (`--show-log`, `-V`)                                                                                                                                    |
| `check` fixing   | Fix all safe, per-hunk apply, rollback                              | `--diff` preview of the whole project, `--no-backup`, `--interactive` parity rules, `--exit-zero` meaning                                                                                                                                                                   |
| `watch`          | Live mode with `[watch]` interval and debounce                      | `--notify`, `--notify-on`, `--on-change`, per-session interval/debounce, live JSON export, `--report` rewrite                                                                                                                                                               |
| `rule`           | Toggle, set arguments (Rules screen)                                | `--create`, `--duplicate`, `--delete`, `--reset`, `--validate`, `--import`, `--export`, `--search`, `--category`, `--json`, custom rule file editor                                                                                                                         |
| `explain`        | `ExplainModal` on a selection                                       | A browser of every code (`--list`), `--examples`/`--no-examples`, `--config`/`-r` effective arguments, internal codes, JSON copy                                                                                                                                            |
| `history`        | History screen (chart, table, partial runs), project remove         | `--limit`, `--since`, `--metric` switch is there; `--forget` per project and `--all`, JSON export                                                                                                                                                                           |
| `stats`          | -                                                                   | Whole command: sections, `--by`, `--top`, `--all-rows`, `--graph`, `--fail-on`, `--min-severity`, JSON                                                                                                                                                                      |
| `score`          | Score tile on Overview                                              | `--strict`, `--badge` export, `--shields`, `--fail-under`, JSON                                                                                                                                                                                                             |
| `doctor`         | Mentioned for errors (`Run jccs doctor`)                            | Whole command: groups, `--only`, `--offline`, `--fix` with confirmation, JSON                                                                                                                                                                                               |
| `init`           | -                                                                   | Whole command: wizard, presets, `--list-presets`, hooks, completion, prompt, gitignore, `--force`, `--dry-run`                                                                                                                                                              |
| `update`         | -                                                                   | Whole command: `--check`, `--channel`, `--notes`, `--pin`, `--rollback`, restart after update                                                                                                                                                                               |
| `test`           | -                                                                   | Whole command: run, `--filter`, `--list`, `--seed`, `--timeout`, `-f`/`-o` report, live progress                                                                                                                                                                            |
| `info`           | -                                                                   | Whole command: version, author, contact, build, rules count, schema, config path, check-env, license                                                                                                                                                                        |
| `prompt`         | Status file written after runs                                      | Snippet per shell (`--shell`), `--symbols`, `--status` preview, install instructions                                                                                                                                                                                        |
| Global flags     | `--no-color` (monochrome)                                           | `--completion` install, `--paths`, `--clean`, `--clean-all`, `--restore`, `--clean-backups`, `--version`, `--help`                                                                                                                                                          |
| Configuration    | Rule settings written to `.jccs.ini`                                | `[jccs]`, `[paths]`, `[rules]`, `[history]`, `[limits]`, `[watch]`, `[override:*]` editing; global `config.ini`; presets                                                                                                                                                    |
| 3.0.0 addons     | UI-17 (package level, language filter)                              | `jccs addons` screen, `--no-addons`, addon presets, addon errors (plan 18)                                                                                                                                                                                                  |
| Shell            | Tabs 1 to 5, palette, help, footer                                  | A home for the new areas, a command console, a jobs panel, notifications of background jobs, context menus, copy/export dialogs, unsaved-changes guard on quit, session restore                                                                                             |
| Common cases     | Small terminal, no TTY, Textual missing, invalid config, tmux mouse | Read-only files, no global directory, store locked, network down, concurrent CLI run, huge projects, binary files, crash during a write, update while running, interrupted jobs                                                                                             |

Conclusion: plan 17 covers about a third of the command surface (UIC-03). The plans of this folder fill the rest.

## 3. Screen map

```text
                                   +------------------------------------------------------------------+
 Tabs (keys)                       | Shell: header, tab bar, status line, footer, toasts (plan 01)    |
                                   +------------------------------------------------------------------+
 0 Projects     1 Overview   2 Findings   3 Rules   4 Insights   5 Fixes   6 Live   7 Project   8 System
     |              |            |            |          |            |        |         |          |
     |              |            v            v          v            v        |         v          v
     |              |          File        Rule       History      Journal     |   Configuration  Doctor
     |              |          (Enter)     detail      Stats       Session     |   Init wizard    Update
     |              |                      Rule        Score       (fix)       |   Presets        Self-test
     |              |                      editor                              |   Maintenance    Info
     |              |                      Explain                             |   Paths          Shell (prompt,
     |              |                      browser                             |   Addons (3.0.0)  completion)
     |              |                                                          |                  Logs
 Overlays, from anywhere:  Run panel (R)  Jobs panel (J)  Command console (:)  Palette (Ctrl+P)  Help (?)
                           Explain viewer (E)  Notifications drawer (N)  modals (confirm, diff, error, input, file)
```

| Tab      | Key | Plan of this folder          | Content                                                          |
|----------|-----|------------------------------|------------------------------------------------------------------|
| Projects | `0` | `08-project-and-setup.md`    | Registry of projects, add, remove, open, init a new project      |
| Overview | `1` | `04-check-findings-fixes.md` | Verdict, score, limits, severity tiles, top rules and files      |
| Findings | `2` | `04-check-findings-fixes.md` | Table of diagnostics, filters, grouping, since-last              |
| Rules    | `3` | `06-rules-and-explain.md`    | Catalogue, rule detail and editor, custom rules, Explain browser |
| Insights | `4` | `07-insights.md`             | Sub-tabs History, Stats, Score                                   |
| Fixes    | `5` | `04-check-findings-fixes.md` | Fix session (diff of all safe fixes), fix journals, rollback     |
| Live     | `6` | `05-live-mode.md`            | Live mode controls, run log, notifications, hook output          |
| Project  | `7` | `08-project-and-setup.md`    | Sub-tabs Configuration, Init, Presets, Maintenance, Paths        |
| System   | `8` | `09-system.md`               | Sub-tabs Doctor, Update, Self-test, Info, Shell, Logs            |

Plan 17 numbered History `4` and Fix journal `5`; History moves under Insights (`4`) and the journal under Fixes
(`5`), so the keys stay meaningful (UIC-04, supersedes the tab list of plan 17 section 4).

## 4. Coverage matrix

Every row is a command or a flag of `jccs`. "Control" names the screen element; "Console" means only the command
console runs it, and is allowed only for flags that make no sense in an interactive application (they keep working
through the console for parity). The code holds this matrix as `Control` rows (`sources/ui/controls.py:all_controls`:
one `controls.py` per tab, `shell/controls.py`, `overlays/run_panel_controls.py`); the test `JT_UI_JCCS_Coverage`
(plan `11-testing.md`) walks `ROOT_COMMAND` and fails when a flag has no `Control` row (UIC-05). A change that adds a
flag adds its `Control` row and its row here.

### 4.1 Global

| Flag                  | Control                                                                              | Plan |
|-----------------------|--------------------------------------------------------------------------------------|------|
| `-h`, `--help`        | Help screen `?`; command help in the console (`:check --help`)                       | 01   |
| `-v`, `--version`     | System > Info, header tooltip of the logo                                            | 09   |
| `--no-color`          | `jccs ui --no-color` and the `Monochrome` toggle of the theme menu (TODO, section 7) | 03   |
| `--completion`        | System > Shell: install or print the script of a shell                               | 09   |
| `--paths`             | Project > Paths                                                                      | 08   |
| `--clean`             | Project > Maintenance: Clean generated state                                         | 08   |
| `--clean-all`         | Project > Maintenance: Back up and remove `.JCCS`                                    | 08   |
| `--restore`           | Project > Maintenance: backup list, Restore                                          | 08   |
| `--clean-backups`     | Project > Maintenance: delete the backups of one or every project                    | 08   |
| `--no-addons` (3.0.0) | `jccs ui --no-addons`; Project > Addons shows the state                              | 08   |

### 4.2 `check`

| Flag                                       | Control                                                                                    | Plan    |
|--------------------------------------------|--------------------------------------------------------------------------------------------|---------|
| `[PATH ...]`, `-r`                         | Run panel: Scope (whole project, paths picker, changed files); `jccs ui PATH`              | 04      |
| `-e`, `--include`                          | Run panel: Exclude and Include glob lists                                                  | 04      |
| `-R`, `--only`                             | Run panel: rule selector (tree with checkboxes, `Only these rules`)                        | 04      |
| `-S`, `--override`                         | Run panel: argument overrides of the run (not saved)                                       | 04      |
| `-s`, `--super-silent`, `--extreme-silent` | Console only: levels of the text output; the UI always shows everything                    | Console |
| `-V`, `--super-verbose`                    | Jobs panel: job log with trace lines; System > Logs                                        | 02, 09  |
| `-j`, `--no-log`, `--show-log`             | Run panel > Advanced: Log format, No log; System > Logs shows the run log                  | 04, 09  |
| `-c`, `--config`                           | Project > Configuration file picker; `jccs ui -c`                                          | 08      |
| `-f`, `-o`, `--report`                     | Export dialog (Findings `X`, palette `Export report`): format, path, several               | 04      |
| `--ci`                                     | Console only (non-interactive bundle)                                                      | Console |
| `--fail-on`, `--strict`, `--max-errors`    | Run panel: Outcome section                                                                 | 04      |
| `--min-severity`                           | Findings severity filters (live, no re-run); Run panel default                             | 04      |
| `--changed-only`                           | Run panel: Scope `Changed since <ref>` with a ref picker (branches, `:staged`)             | 04      |
| `--baseline`                               | Not available yet in `check`; shown disabled in Run panel > Advanced                       | 04      |
| `-p`, `--parallel` (3.3.0)                 | Run panel > Advanced: Parallel workers (`auto` or a number)                                | 04      |
| `--timeout` (3.6.0)                        | Console only (a CI time budget; a UI run is cancelled instead)                             | Console |
| `--summary-only`                           | Overview is the summary; console for the text form                                         | 04      |
| `--cache`, `--no-cache`                    | Run panel > Advanced: Cache (project, directory, off)                                      | 04      |
| `--explain`                                | Findings detail line and the `why` pane; `[jccs] explain` in Configuration                 | 04      |
| `--since-last`                             | Findings `n` toggle and Overview `NEW` tile                                                | 04      |
| `--group-by`, `--top`                      | Findings `Group` menu and `Top N` field                                                    | 04      |
| `-i`, `--interactive`                      | Fixes > Session (accept or skip each fix)                                                  | 04      |
| `--no-history`                             | Run panel: `Record in history` checkbox (UI runs never record unless checked)              | 04      |
| `--stdin-filelist`, `--null`               | Run panel: Scope `Paths from a list` (paste or file)                                       | 04      |
| `--stdin`, `--stdin-filename`              | File screen: `Check unsaved buffer` is not applicable (the UI edits nothing); console only | Console |
| `--max-annotations`                        | Export dialog option for the `github` format                                               | 04      |
| `--exit-zero`                              | Console only (exit codes do not exist in the UI)                                           | Console |
| `--fix`, `--diff`, `--no-backup`           | Fixes > Session: Apply all, Preview diff, Keep a journal checkbox                          | 04      |
| `--rollback`                               | Fixes > Journals: Roll back                                                                | 04      |
| `--unsafe-fixes`                           | Fixes > Session: Include unsafe fixes checkbox (3.7.0, plan 31 FIXQ-03)                    | 04      |
| `--show-suppressed` (3.5.0)                | Findings `Suppressed` toggle (`u`); the detail line names the directive                    | 04      |
| `--no-suppressions` (3.5.0)                | `jccs ui --no-suppressions`: every check of the session honours no directive               | 04      |

### 4.3 `watch`

| Flag                       | Control                                                         | Plan    |
|----------------------------|-----------------------------------------------------------------|---------|
| Every shared `check` flag  | Same Run panel; live mode reruns with the current run settings  | 05      |
| `--interval`, `--debounce` | Live tab: fields (session), saved to `[watch]` on request       | 05      |
| `--no-clear`               | Not applicable (the UI redraws); console for the text form      | Console |
| `--notify`, `--notify-on`  | Live tab: Desktop notifications toggle and trigger menu         | 05      |
| `--on-change`              | Live tab: Hook command field with confirmation of the first run | 05      |
| `-f json`, `--report`      | Live tab: Export each run (path, format)                        | 05      |

### 4.4 `rule`

| Flag                               | Control                                                              | Plan |
|------------------------------------|----------------------------------------------------------------------|------|
| `--list`, `--category`, `--search` | Rules tree with category filter and search                           | 06   |
| `--show`                           | Rule detail pane                                                     | 06   |
| `--create`                         | Rules: New custom rule (category, name, template preview)            | 06   |
| `--language` (3.0.0)               | New custom rule: Language field (`Not set` gives a C rule)           | 06   |
| `--set`, `--enable`, `--disable`   | Rule editor: arguments and toggles, saved to the config              | 06   |
| `--delete`, `--reset`              | Rule actions menu, with confirmation                                 | 06   |
| `--duplicate`                      | Rule actions menu: Duplicate as custom                               | 06   |
| `--validate`                       | Custom rule editor: Validate (and on save); file picker for any file | 06   |
| `--export`, `--import`             | Rule actions: Export to file; Rules: Import file                     | 06   |
| `--json`                           | Copy as JSON (rule detail context menu)                              | 06   |

### 4.5 `explain`

| Flag                          | Control                                                       | Plan |
|-------------------------------|---------------------------------------------------------------|------|
| `<code>`                      | Explain viewer (`E`, any code cell, palette)                  | 06   |
| `--list`                      | Rules > Explain browser                                       | 06   |
| `--examples`, `--no-examples` | Explain viewer: Examples section (first pair, all, hidden)    | 06   |
| `-c`, `-r`                    | Effective arguments follow the open project and configuration | 06   |
| `--json`                      | Copy as JSON                                                  | 06   |

### 4.6 Insights

| Command and flag                       | Control                                                           | Plan |
|----------------------------------------|-------------------------------------------------------------------|------|
| `history`, `--limit`, `--since`        | Insights > History: range selector, table                         | 07   |
| `history --all-scopes`                 | Partial runs toggle                                               | 07   |
| `history --graph`, `--metric`          | Chart with metric switch                                          | 07   |
| `history --projects`                   | Projects tab                                                      | 08   |
| `history --forget`, `--all`, `-y`      | History: Forget this project; Projects: Forget all, confirmations | 07   |
| `history --json`                       | Export                                                            | 07   |
| `stats`, `--by`, `--top`, `--all-rows` | Insights > Stats: sections, row limit, all rows toggle            | 07   |
| `stats --graph`                        | Bars view switch                                                  | 07   |
| `stats --fail-on`, `--min-severity`    | Stats toolbar menus                                               | 07   |
| `stats --json`, `score --json`         | Export                                                            | 07   |
| `score`, `--strict`                    | Insights > Score: strict toggle                                   | 07   |
| `score --badge`, `--shields`           | Score: Save badge, Copy shields JSON                              | 07   |
| `score --fail-under`                   | Score: threshold line on the gauge (informational)                | 07   |

### 4.7 Setup and system

| Command and flag                                                    | Control                                                                              | Plan   |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------------|--------|
| `init` and every flag                                               | Project > Init wizard (preset, hooks, completion, prompt, gitignore, force, dry run) | 08     |
| `init --list-presets`                                               | Project > Presets                                                                    | 08     |
| `doctor`, `--only`, `--offline`, `--json`, `--fix`, `-y`            | System > Doctor                                                                      | 09     |
| `doctor --no-install` (3.6.0)                                       | System > Doctor Repair always passes it (repairs that ask first are named)           | 09     |
| `update` and every flag                                             | System > Update                                                                      | 09     |
| `test` and every flag                                               | System > Self-test                                                                   | 09     |
| `info` and every flag                                               | System > Info                                                                        | 09     |
| `prompt`, `--shell`, `--symbols`, `--status`                        | System > Shell                                                                       | 09     |
| `addons` (3.0.0), `--list`, `--show`, `--check`, `--test`, `--json` | Project > Addons (table, detail, Check, Test, Copy JSON)                             | 08     |
| `addons --filter`, `--seed` (3.0.0)                                 | Project > Addons: Filter and Seed fields of the Test bar                             | 08     |
| `--ruleset` (3.0.0, every command that has it)                      | Run panel > Rules: Ruleset per language; Rules tab ruleset action                    | 04, 06 |
| `rule --list-rulesets` (3.0.0)                                      | Rules tab package and ruleset levels                                                 | 06     |
| `stats --by language`, `--by ruleset` (3.0.0)                       | Insights > Stats sections                                                            | 07     |
| `info --addons` (3.0.0)                                             | System > Info `addons` row                                                           | 09     |

## 5. Parity rule

- A dedicated control and the command console call the same backend function as the command line (plan
  `02-jobs-and-backend.md` section 6): the result of an action in the UI equals the result of the command it maps to,
  files written included (UIC-06).
- A command that changes the installation (`update`) or the project tree (`init`, `--clean-all`, `--restore`) runs as
  a job with a confirmation, and the UI reloads what it shows when it ends.
- `jccs ui` itself is not reachable from the console (no nested UI); every other command is.

## 6. Decisions

| ID       | Topic              | Decision                                                                                                                                                                            | Status      |
|----------|--------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIC-01` | Parity             | Every command of `jccs`, `test` included, is usable from `jccs ui`                                                                                                                  | implemented |
| `UIC-02` | Console            | A command console runs any `jccs` command line in process; new flags work there before a control exists                                                                             | implemented |
| `UIC-03` | Audit              | Plan 17 covers the foundation and seven screens; this folder covers the rest                                                                                                        | implemented |
| `UIC-04` | Tabs               | Nine tabs `0` to `8`: Projects, Overview, Findings, Rules, Insights, Fixes, Live, Project, System; supersedes the tab list of plan 17 section 4                                     | implemented |
| `UIC-05` | Coverage gate      | A JarTest walks `ROOT_COMMAND` and fails on a flag without a `Control` row (`sources/ui/controls.py`), the code form of the matrix                                                  | implemented |
| `UIC-06` | Same code paths    | A UI action calls the backend function of its command; `test` and `update` run the same entry point in a child interpreter (UIJ-02); never a shell                                  | implemented |
| `UIC-08` | Recording          | UI runs are not recorded in the history unless the Run panel `Record in history` is checked or the Insights action `Record a full check` runs (plans 04, 07); refines plan 17 UI-06 | implemented |
| `UIC-07` | Console-only flags | Output-level flags (`-s`, `--super-silent`, `--extreme-silent`), `--ci`, `--exit-zero`, `--stdin`, `--no-clear`, `--timeout` (3.6.0), `--baseline`, `--baseline-write`, `--no-baseline`, `--changed-lines`, `info --cache-key` (3.8.0, plan 32), `init --install-update-notice` and `--remove-update-notice` (3.8.0, plan 35) are console only (`--unsafe-fixes` until 3.6.1)| implemented |

## 7. Invariants and limits

INVARIANT: every flag of `ROOT_COMMAND` has a `Control` row, a control or `CONSOLE_ONLY`
           (`sources/ui/controls.py:missing_controls`, `JT_UI_JCCS_Coverage:JT_coverage_every_flag_has_a_control`).
INVARIANT: an action in the UI and its command give the same files and the same verdict (`JT_UI_JCCS_Parity`).
LIMIT:     console-only flags (UIC-07) have no dedicated control.
LIMIT:     the gate reads the `Control` rows, not this page: a flag can pass the gate without a row in section 4.
TODO:      the `Monochrome` toggle of the `--no-color` row (ui/03 UIV-24); `sources/ui/shell/controls.py` names it.

## 8. Open questions

1. Should the console accept shell syntax (pipes, `&&`) by delegating to `/bin/sh`? Proposed: no, `jccs` command
   lines only (plan 01 of this folder, UIN decisions).
