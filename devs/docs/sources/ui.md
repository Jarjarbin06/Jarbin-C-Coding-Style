# ui

Code:    sources/ui/, sources/subcommands/ui/
Plans:   devs/plans/17-terminal-ui.md, devs/plans/ui/README.md, devs/plans/ui/00-coverage.md,
         devs/plans/ui/01-shell-and-navigation.md, devs/plans/ui/02-jobs-and-backend.md,
         devs/plans/ui/10-common-cases.md, devs/plans/ui/11-testing.md, devs/plans/22-rulesets.md
Checked: 2026-12-10

The Textual application of `jccs ui`: shell, tabs, overlays, jobs, the command console, and the backend seams through
which the UI calls JCCS code.

## 1. Responsibility

`sources/ui/` draws the terminal UI and turns user actions into jobs that run the same JCCS code as the command line.
The start-up checks and the crash log are in `sources/subcommands/ui/handler.py` (`devs/docs/sources/subcommands.md`
§17).

- `sources/ui/` MUST be imported only by `sources/subcommands/ui/handler.py:run_ui`, after the terminal and Textual
  checks; no other command imports Textual.
- Calls to JCCS code SHOULD go through `sources/ui/backend/` (one object per area, replaceable by tests). Section 14
  lists the direct imports that exist.
- Every action that touches files or runs a command MUST be a job of `sources/ui/jobs.py:JobManager`: the UI thread
  never runs JCCS code that reads the project.
- Logic shared with a subcommand lives in its domain package (`sources/configs/`, `sources/rules/`,
  `sources/insights/`, `sources/setup/`, `sources/fixers/session.py`, `sources/watch/`), not in `sources/ui/`.
- `keymap.py`, `controls.py`, `jobs.py`, `console/runner.py`, `state.py`, `run_settings.py`, `text.py` and
  `symbols.py` MUST NOT import Textual (ui/11 UIQ-02): their tests run without it.

## 2. Files

| File                | Holds                                                                                                                          |
|---------------------|--------------------------------------------------------------------------------------------------------------------------------|
| `app.py`            | `JccsApp` (shell, tab switching, checks, jobs, quit), `JccsCommands` (palette), `run_app`                                      |
| `options.py`        | `UiOptions`: start options built by `run_ui`                                                                                   |
| `session.py`        | `ProjectSession` (open project, report, run counters, live flag), `EVENT_*` names                                              |
| `jobs.py`           | `JobKind`, `LockGroup`, `JobState`, `JobSpec`, `Job`, `JobContext`, `JobManager`, `Executor`                                   |
| `children.py`       | `child_command`, `ChildLauncher`, `ChildProcess`, `run_child`: child interpreters                                              |
| `console/runner.py` | `parse_console_line`, `classify`, `in_process_body`, `console_spec`, `ConsoleCompleter`, `ConsoleHistory`                      |
| `keymap.py`         | `KeyBinding`, `GLOBAL_KEYS`, `LIST_KEYS`, `all_keys`, `conflicts`, `parse_custom_keys`                                         |
| `controls.py`       | `Control`, `all_controls`, `missing_controls`: the coverage registry of ui/00                                                  |
| `run_settings.py`   | `RunSettings` of a project, `check_argv`, run presets, persistence in the state file                                           |
| `state.py`          | `UiState`: `<global>/ui/state.json`, schema 1                                                                                  |
| `notices.py`        | `Notice`, `NoticeCenter`: toasts kept for the notifications drawer (500)                                                       |
| `themes.py`         | JCCS themes, `jccs-ansi`, Textual themes with derived `jccs-*` variables, `resolve_theme`                                      |
| `symbols.py`        | `UNICODE`, `ASCII`, `choose_symbols` (`[ui] symbols`)                                                                          |
| `text.py`           | Formatting helpers: plurals, sizes, times, relative paths, truncation                                                          |
| `backend/`          | `Backend` and one backend per area (section 6)                                                                                 |
| `shell/bars.py`     | `HeaderBar`, `TabBar`, `SubTabBar`, `NotificationLine`                                                                         |
| `shell/tab.py`      | `TabPane` contract, `PlaceholderPane`, `PaletteEntry`, `MenuEntry`, `textual_bindings`                                         |
| `shell/controls.py` | `CONTROLS` of the shell (global flags, console-only rows)                                                                      |
| `tabs/<tab>/`       | `pane.py:Pane`, `keys.py:KEYS`, `controls.py:CONTROLS`, and the views of the tab                                               |
| `overlays/`         | Run panel, jobs panel, console drawer, notifications and help, Explain viewer, their `*_keys.py`                               |
| `modals/dialogs.py` | `JccsModal`, `ConfirmModal`, `TypedConfirmModal`, `ErrorModal`, `InputModal`, `ChoiceModal`, `ProgressModal`                   |
| `modals/tools.py`   | `DiffPreviewModal`, `ContextMenu`, `FilePickerModal`, `TooSmallScreen`                                                         |
| `widgets/`          | Reusable widgets: `FileSource`, `OutputView`, `RuleTree`, `RuleFileArea`, `IniTextArea`, `RunChart`, `ScoreGauge`, `CheckTile` |
| `styles/*.tcss`     | Textual CSS, one file per tab or overlay plus `app.tcss`                                                                       |

The tab packages, in tab order (`keymap.py:TAB_PACKAGES`): `projects`, `overview`, `findings`, `rules`, `insights`,
`fixes`, `live`, `project`, `system`.

## 3. Data flow

```text
run_ui -> UiOptions -> app.run_app -> JccsApp(options, services)
                                        |  Backend.engine(services)   (backend/__init__.py)
                                        |  UiState, ConsoleHistory, parse_custom_keys([ui] keys)
                                        v
                                     on_mount: themes, symbols, open_project / Projects tab
                                        |
key or click -> TabPane action -> JccsApp.submit(JobSpec) -> JobManager.submit
                                        |                          |  lock group, Executor thread
                                        |                          v
                                        |                 spec.body(JobContext) -> backend -> JCCS code
                                        |                          |  JobResult(exit_code, result)
                                        v                          v
                         JobManager._finished (UI thread) -> listeners, spec.on_done, JccsApp.reload(reloads)
                                        |
                                        v
                   ProjectSession updated -> JccsApp.broadcast(EVENT_*) -> TabPane.on_session_event
```

A check (`JccsApp.run_check`) builds `check_argv()` from the run settings (`run_settings.py:check_argv`: `check -r
<root>`, `-c`, the `jccs ui --ruleset` values of `ProjectSession.rulesets`, then the run's own `--ruleset
<language>=<set>`, `-R <selector>`, `-S <qualified id> <argument> <value>`, the other run settings, `--no-history`
unless `record_history`), submits a `JobKind.CHECK` job with the key
`check:<root>` and `backend/check.py:CheckBackend.check_body`. The body parses the argv with
`sources/cli/parser.py:ArgumentParser` and calls `sources/subcommands/check/handler.py:run_check(...,
observe=)`, which hands back the analysed and the shown `CheckReport` of the run. `_check_done` keeps the result only
when its generation is the newest, then broadcasts `EVENT_REPORT`.

## 4. Shell

- `app.py:TAB_INFO` gives, per tab: id, title, short title, whether it needs a project, whether it needs a valid
  configuration. `disabled_tabs` derives the disabled tabs from `ProjectSession`; `show_tab` refuses them with a toast.
  `history` is an alias of `insights` with the sub-tab `history`.
- `_pane_class` imports `sources/ui/tabs/<id>/pane.py:Pane` and sets the `TAB_INFO` attributes; a missing module
  gives a `PlaceholderPane`.
- `open_project` resets the session, validates the configuration (`CoreBackend.validate_config`), saves
  `last_project`, broadcasts `EVENT_PROJECT`, then shows the last tab of the project and runs a check. An invalid
  configuration shows Project > Configuration and runs nothing (UIE-04). `CoreBackend.validate_config` loads the file,
  then resolves its selectors with `sources/engine/plan.py:build_plan`, so a bare 2.x rule ID is refused there.
- `HeaderBar.parts` builds the header; parts are dropped in `HEADER_DROP_ORDER` when the line is too long.
  `TabBar` uses the short titles below `SHORT_TABS_BELOW` (120) columns.
- `toast` adds a `Notice` to `NoticeCenter`, shows a Textual notification and rings the bell on errors when `[ui]
  bell` is true. `confirm` and `show_error` push `ConfirmModal` and `ErrorModal`.
- `_check_size` pushes `TooSmallScreen` below `MINIMUM_SIZE` (80x24) and removes it when the size fits.
- `action_quit` sums `TabPane.unsaved_changes()`; a non-zero sum asks first. `_quit_now` waits while a `WRITE` or
  `INSTALL` job runs, cancels the other jobs, saves `UiState` and exits with `ExitCode.OK`.
- After a successful `install` reload (`RELOAD_INSTALL`), `restart_pending` refuses every new job and `ask_restart`
  offers the restart; `run_app` then calls `os.execv(sys.executable, sys.orig_argv)`.
- Crashes: `_handle_exception` keeps the traceback in `crash`, Textual restores the terminal, and `run_app` raises
  `RuntimeError(crash)` for `run_ui` to write the crash log.
- `UiState` (`state.py`) keeps `last_project`, per-project `tab` and run settings, `recent_projects` and per-tab
  values. An unreadable file is ignored (`problem`), a newer schema is left untouched and never saved (`writable`).
- `ConsoleHistory` keeps the last `CONSOLE_HISTORY_KEPT` (200) console lines in `<global>/ui/console-history`.
- `CoreBackend.global_info` reads the global directory and `config.ini`; problems become start-up toasts and a
  degraded mode without state (`state_file` returns None).

## 5. Jobs and lock groups

`JobSpec` holds the kind, title, equivalent argv, body, optional group, cwd, `interactive`, exclusive `key`,
`on_done` and `reloads`. `KIND_GROUPS` gives the default group of each kind.

| Group      | Kinds                                                     | Scheduling (`JobManager._can_start`)                             |
|------------|-----------------------------------------------------------|------------------------------------------------------------------|
| `analysis` | `check`                                                   | Always; shared file lock with other checks                       |
| `write`    | `fix`, `rollback`, `config-write`, `maintenance`          | One at a time; exclusive file lock; not cancellable once running |
| `install`  | `update`                                                  | Only when nothing runs; refuses new jobs while queued or running |
| `free`     | `read`, `doctor`, `selftest`, `export`, `console`, `live` | At most `FREE_PARALLEL` (4) at once; no file lock                |

- `_schedule` starts queued jobs in submission order; a `write` or `install` job that cannot start blocks the jobs
  queued after it.
- `_FileLock` is a readers-writer lock: `analysis` jobs share it, `write` and `install` jobs take it alone.
- A job with the `key` of an unfinished job cancels it and marks it `superseded`: its `on_done` is not called.
- States: `DONE` for exit codes in `RESULT_EXIT_CODES` (`0`, `10`, `84`), `FAILED` for other codes or an exception,
  `CANCELLED` (exit `130`) after a cancel.
- `_services_for` gives each job its own `Services`: `JobStream` stdout and stderr into `OutputBuffer` (last
  `OUTPUT_LINES_KEPT` lines), `JobInput` stdin (answers of the console or a modal), a copied environment with
  `FORCE_COLOR=1` unless colour is off, and the job cwd.
- `JobManager` keeps `FINISHED_JOBS_KEPT` (100) finished jobs. Listeners and `on_done` run in the UI thread through
  the `post` callback (`JccsApp._post`).
- `JccsApp.reload` maps `reloads` tags (`console/runner.py:RELOAD_*`): `report` runs a check, `project` validates the
  configuration and broadcasts `EVENT_CONFIG`, `history` broadcasts `EVENT_HISTORY`, `install` asks for the restart.

## 6. Backend seams

`backend/__init__.py:Backend` holds one object per area; `Backend.engine(services, launcher)` builds the production
set, and tests pass fakes to `JccsApp(backend=...)` (UIQ-15).

| Attribute  | Class (file)                      | Wraps                                                                                                                                           |
|------------|-----------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `core`     | `CoreBackend` (`core.py`)         | Global directory and `config.ini`, state files, discovery, config validation, `command_body`, `child_body`                                      |
| `check`    | `CheckBackend` (`check.py`)       | `run_check` with `observe=`, findings model, file reads, refs, trend, exports, `--report` argv, configuration writes of the Run panel           |
| `fixes`    | `FixesBackend` (`fixes.py`)       | `sources/fixers/session.py` fix session, apply with a journal, journals, rollback                                                               |
| `live`     | `LiveBackend` (`live.py`)         | `sources/watch/` poller and `WatchStepper`, watch config helpers, notifier, hook runner, exports                                                |
| `rules`    | `RulesBackend` (`rules.py`)       | Rules model, change set, `sources/configs/rule_settings.py`, `custom_rules.py`, `sources/rules/validation.py`, `payload.py`, `sources/explain/` |
| `insights` | `InsightsBackend` (`insights.py`) | `sources/insights/` store, snapshot, `history_view`, `stats_payload`, `score_payload`, forget                                                   |
| `project`  | `ProjectBackend` (`project.py`)   | Project registry, configuration drafts (`sources/configs/editor.py:edit_config_file`), `sources/setup/project_init.py`, presets, cleanup, paths |
| `system`   | `SystemBackend` (`system.py`)     | Doctor (`doctor_context`, `apply_repairs`), update, self-test, `sources/setup/info.py`, completion, prompt, logs                                |

Each backend returns job bodies (`*_body` methods, `Callable[[JobContext], JobResult]`) or plain data; screens
never call JCCS code in the UI thread for project data.

## 7. Console and child processes

- `console/runner.py:parse_console_line` splits the line (`shlex`), drops a leading `jccs`, refuses `ui` and empty
  lines (`ConsoleRefused`), and `classify` gives the kind, group and reloads from the parsed argv: `check` is
  `analysis`; `check --fix`, `check --rollback`, the global `--clean`, `--clean-all`, `--restore`, `--clean-backups`,
  `rule` with a write flag (`RULE_WRITE_FLAGS`), `init` without `--dry-run` or `--list-presets`, `history --forget`
  and `doctor --fix` are `write` (`check --fix --diff` is `free`); `update` without `--check` or `--notes` is
  `install`; the rest is `free`.
- `in_process_body` calls `sources/application.py:main(argv, context.services)`: same entry point, same error output
  as the command line (UIC-06).
- `test` and `update` (`CHILD_COMMANDS`) run in a child: `children.py:child_command` is `[sys.executable, "-I", "-c",
  <import of sources.application.run>, *argv]`, never a shell. `run_child` copies the output lines to the job
  streams; on cancel the watchdog sends `SIGINT`, `SIGTERM`, then `SIGKILL`, `CANCEL_GRACE` (3 s) apart.
- `ConsoleCompleter` completes from the command specifications (`sources/cli/completion.py:collect_commands`), the
  same data as the shell completion.

## 8. Keymap and controls registries

- The keymap is data: `keymap.py:all_keys` returns `GLOBAL_KEYS`, `LIST_KEYS`, every `tabs/<tab>/keys.py:KEYS` and
  every `overlays/<name>_keys.py:KEYS` (`OVERLAY_KEY_MODULES`). The help screen, the footer and the palette are built
  from it. A `KeyBinding` has an action, Textual key names, a scope (`global`, `list`, a tab id, `<tab>.<sub-tab>` or
  an overlay name), a description, and `show`, `palette`, `overrides_global`.
- `conflicts` reports a key bound twice in one scope, and a scope key equal to a global key unless
  `overrides_global` is set (UIN-02).
- `parse_custom_keys` applies `[ui] keys` to the global scope only; refused entries become start-up warnings.
- `controls.py:all_controls` gathers every `tabs/<tab>/controls.py:CONTROLS`, `shell/controls.py` and
  `overlays/run_panel_controls.py`. A `Control` maps a command or flag (`command`, `flag`) to a screen element, or to
  `CONSOLE_ONLY`. `missing_controls(ROOT_COMMAND)` lists every command and flag without a row (the `ui` command
  itself is skipped): the coverage gate of ui/00 (UIC-05).

## 9. Tabs contract

A tab is a package `sources/ui/tabs/<id>/` with:

| File          | Contract                                                             |
|---------------|----------------------------------------------------------------------|
| `pane.py`     | `Pane(TabPane)`: `SUB_TABS`, `compose`, hooks below                  |
| `keys.py`     | `KEYS`: bindings of the tab scope and of its `<id>.<sub-tab>` scopes |
| `controls.py` | `CONTROLS`: the commands and flags the tab offers                    |

`TabPane` hooks (`shell/tab.py`): `on_session_event(event)` for every `EVENT_*` broadcast, `on_tab_shown`,
`select_sub_tab`, `unsaved_changes` (quit guard), `palette_entries`, `default_focus`. Optional methods the app
looks up by name: `go_back` (`q` and `Escape`), `selected_code` (`E`), and on the Live pane `toggle_live` and
`run_now`. The app writes `TAB_ID`, `TITLE`, `SHORT`, `REQUIRES_PROJECT` and `NEEDS_VALID_CONFIG` from `TAB_INFO`.

## 10. Themes and symbols

- `themes.py:all_themes` registers `jccs-dark` (`UI_DEFAULT_THEME`), `jccs-light`, `jccs-high-contrast`,
  `jccs-ansi` and every Textual built-in theme with the `jccs-*` variables of `derived_variables`. The CSS of
  `styles/` uses only those variables.
- `resolve_theme(flag, setting)`: `--theme`, else `[ui] theme` (unknown: warning, default), else the default.
  `on_mount` passes `state.get("theme")` before `[ui] theme`.
- Monochrome (`UiOptions.monochrome`) adds the `-mono` class, sets `NO_COLOR` for the process and turns animations
  off; `[ui] animations = false` turns them off too. `[ui] mouse = false` or `--no-mouse` runs Textual without mouse.
- `symbols.py:choose_symbols` picks `ASCII` for `[ui] symbols = ascii`, or under `auto` on a non-UTF-8 output or
  `TERM=linux`.

## 11. Rulesets

The rulesets of plan 22 reach the UI at four points:

| Point                   | Code                                                            | Behaviour                                                                    |
|-------------------------|-----------------------------------------------------------------|------------------------------------------------------------------------------|
| `jccs ui --ruleset`     | `sources/subcommands/ui/handler.py:run_ui`                      | Checked with `parse_ruleset_values` on the built-in sets; `UsageError` (2)   |
| Session                 | `UiOptions.rulesets`, `ProjectSession.rulesets`                 | Added to every check argv, the Rules model and the Run panel fields          |
| Run panel Rules section | `overlays/run_panel.py`, `run_settings.py:RunSettings.rulesets` | One `Select` per language with several sets; `rulesets` is an analysis field |
| Rules model             | `backend/rules.py:RulesBackend.build_model`, `RulesetInfo`      | Plan built with the session and run sets (`_with_rulesets`)                  |

- Order of the sets (`backend/check.py:CheckBackend.ruleset_values`, SET-13): `jccs ui --ruleset`, then `[rulesets]`
  of the configuration file as written (`configured_rulesets`), then the default set. The source is shown next to
  the field as `ui --ruleset: <set>`, `config: <set>` or `default: <set>`.
- `RunSettings.to_argv` writes the session values first, then the run's `--ruleset <language>=<set>`: the last one of
  a language wins. `RunSettings.normalized` drops a run set equal to the configured one. `summary("rules")` prefixes
  `c=<set>` (`ruleset_text`) when a set is not the default.
- `RunSettings.only` holds selectors (qualified IDs or groups `jccs:epitech/functions/*`); `overrides` holds
  `(qualified id, argument, value)`. The Run panel lists only the rules of the chosen sets and the custom rules in
  scope (`RuleEntry.in_scope`), plus the rules the selection already names.
- `run_settings.py:restore` drops a saved `-R` or `-S` value with a bare 2.x ID (`is_bare_selector`) with the line
  `rule <selector> uses a 2.x rule ID` (or `override ...`); Overview shows it as `Dropped: ...`.
- Catalogue tree (`tabs/rules/catalogue.py`): package > ruleset > category (`RuleView.group_keys`); `project` has no
  set level. Packages are ordered by `package_key`, sets with the selected ones first; a set that is not selected is
  closed. A rule outside the selected sets has `RuleView.selected` false and the state `NOT_SELECTED`; Space on it
  records `enabled = true` for that rule (`rule --enable <id>`).
- `PendingChange.command` and the rule actions (`tabs/rules/actions.py`) give `rule --enable|--disable|--set|--reset|
  --delete|--export|--duplicate|--show <qualified id>`.
- Duplicate (`RulesBackend.duplicate_target`, SET-14) has no name to ask: the copy is `project:<category>/<name>`,
  code `<custom_prefix><code>`, the old code as alias; a custom rule or an existing file is refused with a toast.
- Rule details show `Ruleset <qualified set>` and the source path under `sources/rules/sets/`. The Explain sub-tab
  groups built-in codes by `<set>/<category>`.
- Insights > Stats adds the `ruleset` section (`tabs/insights/model.py:STATS_SECTIONS`); with every section asked,
  `InsightsBackend` uses `sources/insights/stats.py:default_sections`, which keeps it only for several sets.
- E139 (`backend/core.py:from_jccs_2`, `MIGRATION_MARKERS`): a loader message of a schema 1 or 2 file or a bare 2.x
  ID gives the toast `MIGRATION_BANNER`, and `ConfigurationView` shows the raw editor with the banner, the loader
  message and `Open the migration guide` (`open_migration_guide` opens `MIGRATION_GUIDE`). The file is never written.

## 12. Tests

- `tests/JT/UI/` (`JT_UI` area, `devs/docs/tests.md` §5.8): Textual pilots (`helpers.py:run_pilot`) with fake
  executors, clocks, child launchers and backends; parity groups compare files and outputs with the command line;
  `Visual` compares text snapshots.
- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Ui.py`: the start-up checks of `run_ui` through `main`.

## 13. Extension points

| Change                  | Where                                                                                                                    |
|-------------------------|--------------------------------------------------------------------------------------------------------------------------|
| New flag of any command | A `Control` row in the `controls.py` of the tab that offers it, or `CONSOLE_ONLY`; `JT_UI_JCCS_Coverage` fails otherwise |
| New key                 | A `KeyBinding` in the `keys.py` of the scope; `JT_UI_JCCS_Keymap` checks conflicts                                       |
| New call to JCCS code   | A method of the area backend returning a job body; the logic in its domain package                                       |
| New job kind            | `JobKind` and `KIND_GROUPS`; `console/runner.py:classify` when the console can run it                                    |
| New tab                 | `TAB_PACKAGES`, `TAB_INFO`, a package with `pane.py`, `keys.py`, `controls.py`, a style file                             |
| New theme               | `themes.py:_VALUES` (and `_DARK`), with every role of `_ROLES`                                                           |

## 14. Invariants and limits

INVARIANT: only `sources/subcommands/ui/handler.py:run_ui` imports `sources.ui`; other commands never import Textual
(`JT_APPLICATION_JCCS_Ui:JT_ui_lazy_import`).
INVARIANT: a `write` job is never cancelled once running, and at most one runs
(`JT_UI_JCCS_JobsModel:JT_jobs_cancel_rules`, `JT_jobs_writes_one_at_a_time`).
INVARIANT: nothing starts while an `install` job is queued or running (`JT_jobs_install_exclusive`).
INVARIANT: a UI check, fix, init, export, rule save or forget writes the same files as the matching command line
(`JT_UI_JCCS_Parity`).
INVARIANT: no file is written without a confirmation, and fixes from the UI keep a journal unless `Keep a journal` is
off (`JT_UI_JCCS_Writes`).
INVARIANT: every flag of every command has a control or a console-only row (`JT_UI_JCCS_Coverage`).
INVARIANT: no key conflict in the keymap (`JT_UI_JCCS_Keymap:JT_keymap_no_conflict`).
INVARIANT: UI checks run with `--no-history` unless `Record in history` is set, and `record_history` is never restored
from the state file (`run_settings.py:NOT_RESTORED`, `JT_UI_JCCS_Check:JT_run_settings_record_history`).
LIMIT:     screens import some JCCS modules directly besides the backend: `sources.engine.api.CheckReport` (types),
`sources.application.main` (console), `sources.cli`, `sources.outputs.terminal.layout.ascii_only`,
`sources.setup.info.flatten`; the backend imports the `check`, `doctor`, `watch`, `test` and `update` handlers.
LIMIT:     clipboard copies use OSC 52 (`App.copy_to_clipboard`); the UI cannot know whether the terminal accepted it.
LIMIT:     the mouse inside tmux needs `set -g mouse on`; the UI does not detect tmux.
LIMIT:     a theme chosen in the palette is kept as the `theme` override of the state file (`JccsApp.choose_theme`); it
wins over `[ui] theme` until the file is deleted.
TODO:      ui/10 E113 (help line about tmux mouse) and E114 (copy toast naming OSC 52, `Show text` fallback) are not
implemented.
INVARIANT: a JCCS 2.x configuration (schema 1 or 2, or a bare 2.x ID) is never rewritten by the UI
(`JT_UI_JCCS_Cases:JT_case_configuration_from_jccs_2`).
INVARIANT: run settings saved with a bare 2.x rule ID are dropped on restore, never run
(`JT_UI_JCCS_Check:JT_run_settings_restore_drops`).
INVARIANT: Space on a rule of a set that is not selected changes `enabled` of that rule only
(`JT_UI_JCCS_Rules:JT_rules_tree_groups_package_ruleset_category`).
LIMIT:     `jccs ui --ruleset` is checked against the built-in sets only (`run_ui`), before any project is open.
TODO:      the `Ruleset` action on a language node of the Catalogue tree (write `[rulesets]` after a diff preview) is
not implemented (ui/06, plan 22 SET-13).
TODO:      Project > Configuration shows `U upgrade to schema 3` even when the file is at schema 3
(`tabs/project/configuration.py:ConfigurationView`, ui/08).
