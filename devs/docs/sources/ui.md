# ui

Code:    sources/ui/, sources/subcommands/ui/
Plans:   devs/plans/17-terminal-ui.md, devs/plans/ui/README.md, devs/plans/ui/00-coverage.md,
         devs/plans/ui/01-shell-and-navigation.md, devs/plans/ui/02-jobs-and-backend.md,
         devs/plans/ui/10-common-cases.md, devs/plans/ui/11-testing.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md, devs/plans/25-inline-suppression.md, devs/plans/32-team-adoption.md,
         devs/plans/34-format-and-lsp.md, devs/plans/35-update-notice.md, devs/plans/38-memory.md
Checked: 2026-12-24

The Textual application of `jccs ui`: shell, tabs, overlays, jobs, the command console, and the backend seams through
which the UI calls JCCS code.

## 1. Responsibility

`sources/ui/` draws the terminal UI and turns user actions into jobs that run the same JCCS code as the command line.
The start-up checks and the crash log are in `sources/subcommands/ui/handler.py` (`devs/docs/sources/subcommands.md`
§17).

- `sources/ui/` MUST be imported only by `sources/subcommands/ui/handler.py:run_ui`, after the terminal and Textual
  checks; no other command imports Textual.
- Calls to JCCS code SHOULD go through `sources/ui/backend/` (one object per area, replaceable by tests). Section 15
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
| `shell/bars.py`     | `HeaderBar`, `TabBar`, `SubTabBar`, `NotificationLine`, `JccsFooter`                                                           |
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
run_ui -> start_check_workers (forkserver, §5.1) -> UiOptions -> app.run_app -> JccsApp(options, services)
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
- Lazy tabs: `compose` creates every pane but mounts only Projects and the panes without `TabPane.LAZY` (Overview,
  Live). Findings, Rules, Insights, Fixes, Project and System are mounted by `mount_pane` the first time they are
  needed, which starts the UI with about 150 widgets instead of 800. `show_tab(tab, sub_tab, then)` mounts the pane
  first and shows it once mounted, unless another tab was asked for meanwhile; `then` runs after it.
  `when_pane_ready(tab, callback)` runs a callback that touches the widgets of a pane now, or after its mount.
  `mounts_pending` tells whether a mount runs. With `UiOptions.prefetch_tabs` (True from `run_ui`), `_prefetch_next`
  mounts the remaining lazy panes one by one, `PREFETCH_DELAY` (1 s) after start, only after `PREFETCH_QUIET` (1 s)
  without key or mouse input (`on_event`), so that first shows are instant.
- `JccsFooter` replaces Textual's `Footer`: Textual rebuilds every key widget on each focus change; `JccsFooter`
  compares the shown bindings (`bindings_signature`), groups the changes of one refresh, and updates the key widgets
  in place (`_update_keys`), mounting or removing only the difference in count. Bindings with a group fall back to a
  rebuild. `SubTabBar.mark_active` marks the visible sub-tab without a worker when the buttons are already the right
  ones (`refresh_shell` runs each second); `Banner.show_text` changes styles and text only when they differ, and shows the text as plain `Text` (messages
  quote sections such as `[jccs]`, which markup would swallow).
- A job body gives a warning with `JobContext.notice(text)` (`Job.notice`); `_job_changed` shows it once as a
  warning toast (`_notices_shown`). `CheckBackend.check_body` passes it as `run_check(notice=...)`: the long-run
  warning of `jccs check` shows as a toast while the check runs.
- A pane not mounted has no parent: `TabPane.app` falls back to the app given by `bind_app` (called by `compose`),
  for session events posted from job threads.
- `open_project` resets the session, validates the configuration (`CoreBackend.validate_config`), saves
  `last_project`, broadcasts `EVENT_PROJECT`, then shows the last tab of the project and runs a check. An invalid
  configuration shows Project > Configuration and runs nothing (UIE-04). `CoreBackend.validate_config` loads the file,
  then resolves its selectors with `sources/engine/plan.py:build_plan`, so a bare 2.x rule ID is refused there.
- Update notice (plan 35, NOTICE-07): `JccsApp.update_notice` is
  `sources/integrations/update/notice.py:known_notice(services.env)`, read once in `__init__`, never refreshed and
  never written. While it is set, the `product` part of `HeaderBar.parts` is `jccs <version> <symbols["update"]>`
  (`⬆`, ASCII `^`, key `update` of `symbols.py`), and `tabs/system/pane.py:Pane.compose` yields a `Banner` of level
  `information`, id `system-update-notice`, with `<notice text> (Update sub-tab).` above the sub-tabs (empty text
  otherwise). The UI never starts a check: the `jccs ui` process does it in `sources/setup/update_notice.py`
  (`SCREEN_COMMANDS`: check only, no question, no notice line).
- `HeaderBar.parts` builds the header; parts are dropped in `HEADER_DROP_ORDER` when the line is too long. The
  `progress` part is `check_progress_text(app.jobs.running())`: the `CheckProgress.text()` of the first running CHECK
  job whose `JobProgress` has a total; a click opens the jobs panel. `CheckBackend.check_body` passes
  `run_check(progress=_job_progress(context))`, which sets the job progress (step, files done, files of the step) only
  when the step or its percentage changes, so the header redraws at most about a hundred times per step. The same
  callback calls `JobContext.check_cancelled` first: the engine reports after every file, so a cancelled check raises
  `JobCancelled` at the next file and ends `CANCELLED` (3.6.0; before, it ran to its end). The jobs
  panel (`overlays/jobs_panel.py:job_result_text`) shows `<phase> [<done>/<total>] <percent>%`.
- `overlays/jobs_panel.py:JobsTable` adds a stop column first (`STOP_COLUMN`, the `close` symbol, header empty): bold
  when `can_stop(job)` (queued, or running and not a write), dim otherwise. `JobsTable.on_click` reads the `row` and
  `column` of the click meta and posts `StopClicked(job_id)` on the first click; `JobsPanel.stop_job`, shared with the
  `c` key, calls `JobManager.cancel` and, when it refuses, says why in a toast (`has already ended`, `is stopping`, or
  `A write cannot be cancelled once started.`).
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

### 5.1 Check workers

A check job runs `check_project` in a job thread, and its process pool (`devs/docs/sources/engine.md` §3.5.1) MUST NOT
fork from a thread of the running app (plan 26 §5.3: a fork copies the locks other threads hold).

- `sources/subcommands/ui/handler.py:start_check_workers` runs in `run_ui` after the start-up checks, before
  `run_app` (so before Textual starts any thread). It calls `sources/engine/pool.py:start_forkserver` with
  `FORKSERVER_PRELOAD` (engine, pool, the modules a check imports on its way) and the manifest module of each
  installed addon candidate without a problem (none with JCCS_DISABLE_ADDONS or `--no-addons`). The server is a fresh
  single-threaded interpreter that imports them once; a module it cannot import is skipped.
- `start_forkserver` sets the process-wide `PoolStart.FORKSERVER`: every check of the UI process then starts its
  workers from the server; each worker rebuilds the run (`api.rebuild_run`) and the UI progress (`on_progress`,
  `_job_progress`) is still called in the job thread, by batch.
- In a binary compiled by Nuitka (`sources/utils/build_info.py:compiled_binary`, plan 33 ARCH-02), `sys.executable`
  is that binary, which takes jccs arguments and no Python option: `start_forkserver` starts no server and returns
  `a compiled binary cannot start a forkserver`, so the checks of the UI run serial with the warning below.
- When the server cannot start, `start_forkserver` sets `PoolStart.SERIAL` (every check runs serial, no crash) and
  `start_check_workers` returns `Checks run on one core: the check workers could not start (<error>).`, kept in
  `UiOptions.pool_warning` and shown as a warning toast at first paint with the other start-up problems
  (`JccsApp.on_mount`), so it stays in the notifications drawer.
- One pool per check (per `execute_plan` call), not per session: the server lives for the session, the workers for
  one check.

Memory budget (3.9.2, plan 38 MEM-07): `jccs ui --max-memory <size>` is kept as written in `UiOptions.max_memory`,
then `ProjectSession.max_memory`. `run_settings.py:check_argv`, `RunSettings.to_argv(max_memory=)` and
`RunSettings.command_line(max_memory=)` add `--max-memory <size>` to every check of the session, and the run panel
shows and copies it (`overlays/run_panel.py`). Without the flag, each check takes `[jccs] max_memory` of the project or
of the global config (`engine.md` §3.5.3). A check stopped by the budget ends its job with exit `4` and
no `CheckRun` (`backend/check.py`, `report_error` writes the message of `MemoryLimitError` to the job's stderr); the
UI process is measured only while a check runs.

## 6. Backend seams

`backend/__init__.py:Backend` holds one object per area; `Backend.engine(services, launcher)` builds the production
set, and tests pass fakes to `JccsApp(backend=...)` (UIQ-15).

| Attribute  | Class (file)                      | Wraps                                                                                                                                           |
|------------|-----------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `core`     | `CoreBackend` (`core.py`)         | Global directory and `config.ini`, state files, discovery, config validation, `command_body`, `child_body`                                      |
| `check`    | `CheckBackend` (`check.py`)       | `run_check` with `observe=`, findings model, file reads, refs, trend, exports, `--report` argv, configuration writes of the Run panel           |
| `fixes`    | `FixesBackend` (`fixes.py`)       | `sources/fixers/session.py` fix session (safe, or with the unsafe fixes), apply with a journal, journals, rollback                              |
| `live`     | `LiveBackend` (`live.py`)         | `sources/watch/` poller and `WatchStepper`, watch config helpers, notifier, hook runner, exports                                                |
| `rules`    | `RulesBackend` (`rules.py`)       | Rules model, change set, `sources/configs/rule_settings.py`, `custom_rules.py`, `sources/rules/validation.py`, `payload.py`, `sources/explain/` |
| `insights` | `InsightsBackend` (`insights.py`) | `sources/insights/` store, snapshot, `history_view`, `stats_payload`, `score_payload`, forget                                                   |
| `project`  | `ProjectBackend` (`project.py`)   | Project registry, configuration drafts (`sources/configs/editor.py:edit_config_file`), `sources/setup/project_init.py`, presets, cleanup, paths |
| -          | functions of `addons.py`          | `jccs addons` run in the job thread (`run_addons_command`, `addons_body`), rows, banners of section 12                                          |
| `system`   | `SystemBackend` (`system.py`)     | Doctor (`doctor_context`, `apply_repairs`), update, self-test, `sources/setup/info.py`, completion, prompt, logs                                |

Each backend returns job bodies (`*_body` methods, `Callable[[JobContext], JobResult]`) or plain data; screens
never call JCCS code in the UI thread for project data.

## 7. Console and child processes

- `console/runner.py:parse_console_line` splits the line (`shlex`), drops a leading `jccs`, refuses `ui` and empty
  lines (`ConsoleRefused`), and `classify` gives the kind, group and reloads from the parsed argv: `check` is
  `analysis`; `check --fix`, `check --rollback`, the global `--clean`, `--clean-all`, `--restore`, `--clean-backups`,
  `rule` with a write flag (`RULE_WRITE_FLAGS`), `init` without `--dry-run` or `--list-presets`, `history --forget`
  and `doctor --fix` are `write` (`check --fix --diff` is `free`); `format` (kind `fix`, reload `report`) is `write`,
  and `free` with `--check`, `--diff` or `--stdin`; `update` without `--check` or `--notes` is `install`; the rest is
  `free`.
- `in_process_body` calls `sources/application.py:main(argv, context.services)`: same entry point, same error output
  as the command line (UIC-06).
  The services of a job (`jobs.py`) keep `Services.user_session` False, so an in-process command never runs
  `application._after_command` (no update check, question or notice line).
- `test` and `update` (`CHILD_COMMANDS`) run in a child: `children.py:child_command` is `[sys.executable, "-I", "-c",
  <import of sources.application.run>, *argv]`, never a shell; in a compiled binary (`compiled_binary`), the binary
  itself with `argv`. `ChildLauncher.start` and `backend/system.py:PtyChildLauncher` add `JCCS_NO_UPDATE_CHECK=1` to
  the environment of every child, so no child starts an update check, asks or prints the notice line (plan 35).
  `run_child` copies the output lines to the job
  streams; on cancel the watchdog sends `SIGINT`, `SIGTERM`, then `SIGKILL`, `CANCEL_GRACE` (3 s) apart.
- `ConsoleCompleter` completes from the command specifications (`sources/cli/completion.py:collect_commands`), the
  same data as the shell completion.
- `overlays/console.py:ConsoleDrawer` follows its job every 0.1 s (`_follow`: new output lines, then the exit badge
  and `ConsoleState.job_id` back to None). `_job`, the running job that Enter (stdin answer) and `Ctrl+C` (cancel)
  act on, follows a job that ended since the last tick first, so a line typed right after the end runs as a new
  command instead of going to the stdin of the ended one (`JT_shell_console_line_after_end`).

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
- Console-only rows of plan 32 (3.8.0): `check --baseline`, `--baseline-write`, `--no-baseline` and
  `--changed-lines` in `overlays/run_panel_controls.py`, `info --cache-key` in `tabs/system/controls.py`.
  `JT_UI_JCCS_Coverage:CONSOLE_ONLY_FLAGS` lists them. The Run panel has no disabled control left:
  `overlays/run_panel.py:DISABLED_FLAGS` is empty (the disabled `Baseline` control of K31 is gone).

## 9. Tabs contract

A tab is a package `sources/ui/tabs/<id>/` with:

| File          | Contract                                                             |
|---------------|----------------------------------------------------------------------|
| `pane.py`     | `Pane(TabPane)`: `SUB_TABS`, `compose`, hooks below                  |
| `keys.py`     | `KEYS`: bindings of the tab scope and of its `<id>.<sub-tab>` scopes |
| `controls.py` | `CONTROLS`: the commands and flags the tab offers                    |

`TabPane` hooks (`shell/tab.py`): `on_app_start` once at start (mounted or not), `on_session_event(event)` for every
`EVENT_*` broadcast, `on_tab_shown`, `select_sub_tab`, `unsaved_changes` (quit guard), `palette_entries`,
`default_focus`. A `LAZY` pane receives `on_app_start`, `on_session_event`, `unsaved_changes` and `palette_entries`
before it is mounted: session-wide work (System start-up doctor timer and crash log, Project `restore_config_file`,
Fixes `AFTER_CHECK`) runs before the `is_mounted` test, widget work after it, and palette actions go through
`show_tab(..., then=...)` or `when_pane_ready`. Optional methods the app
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
- `UiOptions.startup_doctor` (True from `run_ui`) lets `SystemPane.start_startup_doctor` run the start-up
  `doctor --offline` (UIS-02), mounting the System pane; `tests/JT/UI/helpers.py:make_app` turns it off unless the
  test asks for it, and turns `prefetch_tabs` off.
- `--no-addons` is handled before the app starts: `sources/subcommands/ui/handler.py:run_ui` adds
  `JCCS_DISABLE_ADDONS=1` to `Services.env`, so every job of the session runs without addons. `shell/controls.py`
  declares it (`shell.no_addons`) next to `no_color`, for `JT_UI_JCCS_Coverage`.
- `symbols.py:choose_symbols` picks `ASCII` for `[ui] symbols = ascii`, or under `auto` on a non-UTF-8 output or
  `TERM=linux`.

## 11. Rulesets

The rulesets of plan 22 reach the UI at five points:

| Point                   | Code                                                            | Behaviour                                                                    |
|-------------------------|-----------------------------------------------------------------|------------------------------------------------------------------------------|
| `jccs ui --ruleset`     | `sources/subcommands/ui/handler.py:run_ui`                      | Checked with `parse_ruleset_values` on the built-in sets; `UsageError` (2)   |
| Session                 | `UiOptions.rulesets`, `ProjectSession.rulesets`                 | Added to every check argv, the Rules model and the Run panel fields          |
| Run panel Rules section | `overlays/run_panel.py`, `run_settings.py:RunSettings.rulesets` | One `Select` per language with several sets; `rulesets` is an analysis field |
| Rules model             | `backend/rules.py:RulesBackend.build_model`, `RulesetInfo`      | Plan built with the session and run sets (`_with_rulesets`)                  |
| Catalogue Ruleset (`L`) | `tabs/rules/catalogue.py:CatalogueView.action_ruleset`          | `[rulesets] <language> = <set>` through `ConfigurationView.propose_change`   |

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
  records `enabled = true` for that rule (`rule --enable <id>`). `refresh_view` builds the tree once (labels
  included) and redraws the pending line; `on_resize` redraws only when the size differs from the one drawn
  (`_drawn_size`), so showing the tab again does not rebuild the tree twice.
- `PendingChange.command` and the rule actions (`tabs/rules/actions.py`) give `rule --enable|--disable|--set|--reset|
  --delete|--export|--duplicate|--show <qualified id>`.
- New custom rule (`tabs/rules/modals.py:NewRuleModal`, `n`): category, name and a Language select of `Not set (C)`
  (`NO_LANGUAGE`) and `RulesBackend.languages()` (the vanilla languages); the preview is
  `RulesBackend.skeleton(category, name, language)` and the job `create_body(model, category, name, language)`, as
  `rule --create --language` (control `rules.custom.new.language`, `tabs/rules/controls.py`).
- Ruleset action (SET-13): on a package node (`node_languages`: the languages of its sets; a ChoiceModal picks one when
  there are several) or a ruleset node (its language), a ChoiceModal of `ruleset_choices` (the set of the node
  highlighted), then `write_ruleset` proposes `draft.set_value("rulesets", <language>, ruleset_value(...))`: empty for
  the default set, the bare name when no other package has a set of that name for the language, else the qualified
  name. Refused by `ruleset_refusal`: `write_refusal`, no project, or pending rule changes (their save would conflict
  with the file). The node menu has `Ruleset of <languages>...` (key `L`). A session `--ruleset` of the language still
  wins: a toast says so after the save.
- Duplicate (`RulesBackend.duplicate_target`, SET-14) has no name to ask: the copy is `project:<category>/<name>`,
  code `<custom_prefix><code>`, the old code as alias; a custom rule or an existing file is refused with a toast.
- Rule details show `Ruleset <qualified set>` and the source path under `sources/rules/sets/`. The Explain sub-tab
  groups built-in codes by `<set>/<category>`.
- Insights > Stats adds the `ruleset` section (`sources/constants.py:STATS_SECTIONS`); with every section asked,
  `InsightsBackend` uses `sources/insights/stats.py:default_sections`, which keeps it only for several sets.
- E139 (`backend/core.py:from_jccs_2`, `MIGRATION_MARKERS`): a loader message of a schema 1 or 2 file or a bare 2.x
  ID gives the toast `MIGRATION_BANNER`, and `ConfigurationView` shows the raw editor with the banner, the loader
  message and `Open the migration guide` (`open_migration_guide` opens `MIGRATION_GUIDE`). The file is never written.

## 12. Addons

The addons of plan 18 reach the UI at these points (ui/08 section 9, ui/10 section 13, plan 18 section 6.3):

| Point                     | Code                                                                                                                                                                                                                                       | Behaviour                                                                                                                                                                                                                                                                                            |
|---------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Job services              | `jobs.py:JobManager._services_for`                                                                                                                                                                                                         | Copies `Services.addon_candidates` (tests inject candidates; production discovers them)                                                                                                                                                                                                              |
| Header tag                | `shell/bars.py:HeaderBar.parts`, `ADDONS_OFF_TAG`                                                                                                                                                                                          | `addons off` while `addons_disabled(env)`; a click opens Project > Addons (E138)                                                                                                                                                                                                                     |
| Project > Addons          | `tabs/project/addons.py:AddonsView`, `backend/addons.py`                                                                                                                                                                                   | Read jobs running `addons --list --json`, `--show <name>`, `--check [<name>]`                                                                                                                                                                                                                        |
| Addons configuration      | `AddonsView.action_enable`, `action_disable`, `action_settings`, `action_machine_disable`, `AddonSettingsModal`; `backend/addons.py:enable_addon`, `disable_addon`, `set_addon_settings`, `toggle_machine_disable`                         | Pending change of the session draft through `ConfigurationView.propose_change` (validation, diff, `config-write`); keys `e`, `d`, `o`, `D`                                                                                                                                                           |
| Internal errors E42, E137 | `backend/addons.py:crash_lines`, `tabs/overview/pane.py:Pane._notes`                                                                                                                                                                       | One line for the JCCS checks, one per addon (`data.addon`, issues URL from the message)                                                                                                                                                                                                              |
| Project > Addons Test     | `AddonsView.list_tests`, `run_tests`, `start_tests`, `action_rerun_failed`, `backend/addons.py:addons_test_argv`, `SystemBackend.update_child_body`, `test_run_body`; `tabs/system/selftest.py:fill_test_tree`, `merged_report`, `TestRow` | `selftest` jobs: child `addons --test --list -f json` after each addon list (tree), child `addons --test [<name>] [--filter] [--seed] [--timeout] -f json -o <report>` with its progress lines (bar, counters), rerun `--filter <id>` (key `F`), as System > Self-test; Export through `test_export` |
| Update confirmation       | `tabs/system/update.py:UpdateView._confirm_install`, `SystemBackend.update_addon_warnings`, `integrations/update/addons.py:invalid_addons`                                                                                                 | Lines `Addons that would become invalid with <version>:` for update, pin and rollback; seam `SystemBackend.addons` (None: `installed_addons()`)                                                                                                                                                      |
| Rules model               | `backend/rules.py:RulesBackend.build_model`                                                                                                                                                                                                | `project_addons` then the bound configuration and `RuleCatalog.load(addons=...)`, as `rule --list`                                                                                                                                                                                                   |
| Run panel                 | `overlays/run_panel.py`, `backend/addons.py:languages_line`                                                                                                                                                                                | `Languages: <checked>` and the skipped ones, from `CheckReport.languages`; hidden without addons                                                                                                                                                                                                     |
| Findings                  | `backend/check.py:FindingRow.language`, `ReportModel.languages`, `tabs/findings/model.py:ViewFilters.language`, `tabs/findings/pane.py:Pane._language_changed`                                                                             | `#filter-language` Select of the filter bar (`lang: all` then `ReportModel.languages`) and `Language` column, only when the run loaded addons (UI-17, ADD-13)                                                                                                                                        |
| Check refusal E140        | `backend/addons.py:no_language_banner`                                                                                                                                                                                                     | Overview and Findings banner with the check message and hint, then `Project > Addons (7) shows why`                                                                                                                                                                                                  |
| Init and Presets          | `ProjectBackend.addon_presets`, `inspect`, `presets`                                                                                                                                                                                       | `available_presets(..., addon_presets)`; a `# Preset: <addon>:<preset>` file reads untouched                                                                                                                                                                                                         |
| Completion                | `SystemBackend.completion_script(shell, services)`                                                                                                                                                                                         | `generate_completion` with `completion_addons`, as `jccs --completion`                                                                                                                                                                                                                               |
| Insights > Stats          | `sources/constants.py:STATS_SECTIONS`, `STATS_SECTION_TITLES`                                                                                                                                                                              | The `language` section; with every section asked, `default_sections` decides                                                                                                                                                                                                                         |
| Configuration             | `GLOBAL_SECTIONS["addons"]`, `ProjectBackend.fields`, `addon_config_specs`, `_bind_addons`                                                                                                                                                 | Global `[addons] disable` with the note `applies to every project on this machine`; `[addon:<name>]` fields from the manifest specs; validation with the enabled addons bound                                                                                                                        |

- `run_addons_command` parses `--no-color addons ...` with `ROOT_COMMAND` and calls
  `sources/subcommands/addons/handler.py:run_addons` with captured streams, `cwd` the project root and `FORCE_COLOR`
  removed; a `JccsError` becomes `AddonsOutput.error` (message and hint) with its exit code.
- `AddonsView` reads `--show` once per addon (cache `details`), never for a `missing` or `disabled` row nor while the
  session runs without addons: `--show` and `--check` import addon code and the command refuses them (exit 2).
- Test reuses the self-test child body (`test_run_body`, `-o` file under `<tmp>/jccs-ui-<pid>/addons-test-<n>.json`),
  its tree (`fill_test_tree`), rows (`TestRow`, `STATUS_LABELS`), rerun limit (`SELFTEST_RERUN_LIMIT`, groups past it)
  and export (`test_export`, `SELFTEST_EXPORT_FORMATS`, `ask_path`); the job argv shown is without `-o`. One Test run at
  a time; the progress lines fill provisional rows every 0.2 s (`_test_tick`), the report replaces them; a rerun merges
  its rows into the report of the full run (`merged_report`). The tree and the progress row stay hidden until tests are
  listed or a run starts, so a machine without addons shows the same screen as before.
- Banner order of `AddonsView.banner_text`: the command error, then the session without addons, then one E135 line
  per `missing` row (`missing_message`).
- `ConfigurationView.propose_change(path, scope, description, change, title=, after=)` is the write path of the
  other views: it records the change in the session draft (`drafts`, restarted from the disk when it has no pending
  change), validates it in a `read` job, undoes it with an ErrorModal when the validation has a problem, else shows
  the whole-file `DiffPreviewModal` (other unsaved changes of the draft are named in the title and saved with it).
  Save submits `_save_job(draft, after)`; Cancel keeps the change pending (the `•` mark of Configuration).
- `disable_addon` removes the `[addons] enable` entry, `[addon:<name>]`, the languages of the row (`languages` of
  `--list --json`) from `[jccs] languages`, `[rulesets]` and `[files]`, the `<name>:` selectors of `[rules]` and
  `[override:<glob>]`, and the `[rule:<name>:...]` sections: without them `jccs check` refuses the file (unknown
  language or selector). Lists keep their layout (`_write_list`: comma-separated, or one item per line).
- `config_refusal(action)` gives the tooltip of the four buttons: no project (Machine disable excepted), already
  enabled, `invalid` (enable), `required` by another addon or not enabled (disable), not loaded (settings).
- `AddonSettingsModal` has one Input per `ArgumentSpec` of `ProjectBackend.addon_config_specs` (`spec_type`,
  `default_text` as placeholder); `check_value` runs on every change and disables Save; an empty field removes the
  key (`set_addon_settings` drops the section when no key is left).
- `ProjectBackend.validate` binds the enabled addons (`_bind_addons`: `project_addons` then `load_config_text(...,
  addons=...)`) so that `[addon:<name>]` keys, addon languages and `[files]` are checked as by `jccs check`; an addon
  that cannot load leaves the first phase (Project > Addons reports it).
- `crash_lines` groups the `jccs/internal-error` rows by `diagnostic.data["addon"]` (distribution and version) and
  reads the issues URL from the end of the message (`ISSUES_SUFFIX`, `; report it at <url>`).

## 13. Inline suppressions

The suppressed findings of plan 25 (§7.4, §11) reach the UI at these points:

| Point            | Code                                                                        | Behaviour                                                               |
|------------------|-----------------------------------------------------------------------------|-------------------------------------------------------------------------|
| Report model     | `backend/check.py:CheckBackend.model`, `ReportModel.suppressed`             | Rows of `report.result.suppressed` at or above the minimum              |
|                  |                                                                             | severity, indexes after those of `rows`; never in `rows`/`shown`        |
| Row              | `FindingRow.suppression`                                                    | The `Suppression` of the diagnostic, `None` when not suppressed         |
| Since last       | `CheckBackend._since`, `SinceLastInfo.suppressed`                           | Rules of `compare_since_last` (`devs/docs/sources/insights.md`          |
|                  |                                                                             | §6.6); `since_banner` adds `, <n> suppressed` when not `0`              |
| Filter toggle    | `tabs/findings/model.py:ViewFilters.suppressed`, `candidate_rows`           | `shown + suppressed` when on, `shown` otherwise (default off)           |
| Toggle tile, key | `tabs/findings/pane.py:Pane.action_toggle_suppressed`, `#toggle-suppressed` | `u` (`findings.toggle_suppressed`); tile `suppressed <n>`, hidden       |
|                  |                                                                             | while `ReportModel.suppressed` is empty and the toggle is off           |
| Table and detail | `Pane._fill_table`, `Pane._update_detail`, `directive_text`                 | Severity cell `dim strike`; detail reason and `directive:` line (below) |
| Marks            | `Pane._mark`, `Pane.action_mark_all`                                        | A suppressed row is never marked (toast on `m`)                         |
| Start flag       | `UiOptions.no_suppressions`, `ProjectSession.no_suppressions`               | `run_settings.py:check_argv` and `RunSettings.to_argv`                  |
|                  |                                                                             | (`no_suppressions=True`) add `--no-suppressions` to every check         |
|                  |                                                                             | and to the Run panel command line                                       |

The detail pane of a suppressed row gives the reason `suppressed: never counted, never fixed`, then the line of
`directive_text`: `directive: <form> <scope>, line <n>: <reason>` (`(no reason)` when the directive has none).

`Control` rows `show_suppressed` and `no_suppressions` of `tabs/findings/controls.py` (scope `findings.suppressed`)
cover the `check` flags for `JT_UI_JCCS_Coverage`; `--show-suppressed` is the toggle, not a run setting.

## 14. Baseline and changed lines (plan 36, POLISH-03)

| Point          | Code                                                                       | Behaviour                                                      |
|----------------|----------------------------------------------------------------------------|----------------------------------------------------------------|
| Run settings   | `run_settings.py:RunSettings.baseline`, `no_baseline`, `changed_lines`     | `to_argv`: `--no-baseline`, else `--baseline <file>`;          |
|                |                                                                            | `--changed-lines <ref>`; analysis fields (stale report)        |
| Validation     | `RunSettings.errors`                                                       | Changed lines refused with the `changed` and `list` scopes; a  |
|                |                                                                            | baseline file refused with Since last; empty fields refused    |
| Run panel      | `overlays/run_panel.py`, Advanced: `#baseline`, `#no-baseline`,            | `ConfigValues.baseline` is the placeholder; the ref picker     |
|                | `#changed-lines`, `#changed-lines-pick`                                    | (`_pick_ref("changed-lines")`) is the one of Changed since     |
| Report model   | `backend/check.py:ReportModel.known`, `baseline`, `FindingRow.known`       | Rows of `report.baseline.hidden` at or above the minimum, with |
|                |                                                                            | indexes after those of `suppressed`; never in `rows`/`shown`   |
| Findings       | `ViewFilters.known`, `candidate_rows`, `Pane.action_toggle_known`          | `K` (`findings.toggle_known`), tile `known <n>`; severity cell |
|                |                                                                            | `dim italic`, `known` in the New column, detail reason         |
| Overview       | `tabs/overview/pane.py`, tile `known` of `SEVERITY_TILES`                  | Shown when the run has a baseline; click: Findings, Known on   |
| Maintenance    | `tabs/project/maintenance.py:action_write_baseline`,                       | `B`; `[jccs] baseline` or an `InputModal` path, a confirmation,|
|                | `backend/project.py:ProjectBackend.write_baseline`                         | then a full `check_project` and `insights/baseline.py:write_baseline` |

The `baseline`, `no_baseline`, `changed_lines` and `baseline_write` rows of the control registry name these controls;
none of the four flags is console only any more (`JT_UI_JCCS_Coverage`).

### 14.1 Format (plan 34, EDIT-05)

Project > Maintenance has a row `Layout: the safe layout fixes until none applies` with a `Format (f)` button
(`maintenance-format`; key `f`, binding `project.maintenance.format` of `tabs/project/keys.py:MAINTENANCE_KEYS`).

1. `tabs/project/maintenance.py:MaintenanceView.action_format` submits a `fix` job `Format (preview)`, argv
   `format --diff`, group `analysis`, key `format-preview:<root>`, whose body is
   `backend/project.py:ProjectBackend.format_preview(root)`: `format_report(check_project(root, CheckOptions()),
   False)`, nothing written.
2. `preview` (its `on_done`): a failed job shows `Format failed` with the error; a run without a changed file shows the
   toast `nothing to format` (with `; <n> layout finding(s) left (no safe fix)` when some are left); otherwise a
   `modals/tools.py:DiffPreviewModal` titled `Format <n> file(s)?`, one `Hunk` per file (`unified_diff` without the
   `---`/`+++` lines), `confirm="Format"`, `per_hunk=False`.
3. `Format` runs the write job `Format` (argv `format`) with `ProjectBackend.format_write(run)`:
   `sources/subcommands/format/handler.py:write_format` writes the journal then the files, and returns
   `formatted <n> file(s) (undo with check --rollback <id>)`; a file that cannot be written raises `RuntimeError`
   (the others are written). `FORMAT_RELOADS` (`report`) checks the report again.

The `format` rows of `tabs/project/controls.py:CONTROLS` map `format`, `--diff`, `--check` and `--root` to this action,
`-c` to the configuration file picker, and the other flags (`--select`, `--ignore`, `--stdin`, `-p`...) to
`CONSOLE_ONLY` (`JT_UI_JCCS_Coverage`).

## 15. Tests

- `tests/JT/UI/` (`JT_UI` area, `devs/docs/tests.md` §5.8): Textual pilots (`helpers.py:run_pilot`) with fake
  executors, clocks, child launchers and backends; parity groups compare files and outputs with the command line;
  `Visual` compares text snapshots.
- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Ui.py`: the start-up checks of `run_ui` through `main`.
- `tests/JT/UI/JT_UI_JCCS_Format.py`: `ProjectBackend.format_preview` and `format_write` (nothing written by the
  preview, a journal on write), and the Maintenance action (`f`, preview, Cancel writes nothing, `Format` writes
  through the `format` job). The `project-maintenance-*` snapshots of `tests/JT/UI/snapshots/` show the Layout row.
- `JT_UI_JCCS_System:JT_system_update_notice_banner`: the header mark and the System banner with and without a newer
  release in the update state.

## 16. Extension points

| Change                  | Where                                                                                                                    |
|-------------------------|--------------------------------------------------------------------------------------------------------------------------|
| New flag of any command | A `Control` row in the `controls.py` of the tab that offers it, or `CONSOLE_ONLY`; `JT_UI_JCCS_Coverage` fails otherwise |
| New key                 | A `KeyBinding` in the `keys.py` of the scope; `JT_UI_JCCS_Keymap` checks conflicts                                       |
| New call to JCCS code   | A method of the area backend returning a job body; the logic in its domain package                                       |
| New job kind            | `JobKind` and `KIND_GROUPS`; `console/runner.py:classify` when the console can run it                                    |
| New tab                 | `TAB_PACKAGES`, `TAB_INFO`, a package with `pane.py`, `keys.py`, `controls.py`, a style file                             |
| New theme               | `themes.py:_VALUES` (and `_DARK`), with every role of `_ROLES`                                                           |

## 17. Invariants and limits

INVARIANT: only `sources/subcommands/ui/handler.py:run_ui` imports `sources.ui`; other commands never import Textual
(`JT_APPLICATION_JCCS_Ui:JT_ui_lazy_import`).
INVARIANT: a UI check never forks from a job thread: its workers come from the forkserver started before the app, or
           it runs serial (`JT_UI_JCCS_Shell:JT_shell_check_workers`).
INVARIANT: a `write` job is never cancelled once running, and at most one runs
(`JT_UI_JCCS_JobsModel:JT_jobs_cancel_rules`, `JT_jobs_writes_one_at_a_time`).
INVARIANT: nothing starts while an `install` job is queued or running (`JT_jobs_install_exclusive`).
INVARIANT: a UI check, fix, init, export, rule save or forget writes the same files as the matching command line
(`JT_UI_JCCS_Parity`).
INVARIANT: no file is written without a confirmation, and fixes from the UI keep a journal unless `Keep a journal` is
off (`JT_UI_JCCS_Writes`).
INVARIANT: an unsafe fix of Fixes > Session (`Include unsafe fixes`, plan 31 FIXQ-03) is written only when accepted on
its own, and the written files equal the review (`JT_UI_JCCS_Writes:JT_writes_unsafe_accepted_only`).
INVARIANT: every flag of every command has a control or a console-only row (`JT_UI_JCCS_Coverage`).
INVARIANT: no key conflict in the keymap (`JT_UI_JCCS_Keymap:JT_keymap_no_conflict`).
INVARIANT: UI checks run with `--no-history` unless `Record in history` is set, and `record_history` is never restored
from the state file (`run_settings.py:NOT_RESTORED`, `JT_UI_JCCS_Check:JT_run_settings_record_history`).
INVARIANT: `RunSettings.parallel` (Run panel Advanced `Parallel workers`, None for `auto`) gives `--parallel <n>`
only when set, is saved with the settings and presets, and is in neither `RUN_ANALYSIS_FIELDS` nor
`RUN_DISPLAY_FIELDS`: the worker count never changes the result, so a change never makes the report stale; `0` or a
non-number is a field error (`JT_UI_JCCS_Check:JT_run_settings_parallel_argv`, `JT_run_panel_parallel_field`).
LIMIT:     screens import some JCCS modules directly besides the backend: `sources.engine.api.CheckReport` (types),
`sources.application.main` (console), `sources.cli`, `sources.outputs.terminal.layout.ascii_only`,
`sources.setup.info.flatten`, `sources.addons.discovery.addons_disabled`, `sources.addons.install.install_command`;
the backend imports the `check`, `doctor`, `watch`, `test`, `update`, `addons` and `format` handlers.
LIMIT:     the Maintenance format preview checks with `CheckOptions()`: the `-c` file of the session and the Run panel
           options (rulesets, exclusions) do not apply to it (`backend/project.py:ProjectBackend.format_preview`).
INVARIANT: every copy goes through `JccsApp.copy_to_clipboard`: the native tool of `sources/ui/clipboard.py`
           (`native_copy`, injected as `clipboard=` in tests, which record texts in `helpers.COPIED`), then OSC 52.
LIMIT:     without a native tool, the UI cannot know whether the terminal accepted OSC 52.
INVARIANT: code outside a lazy pane touches its widgets only through `show_tab(..., then=...)` or
           `when_pane_ready`; state attributes and methods that test `is_mounted` stay callable before the mount.
LIMIT:     the first show of a lazy tab not yet prefetched waits for its mount (up to 0.3 s for System or Project).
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
INVARIANT: the Ruleset action writes `[rulesets]` only after the validation and the diff preview
(`JT_UI_JCCS_Rules:JT_rules_ruleset_action`).
LIMIT:     the Catalogue tree has no language level: the Ruleset action sits on the package and ruleset nodes.
INVARIANT: the `[jccs]` title offers `U upgrade to schema 3` only when the draft `version` is absent or below 3
(`ConfigurationView._schema_below_current`, `JT_UI_JCCS_Project:JT_project_configuration_upgrade_hint`).
INVARIANT: Project > Addons never installs nor removes an addon, and writes `jccs.ini` or `config.ini` only through
`ConfigurationView.propose_change` after the diff (`JT_UI_JCCS_Addons:JT_addons_subtab_screen`,
`JT_addons_enable_settings_disable`).
INVARIANT: Disable leaves a file `jccs check` accepts (`JT_UI_JCCS_Addons:JT_addons_backend_config_edits`).
INVARIANT: with addons on, the addon rules of the Rules model are those of `jccs rule --list`; with JCCS_DISABLE_ADDONS
there are none (`JT_UI_JCCS_Addons:JT_addons_rules_model_packages`).
LIMIT:     Enable does not offer `[jccs] version = 3` (ui/08 section 9): a file below schema 3 is from JCCS 2.x and is
never rewritten (E139).
INVARIANT: the Configuration editor lists `[files]` for a project file; each entry is an enum field of
           `ProjectBackend.files_values` (`none`, vanilla and addon languages and kinds), `l` adds one
           (`JT_UI_JCCS_Project:JT_project_configuration_files_section`, plan 36 POLISH-13).
LIMIT:     `key_values` keeps the case of `[files]` keys only; `KEY_LINE` reads glob characters in any section.
LIMIT:     Project > Addons Test has no cancel key, no ETA nor watchdog, unlike System > Self-test; cancel it in the
jobs panel (`JT_UI_JCCS_Addons:JT_addons_test_tree_progress_rerun`).
INVARIANT: a suppressed row is never counted, marked nor fixed from Findings, and `jccs ui --no-suppressions` adds
`--no-suppressions` to every check of the session (`JT_UI_JCCS_Suppressed`).
INVARIANT: the System > Update confirmation lists the addons of `invalid_addons` for the target version, as `jccs
update` warns, without importing addon code (`JT_UI_JCCS_System:JT_system_update_confirm_lists_invalid_addons`).
LIMIT:     a UI check goes through `run_check`, so a `[jccs] baseline` of the project hides its known findings in the
           UI too; no control shows or turns off the baseline in 3.8.0 (plan 32 §9 item 3).
