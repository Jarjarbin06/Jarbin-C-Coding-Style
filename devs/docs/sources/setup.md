# setup

Code:    sources/setup/
Plans:   devs/plans/16-project-setup.md, devs/plans/02-cli-specification.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/17-terminal-ui.md,
         devs/plans/ui/08-project-and-setup.md, devs/plans/ui/09-system.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md, devs/plans/35-update-notice.md
Checked: 2026-12-22

Health checks of the installation, the shell files, the project and the global directory, and their safe repairs:
the domain side of `jccs doctor`; the planning and file operations of `jccs init`: steps, backups, atomic writes,
wizard questions, git hook, pre-commit merge and root `.gitignore` lines; the data of `jccs info`; and the update
notice: its shell block and the end of every command of a user session.

## 1. Responsibility

`sources/setup/` runs the checks of plan 16 §4.3 and describes what `doctor --fix` may repair. It returns results;
it never prints, asks or exits, except `update_notice.py:after_command` (section 6.8). The handler
`sources/subcommands/doctor/handler.py` builds the context, renders the results, asks for the confirmation and applies
the repairs (`devs/docs/sources/subcommands.md` §14).

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/`, `sources/services.py`,
  `sources/cli/completion.py:generate_completion`, `sources/configs/project.py`, `sources/configs/preset.py`
  (`project_init.py`), `sources/rules/catalog.py`, `sources/insights/store.py:global_directory` (`project_init.py`),
  `sources/fixers/journal.py` (`list_journals`, `journals_directory`), `sources/insights/store.py:HistoryStore`,
  `sources/integrations/update/` (`detect_install`, `available_releases`, `http_fetcher`, `select_latest`, `notice.py`),
  `sources/utils/build_info.py` and `sources/utils/git.py:git_run`.
- It MUST NOT import `sources/engine/` for `doctor` and `info`: no analysis runs there. The modules of other packages
  are imported inside the check functions, so a group that does not run loads nothing of them. The only `engine`
  import is `sources/engine/plan.py:build_plan`, inside `project_init.py:validated_config` (selection and binding of
  a preset, no analysis, SETUP-36).
- The checks MUST NOT write: every file is opened read-only (SQLite with a `mode=ro` URI). Only the `Repair.apply`
  callables write, and only when the handler calls them. One exception since 3.8.0: an online `install.update`
  records the release it found in the update state directory (`remember_latest`, plan 35 §6.4).
- `environment.py` is also used by `sources/setup/info.py:environment_checks` (`info --check-env`).
- `project_init.py` holds the logic of `jccs init` moved out of `sources/subcommands/init/handler.py` (section 6.6):
  configuration state, presets, step planning, refusals and application. `actions.py`, `hooks.py`, `precommit.py` and
  `gitignore.py` build or apply its steps. The handler keeps the questions (`_choose`, `wizard.py`) and the output.
  `wizard.py` reads stdin and writes stderr, through `Services`; `update_notice.py:after_command` is the other module
  that writes stderr (the first-call question through `wizard.py:ask_yes_no`, the notice line), section 6.8.
- `info.py` holds the data of `jccs info` moved out of `sources/subcommands/info/handler.py` (section 6.7); the
  handler keeps the human rendering and the exit codes.
- Callers outside `sources/subcommands/`: `sources/ui/backend/project.py` (`project_init.py`, the init wizard of the
  Project tab) and `sources/ui/backend/system.py` (`info.py`, `doctor.py` through the doctor handler).
- The texts shared by `doctor` and `init` (`COMPLETION_HEADER`, `COMPLETION_LOADER`, `PROMPT_LOADER`,
  `PRE_COMMIT_ENTRY`, `PRE_COMMIT_FILE`, `HOOK_MARKER`) live in `sources/constants.py`.

## 2. Files

| File               | Holds                                                                                                                                           |
|--------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `__init__.py`      | Empty                                                                                                                                           |
| `actions.py`       | `Action`, `DONE_WORDS`, `next_backup`, `copy_file`, `write_atomic`, `apply_actions`                                                             |
| `wizard.py`        | `ask_choice`, `ask_yes_no`, `match_answer`, `MAXIMUM_ATTEMPTS`                                                                                  |
| `hooks.py`         | `render_git_hook`, `hook_state`, `git_top_level`, `git_hook_path`, `git_ignores`, `shell_quote`                                                 |
| `precommit.py`     | `PreCommitMerge`, `entry_block`, `merge_pre_commit`                                                                                             |
| `gitignore.py`     | `ROOT_GITIGNORE_COMMENT`, `root_gitignore_lines`, `missing_lines`, `appended_text`                                                              |
| `doctor.py`        | `Repair`, `CheckResult`, `DoctorContext`, one function per group, `GROUP_CHECKS`, `run_checks`                                                  |
| `environment.py`   | `python_status`, `dependency_status`, `builtin_rules_status` (shared with `info --check-env`)                                                   |
| `repairs.py`       | `move_aside`, `regenerate_completion`, `make_private`                                                                                           |
| `shells.py`        | `home_of`, `login_shell`, `completion_candidates`, `rc_file`, `rc_mentions` (read-only)                                                         |
| `notice_block.py`  | `BLOCK_START`, `BLOCK_END`, `BLOCK_VERSION`, `BlockState`, `BlockChange`, `render_block`, `block_state`, `present_shells`                       |
| `notice_block.py`  | `install_block`, `remove_block`, `block_states` (plan 35, NOTICE-03)                                                                            |
| `update_notice.py` | `after_command`, `QUIET_COMMANDS`, `SCREEN_COMMANDS`, `QUIET_FLAGS`, `quiet_line`, `save_notice_choice`, `apply_choice`, `describe_changes`     |
| `project_init.py`  | `InitChoices`, `InitContext`, `config_state`, `initial_preset`, `refuse_edited`, `validated_config`, `plan_init`, `build_actions`, `apply_init` |
| `project_init.py`  | Step builders: `config_actions`, `gitignore_action`, `git_hook_actions`, `pre_commit_actions`, `completion_actions`, `prompt_actions`           |
| `project_init.py`  | `render_presets`, `group_presets`, `parent_project`, `global_dir`, `shown`, `prompt_loaded`, `next_step`, `load_rules`                          |
| `project_init.py`  | UI side: `InitAnswers`, `InitPlan`, `plan_answers`, `StepPreview`, `InitInspection`, `inspect_init`                                             |
| `info.py`          | `EnvironmentCheck`, `environment_checks`, `info_summary`, `info_value`, `rules_count`, `config_path`, `license_info`                            |
| `info.py`          | `flatten`, `render_plain`, `REPORT_SCHEMA_VERSIONS`, `SUMMARY_KEYS`                                                                             |
| `info.py`          | `addon_rows`, `addon_checks`                                                                                                                    |
| `info.py`          | `cache_key`, `_project_inputs`, `CACHE_KEY_LENGTH`, `CACHE_KEY_ADDON_STATES` (`info --cache-key`, plan 32)                                      |
| `addons.py`        | `project_requirements`, `installed_statuses`, `usable_manifests`, `required_chain`, `addon_presets`, `completion_addons`                        |

Model (`doctor.py`, frozen slotted dataclasses):

| Class           | Fields                                                                                                      |
|-----------------|-------------------------------------------------------------------------------------------------------------|
| `CheckResult`   | `id`, `group` (`DoctorGroup`), `status` (`DoctorStatus`), `message`, `hint`, `details`, `repair`            |
| `Repair`        | `action` (shown before the question), `apply` (raises `OSError`/`JccsError`), `level` (`auto` or `confirm`) |
| `DoctorContext` | `services`, `root` (or `None`), `global_directory` (or `None`), `offline`, `git_work_tree`                  |

`CheckResult.fixable` is true when a `repair` of level `auto` exists and the status is `warning` or `error`;
`CheckResult.level` is the level of the repair, `hint` without one, None for `ok` and `skipped`. `_result` builds a
result and takes the group from the first part of the ID.

## 3. Data flow

```text
subcommands.doctor.handler.doctor_context     DoctorContext (root, global directory, offline, git work tree)
  |
  v
setup.doctor.run_checks(context, groups)       GROUP_CHECKS in DoctorGroup order, selected groups only
  |  _install_checks        setup.environment, integrations.update (detect_install, available_releases)
  |  _shell_checks          setup.shells, cli.completion.generate_completion
  |  _project_checks        configs.project, rules.catalog, fixers.journal, utils.git.git_run
  |  _global_checks         configs.project.load_global_config, insights.store.HistoryStore.open_reader
  |  _integration_checks    shutil.which("git")
  v
list[CheckResult]  ->  handler: render_text | render_json
                   ->  handler._repair: auto repairs (one question or -y), then each confirm repair
                       (its own question, terminal only, never -y; --no-install lists them)
                   ->  handler.apply_repairs: Repair.apply (setup.repairs, doctor.run_command) -> run_checks again
                   ->  handler.write_repair_log: <global>/logs/doctor-<UTC time>.log

subcommands.init.handler.run_init               flags, wizard answers (_choose)
  -> setup.project_init.config_state, initial_preset, refuse_edited
  -> setup.project_init.build_actions           validated_config, plan_init: every refusal raised here
  -> setup.project_init.apply_init              apply_actions, exit 4 on a failed write
ui.backend.project                              InitAnswers -> plan_answers (InitPlan) | inspect_init
```

## 4. Check catalogue

The IDs, groups and order follow plan 16 §4.3. `DOCTOR_HTTP_TIMEOUT`, `CACHE_WARNING_SIZE`, `HOOK_MARKER`,
`DIRECTORY_PRIVATE_MODE` and `UTC_STAMP_FORMAT` are in `sources/constants.py`, and so is `DOCTOR_CHECK_IDS`, the list
of every ID below (`<name>` for an addon) that the fault catalogue of `tests/JT/DOCTOR/` checks against this module
(plan 29; `devs/docs/tests.md` §5.12). A new check MUST enter `DOCTOR_CHECK_IDS` and get a fault there.

| ID                         | Problem statuses                                                     | Repair (`Repair.action`)            |
|----------------------------|----------------------------------------------------------------------|-------------------------------------|
| `install.python`           | `error` under `MINIMUM_PYTHON`                                       | -                                   |
| `install.dependencies`     | `error`: a pin missing or at another version                         | confirm: reinstall                  |
| `install.rules`            | `error`: the built-in rulesets or rules fail to load                 | confirm: reinstall                  |
| `install.method`           | `warning`: `detect_install` method `unknown`                         | -                                   |
| `install.path`             | `warning`: no `jccs` on `PATH`, or another one first                 | -                                   |
| `install.launchers`        | `warning`: several `jccs`, or a foreign `#!` Python                  | confirm: move other checkout        |
| `install.interpreters`     | `error`: a `#!` interpreter path that does not exist                 | confirm: `pipx reinstall`           |
| `install.checkout`         | `error`: a checkout launcher whose checkout or `.venv` is gone       | confirm: move aside; `make install` |
| `install.pipx`             | `warning`: pipx venv of JCCS without its `jccs` link                 | confirm: move aside, reinstall      |
| `install.pipx_path`        | `warning`: the pipx command directory is not on `PATH`               | -                                   |
| `install.update`           | `warning`: newer stable release, or check failed                     | -                                   |
| `install.update_notice`    | `warning`: the notice file exists, no newer release known (stale)    | `move <path> aside`                 |
| `install.ui`               | `warning`: textual at another version than its pin                   | confirm: `textual==<pin>`           |
| `environment.home`         | `error`: `HOME` unset or not a writable directory                    | -                                   |
| `environment.global_dir`   | `error`: `JCCS_GLOBAL_DIR` a file, or cannot be created              | -                                   |
| `environment.encoding`     | `warning`: output or locale not UTF-8                                | -                                   |
| `environment.addons`       | `warning`: `JCCS_ADDON_PATH` or `JCCS_DISABLE_ADDONS` set            | - (alias `addons.path` in JSON)     |
| `environment.terminal`     | `warning`: `TERM` empty or `dumb` on a terminal                      | -                                   |
| `shell.completion.<shell>` | `warning` stale, foreign or missing; zsh `error` (old)               | `regenerate <path>` (JCCS header)   |
| `shell.prompt`             | `warning`: the rc file loads `jccs prompt`, no `jccs` on `PATH`      | -                                   |
| `shell.update_notice`      | `warning`: block missing, outdated, unwanted, or without end marker  | confirm: write or remove the block  |
| `project.directory`        | `warning`: no `.JCCS/`; the other project checks skip                | `create <path>`                     |
| `project.writable`         | `error`: `.JCCS/`, `jccs.ini`, `cache/` or `status` not writable     | -                                   |
| `project.config`           | `error`: the config, its selectors or rulesets fail                  | -                                   |
| `project.schema`           | `warning` older `[jccs] version`; `error` newer                      | confirm: `set [jccs] version`       |
| `project.rules`            | `error`: the custom rules fail to load                               | -                                   |
| `project.cache`            | `warning`: corrupt, or larger than `CACHE_WARNING_SIZE`              | `move aside`; `compact <path>`      |
| `project.journal`          | `warning`: a `manifest.json` is unreadable                           | `move N journal(s) aside`           |
| `project.hooks`            | `warning`: JCCS hook differs; pre-commit `rev:` old or not installed | `rewrite <path>`; confirm: `rev:`   |
| `project.hook_languages`   | `warning`: config languages without files, or files unchecked        | -                                   |
| `project.gitignore`        | `warning`: a local state path is not ignored                         | `update .JCCS/.gitignore`           |
| `global.directory`         | `error` not writable; `warning` mode not `0700`                      | `chmod 700 <path>` (mode only)      |
| `global.config`            | `error`: `load_global_config` raised                                 | -                                   |
| `global.history`           | `error` corrupt, unreadable, newer; `warning` read-only              | `move <path> aside`; `chmod u+w`    |
| `global.history_old`       | `warning`: `history*.sqlite` of older versions left                  | -                                   |
| `global.projects`          | `warning`: a snapshot is not valid JSON                              | `move N snapshot(s) aside`          |
| `global.backups`           | `warning`: `backups/` over `BACKUPS_WARNING_SIZE` (256 MiB)          | -                                   |
| `integrations.git`         | `warning`: no `git` on `PATH`                                        | -                                   |
| `integrations.notify`      | `warning`: no backend while `[watch] notify = true`                  | -                                   |
| `integrations.pre_commit`  | `warning`: `jccs-check` entry, no `pre-commit` on `PATH`             | -                                   |
| `integrations.action`      | `warning`: a workflow uses the action at an older `@v`               | -                                   |
| `addons.<name>.manifest`   | `error`: refused entry point, import failure, invalid                | confirm: install again              |
| `addons.<name>.api`        | `error`: `check_api` refuses the API of the manifest                 | confirm: install again              |
| `addons.<name>.startup`    | `warning`: import over `ADDON_STARTUP_LIMIT` (50 ms)                 | -                                   |
| `addons.<name>.requires`   | `error`: its `jarbin-c-coding-style` range excludes JCCS             | confirm: install again              |
| `addons.<name>.copies`     | `warning`: several distributions of the addon                        | -                                   |
| `addons.project`           | `error`: an enabled addon missing or out of range                    | confirm: install the one addon      |

Details of the checks:

- Plan 29 M3 (3.6.0): every result has a `level` (`CheckResult.level`: `DOCTOR_LEVEL_AUTO` with a repair,
  `DOCTOR_LEVEL_HINT` otherwise, None for `ok` and `skipped`), printed in the JSON with `summary.confirm`
  (`DOCTOR_SCHEMA_VERSION` 3). `DOCTOR_ID_ALIASES` copies `environment.addons` under its old ID `addons.path` in the
  JSON only (`handler.py:_json_checks`, `deprecated`).
- Plan 29 M4 (3.6.0): `confirm` repairs (`Repair.level = DOCTOR_LEVEL_CONFIRM`) run an installer or edit a committed
  file. The installer follows `_install_target()` (`detect_install`): `_reinstall_command` gives `uv sync` in the
  checkout (git method), `pipx reinstall`, `uv tool install --reinstall` or `<sys.executable> -m pip install
  --force-reinstall jarbin-c-coding-style==<version>`; `_add_package_command(target, spec)` gives
  `uv pip install --python <checkout>/.venv/bin/python <spec>`, `pipx inject --force`, `uv tool install --force --with`
  or `-m pip install`. An unknown installer gives no repair (the result stays `hint`). `_command_repair` wraps a command
  in a `Repair` whose action is `run <shlex.join(argv)> (in <cwd>)`; `_move_repair` moves a launcher or link aside
  (`move_aside`) and then runs the command. `run_command` runs it with `services.env`, `DOCTOR_INSTALL_TIMEOUT`
  (300 s) and copies its output to stderr; a missing command, a timeout or a non-zero exit raise `OSError`
  (`exited with <code>: <reason>`, `_failure_reason`: the last output line naming an error, else the last line, since
  pipx and uv wrap paths after it), reported as a failed repair.
- The `confirm` repairs: `install.dependencies` and `install.rules` (reinstall); `install.ui` (`textual==<pin>`);
  `install.launchers` (launchers of another checkout, `_checkout_home` differs from `PROGRAM_ROOT`, moved aside);
  `install.interpreters` (`pipx reinstall` when the pipx link is the only broken launcher); `install.checkout` (a
  launcher whose checkout is gone moved aside; a checkout without `.venv`: `make install` in it); `install.pipx` (the
  file in place of the link moved aside, then the reinstall); `project.schema` older (`repairs.set_config_schema`);
  `project.hooks` old `rev:` (`repairs.set_precommit_rev`); `addons.project` with one problem (the enabled spec of
  the addon); `addons.<name>.manifest`, `api` and `requires` of an installed addon (`_with_addon_repair`, its
  distribution).
- `environment.encoding` reads the `encoding` of `services.stdout` (when it has one), then the first of
  `LOCALE_VARIABLES` that is set: a character set other than UTF-8 is a `warning`. `environment.terminal` is
  `skipped` when stdout is not a terminal, so CI runs stay quiet.
- `install.interpreters` and `install.checkout` read the `#!` line and the `JCCS_HOME=` line of each `jccs` of
  `_launchers`; a launcher holding `LAUNCHER_HEADER` with the placeholder finds its checkout as `bin/..`.
- `project.schema` reads `[jccs] version` with a regular expression, so it also reports a file the loader refuses.
  `project.hook_languages` (DOCTOR-12) classifies `git ls-files` with the `KindRegistry` of
  `sources/addons/project.py:project_addons` and `assign_kind` (and `[files]`), and compares the languages with
  `[jccs] languages` (empty: every loaded language); it runs no check.
- `integrations.notify` uses `sources/integrations/notify/notifier.py:select_backend`; without a backend it warns only
  when the project sets `[watch] notify = true`. `integrations.action` reads `.github/workflows/*.y*ml` for
  `ACTION_USE`.
- `addons.<name>.requires` reads the `Requires-Dist` of the distribution (`importlib.metadata.requires`) and tests the
  `jarbin-c-coding-style` specifiers with `sources/addons/versions.py:parse_requirement`; a path addon is `skipped`.
  `addons.<name>.copies` counts the distributions of that name (`_distributions`).

- `install.update` is the only network access: `available_releases` with `http_fetcher(env, DOCTOR_HTTP_TIMEOUT)`
  and `git_timeout=DOCTOR_HTTP_TIMEOUT`. A `JccsError` becomes `could not check for updates: <first line>`. With
  `offline`, it is `skipped`. A release found is recorded with `sources/integrations/update/notice.py:remember_latest`
  (state keys and notice file, plan 35), the only write of a check outside a `Repair`.
- `install.update_notice` (`_update_notice_file_check`) is `ok` without the notice file, or when
  `notice.py:newer_release` knows a newer release; else `warning` with an `auto` repair, `move_aside` of the file.
- `shell.update_notice` (`_update_notice_block_check`) compares `notice_block.py:block_states` with `[update] notice`
  of the global config (`update_notice.py:read_global`): a `BROKEN` block is a `warning` without repair; with
  `notice = shell`, a block `ABSENT` from the rc file of the login shell, or one `OUTDATED` anywhere, gets the
  `confirm` repair `install_block`; with another value, a block anywhere gets the `confirm` repair `remove_block`.
- `install.path` compares `shutil.which("jccs", path=$PATH)` with the resolved `sys.argv[0]`; when the running entry
  is not named `jccs` (tests, `python -m sources`), the found path is `ok`.
- `install.launchers` (3.5.1, IDEAS 8.3) lists every executable `jccs` of the `PATH` entries (`_launchers`, one per
  resolved file) with the interpreter of its `#!` line (`_interpreter`: a path, or `env python3`; `None` for a shell
  launcher or a binary). Several files are a `warning`; one whose interpreter path, normalised but never resolved
  (a venv `python` resolves to the system one), differs from `sys.executable` is a `warning`; no `jccs` is `skipped`.
- `install.pipx` exists only when `$PIPX_HOME/venvs/jarbin-c-coding-style/bin/jccs` is a file (`PIPX_DEFAULT_HOME`
  under `HOME` without the variable); it is `ok` when `$PIPX_BIN_DIR/jccs` resolves to it.
- `shell.completion.<shell>`: the first existing file of `shells.completion_candidates` is compared byte for byte
  with `generate_completion(ROOT_COMMAND, shell)`. A zsh file holding `OLD_ZSH_LINE` (`emulate -L zsh`) is an
  `error`; a file holding `COMPLETION_HEADER` is stale; any other file is foreign and gets no repair. A repair is
  offered only for a file with the header that `os.access(W_OK)` allows. Without a file: `ok` when the rc file holds
  `COMPLETION_LOADER`, `warning` for the shell of `$SHELL`, else `skipped`.
- `project.*` runs when `DoctorContext.root` is set; else every project check is `skipped` (`not inside a project`).
  An invalid configuration skips `project.rules` and `project.cache`.
- `install.rules` prints the text of `environment.py:builtin_rules_status`, `<n> built-in rules of <m> rulesets load`.
- `project.config` and `project.rules`: `_custom_rules_check(config)` loads the custom rules with the
  `[rules] custom_prefix` of the project (an error there is `project.rules`), then runs
  `sources/engine/plan.py:build_plan` as `check` does, so that a 2.x rule ID, an unknown selector or an unknown set
  of `[rulesets]` is reported on `project.config` with the hint of the error (plan 22, SET-11).
- `project.cache` and `global.history` run `PRAGMA quick_check` on a read-only, immutable connection
  (`_sqlite_problem`, `mode=ro&immutable=1`): SQLite creates no `-wal` or `-shm` file, so doctor writes nothing even
  next to a store in WAL mode (plan 29 M2). `global.history` then opens `HistoryStore.open_reader(immutable=True)`,
  which raises `HistoryStoreError` for a newer schema; a store the user cannot write is a `warning`, repaired with
  `repairs.py:make_writable` when the user owns it. The `-wal` and `-shm` files (`SQLITE_SIDECAR_SUFFIXES`) count as
  well: SQLite creates them with the mode of the store, so a run on a read-only store leaves read-only ones that keep
  every later run from recording (plan 29 M5); the message and the repair name them, and the repair unlocks each.
- `project.cache` over `CACHE_WARNING_SIZE` is compacted by `sources/cache/store.py:compact_database` (the pruning of
  `CACHE_ROW_SIZES`, then `VACUUM`); a file still over the limit after it stays a `warning`.
- `project.journal` moves each journal with an unreadable manifest aside (`move_aside` on the folder); its new name no
  longer matches `JOURNAL_ID_PATTERN`, so `--rollback` ignores it.
- `project.hooks`: `.pre-commit-config.yaml` holding `PRE_COMMIT_ENTRY` (`id: jccs-check`), else the file of
  `git rev-parse --git-path hooks/pre-commit`. A file with `HOOK_MARKER` is compared with `hooks.py:render_git_hook`
  for the project (subdirectory, `[jccs] cache_dir`) without the marker line (`_hook_marker_line`: it names the
  version of `init`); a format under `HOOK_VERSION` or another body is a `warning`, repaired by
  `repairs.py:rewrite_hook` (copy to `pre-commit.bak-<stamp>` with `back_up`, then the new script, mode `0755`). A file
  without the marker is `ok` and never touched.
- `project.gitignore`: `git check-ignore -q` on `.JCCS/status`, `.JCCS/cache/x`, `.JCCS/logs/x` and
  `.JCCS/fix-journal/x`; exit `1` (`GIT_NOT_IGNORED`) is a missing path, another non-zero exit skips the check.
- `global.*` never creates the global directory: a missing one is `ok` (`not created yet`), the other global checks
  `skipped`.
- Paths in messages and actions show the home directory as `~` (`_home_text`); `details` keeps absolute paths.
- `addons.*` (plan 18 §11.4, `_addons_group_checks`) reads `Services.candidates()`. Without any candidate, without
  `JCCS_ADDON_PATH` and with a project that enables nothing, the group is one result, `addons.project`
  (`no addon installed or enabled`), so that a vanilla report keeps one line (ADD-13). Else each candidate gets
  `manifest`, `api` and `startup` (`_addon_checks`): the manifest is imported once (`AddonCandidate.import_manifest`)
  and timed with `time.perf_counter`; `validate_manifest` runs with the API of the manifest itself as `supported`, so
  that an API mismatch is reported only by `addons.<name>.api` (`check_api`). A module already imported by the
  process measures near 0 ms. JCCS_DISABLE_ADDONS or the global `[addons] disable` skip the three results without
  importing anything. `addons.project` compares `[addons] enable` with the candidates (metadata only) and, when
  addons are not disabled, the `requires` chain through `addon_statuses`. No `addons.*` result has an `auto`
  repair: `--fix` installs an addon only after its own question (`confirm`, plan 29 M4), and never removes one.
- `shell.completion.<shell>` compares with the script made with `addons.completion_addons(services)`; a JCCS script
  whose `# Addons:` line differs is `stale, generated with other addons` (plan 18 §11.9), and the repair writes the
  script with the current addons.

## 5. Repairs

`repairs.py` holds the operations, `doctor.py` binds them to a path in a `Repair`:

| Function / helper       | Effect                                                                                      |
|-------------------------|---------------------------------------------------------------------------------------------|
| `regenerate_completion` | Writes `generate_completion(ROOT_COMMAND, shell)` over the file                             |
| `doctor._ensure`        | `ensure_project_directory(root, RuleCatalog.load().rules.values())`, as `check` does        |
| `move_aside`            | Renames to `<name>.corrupt-<UTC UTC_STAMP_FORMAT>`, `-2`, `-3` when taken; returns it       |
| `doctor._ignore_state`  | Appends the missing lines of `PROJECT_GITIGNORE` to `.JCCS/.gitignore` (writes it if empty) |
| `make_private`          | `os.chmod(directory, DIRECTORY_PRIVATE_MODE)`                                               |
| `make_writable`         | `chmod u+w` on a file the user owns (`global.history`, its `-wal` and `-shm` files)         |
| `compact_database`      | `sources/cache/store.py`: prunes `CACHE_ROW_SIZES`, then `VACUUM` (`project.cache`)         |
| `back_up`               | Copies a file to `<name>.bak-<UTC stamp>` before an edit; returns the copy                  |
| `rewrite_hook`          | `back_up`, then writes the JCCS git hook of today, mode `0755`                              |
| `set_config_schema`     | `back_up`, then sets or inserts `[jccs] version = <n>` in `jccs.ini` (confirm)              |
| `set_precommit_rev`     | `back_up`, then sets the `rev:` of the repository holding `id: jccs-check` (confirm)        |
| `doctor.run_command`    | Runs an installer (confirm): `services.env`, `DOCTOR_INSTALL_TIMEOUT`, output to stderr     |

No repair writes a hook JCCS did not write or deletes a file. Only a `confirm` repair runs an installer, edits a
committed file (`jccs.ini`, `.pre-commit-config.yaml`) or edits a shell rc file (the update notice block of
`shell.update_notice`, after `back_up`), and only after its own `y` on a terminal.

## 6. init operations

### 6.1 Steps and writes

`actions.py:Action` is one step of `init`: `kind` (`InitAction`), `target` (path as shown), `detail`, `apply` (a
callable, `None` for `keep` and `print`). `Action.line(done, width)` pads the kind (or its `DONE_WORDS` past form
once done) to `KIND_WIDTH` and the target to `width`; `target_width(actions)` returns `TARGET_WIDTH` (32), or the
longest target when it is longer, so long completion paths keep the detail column aligned.

- `apply_actions` runs the steps in order and calls `on_done` after each; the first `OSError` stops the run and the
  steps already applied stay.
- `write_atomic` writes a temporary file in the same directory, sets the mode (the given one, else the mode of the
  replaced file, else `0o666` minus the umask) and renames it over the target; parent directories are created.
- `next_backup` returns `<name>.bak`, else `<name>.bak.1`, `.bak.2`...: the first free name (SETUP-07).
- `EXECUTABLE_MODE` (`0o755`) is the mode of the git hook.

### 6.2 Wizard

`ask_choice` writes `<question> (<answers>) [<default>]: ` on stderr and reads one line of stdin; `ask_yes_no` writes
`<question> [y/N]: `. Empty input takes the default, `match_answer` accepts an exact answer or a unique prefix, an
invalid answer prints `Please answer one of: ...` (or `Please answer y or n.`). After `MAXIMUM_ATTEMPTS` (3) invalid
answers: `UsageError` (exit `2`). End of input raises `KeyboardInterrupt` (exit `130`). Before the preset question,
the handler prints the presets grouped by `project_init.py:group_presets`: one group per `<language>=<set>` the
presets select (`[rulesets]`, `Preset.rulesets`), then `Default rulesets`, then `Invalid` (plan 22, SET-10).

### 6.3 Git hook

- `render_git_hook(subdirectory, cache_dir)`: `#!/bin/sh`, `HOOK_MARKER` + `HOOK_VERSION` (`# jccs-hook: 1`), a
  fail-closed `command -v jccs` test, `cd -- '<subdirectory>' || exit 1` when the root is below the top of the work
  tree (`shell_quote`), then `exec jccs check --changed-only :staged --ci --cache <cache_dir>` (`shell_word`).
- `hook_state(path, wanted)`: `HOOK_ABSENT`, `HOOK_SAME` (equal bytes), `HOOK_OWNED` (holds `HOOK_MARKER`),
  `HOOK_FOREIGN` (anything else, unreadable included).
- `git_top_level` (`git rev-parse --show-toplevel`, `None` outside a work tree or without git).
- `git_hook_path` (`git rev-parse --git-path hooks/pre-commit`, SETUP-21).
- `git_ignores(root, relative, env, skipped_source)` (`git check-ignore -v`): a match whose source file ends with
  `skipped_source` does not count.
- Each git call has the `GIT_SETUP_TIMEOUT` (5 s) timeout.

### 6.4 pre-commit merge

`merge_pre_commit(text, version, cache_dir)` edits `.pre-commit-config.yaml` as lines, without a YAML library
(SETUP-10), and returns a `PreCommitMerge` (`kind`, new `text`, `note`, `refusal`):

| Situation                                          | Result                                          |
|----------------------------------------------------|-------------------------------------------------|
| No file                                            | `create`: `CREATED_HEADER`, `repos:`, the entry |
| A line matching `ENTRY_PATTERN` (`id: jccs-check`) | `keep`, note naming an older `rev`              |
| Tab indentation, a `---` or `...` after content    | refusal                                         |
| No `REPOS_PATTERN` line; `FLOW_PATTERN` line       | refusal                                         |
| `ANCHOR_PATTERN` in the `repos` block              | refusal                                         |
| Block `repos:`                                     | `insert` after its last item, its indentation   |

`entry_block` gives the entry lines (`PROGRAM_URL`, `rev: v<version>`, `id: jccs-check`, `args: [--cache,
<cache_dir>]`, SETUP-20); the handler prints them in the hint of a refusal.

### 6.5 Root .gitignore

`root_gitignore_lines(cache_dir)` gives `.JCCS/cache/`, `.JCCS/logs/`, `.JCCS/status`, plus `<cache_dir>/` when it is
relative and outside `.JCCS/`. `missing_lines` drops the lines present in the file (stripped) and the paths the
`ignored` callable reports (`git_ignores` with `skipped_source=".JCCS/.gitignore"` inside a work tree, so the
lines are still added to a project whose `.JCCS/.gitignore` already ignores them). `appended_text` adds them under
`ROOT_GITIGNORE_COMMENT` (once).

### 6.6 init planning

`project_init.py` plans and applies `jccs init` (plan 16 §3.3). `config_state` gives `CONFIG_ABSENT`,
`CONFIG_UNTOUCHED` (the bytes `check` or `init --preset <name>` generates with this version, the preset read from the
`# Preset:` header line, `PRESET_HEADER`) or `CONFIG_EDITED` (SETUP-29). `initial_preset` picks the preset to start
from (`--preset`, else the preset of an untouched file, else `DEFAULT_PRESET`); `refuse_edited` raises the I1 refusal
(`--preset` on an edited file needs `--force`).

Addon presets (plan 18 §7.5, §11.7): `run_init` and `plan_answers` build `addons.addon_presets(services)` (manifests
only; none with `--no-addons`) and pass it to `config_state`, `initial_preset`, the wizard and `render_presets`.
`PRESET_HEADER` accepts `<addon>:<preset>`. `group_presets` puts one `Addon <name>` group after `Default rulesets`
and before `Invalid`; `render_presets` widens the source column (`SOURCE_WIDTH`) for `addon:<name>`.

`build_actions(choices, state, context)` renders the configuration of an `InitChoices`, validates it with
`validated_config` (`load_config_text`, the custom rules, `build_plan`; a `PresetError` for an unknown rule, selector
or argument; a configuration with `[addons] enable` is bound to `addons.project.project_addons`, which loads the
addons fully, and the catalogue includes their rules), then calls `plan_init`, which returns the steps in order:
`config_actions` (`.JCCS/`, the configuration with a backup when it is replaced, `rules/`, `.JCCS/.gitignore`),
`gitignore_action`, `git_hook_actions` or `pre_commit_actions`, `completion_actions` (the shell of `$SHELL`, or another
shell given by the UI) and `prompt_actions` (instructions only). Every refusal is raised there, before anything is
written. `apply_init` runs the steps with `apply_actions`; an `OSError` becomes the exit `4` of the command
(plan 16 I16).

UI side (ui/08 §5, UIJ-07): the Project tab of `jccs ui` asks the questions itself and plans them as `jccs init` with
every flag explicit and `-y` would. To apply, `sources/ui/backend/project.py:ProjectBackend.apply_init` plans again,
stops before the first write when the `signature` differs from the reviewed plan (UIP-13), else calls `apply_init`.

| Symbol         | Role                                                                                        |
|----------------|---------------------------------------------------------------------------------------------|
| `InitAnswers`  | Every answer as a flag; `argv(dry_run)` is the equivalent command line                      |
| `plan_answers` | Plans the answers as `run_init` does with `-y`, writes nothing; returns an `InitPlan`       |
| `InitPlan`     | Answers, state, preset, steps and rendered text; `signature` compares two plans (UIP-13)    |
| `inspect_init` | Read-only `InitInspection` of a directory: state, current preset, parent, git, local counts |
| `StepPreview`  | One optional step planned without `--force`, then with it when refused (`needs_force`)      |

### 6.7 info data

`info.py` computes what `jccs info` prints, without rendering it:

- `info_summary(services)` is the object of `info --json`; `info_value(name, services)` one key (`--<key>`,
  `QUERY_FLAGS`). Keys that depend on the project (`rules_count`, `config_path`) are null when the project config or
  a custom rule is invalid, so the summary never fails. The project modules are imported inside those functions.
- `rules_count(services)` counts the rules of every ruleset plus the custom rules of the project (`builtin` and
  `custom` from the `RuleDefinition` properties), and three mappings sorted by name: `by_ruleset`, rules per
  qualified set (`RuleDefinition.qualified_set`, custom rules under `PROJECT_PACKAGE`); `by_package`, rules per
  `RuleDefinition.package` (`jccs`, `project`); `by_language`, rules per `RuleDefinition.language` (plan 21 §8).
- `REPORT_SCHEMA_VERSIONS` is `(4,)`: the JSON report contract versions this program writes, listed as
  `report_schema_versions` (plan 22 §7.1; version 3 since 3.5.0, plan 25 §8; version 4 since 3.8.0, plan 32).
- `cache_key(services, no_addons=)` is `info --cache-key` (plan 32, TEAM-04): the first `CACHE_KEY_LENGTH` (32)
  hexadecimal characters of a sha256 over `PROGRAM_VERSION`, `sources/cache/fingerprint.py:engine_fingerprint`, the
  name and version of each `addon_rows` row whose state is in `CACHE_KEY_ADDON_STATES` (`enabled`, `required`), and
  `_project_inputs` of the project root (`find_project_root` of the working directory). `_project_inputs(root)` lists
  `.JCCS/jccs.ini` and every file of its custom rules folder (`[paths] rules_dir`, default `rules`, read with a
  lenient `configparser`; `__pycache__` skipped), as `(path relative to the root, bytes)` sorted, so the key never
  holds an absolute path. The key is not in `SUMMARY_KEYS`: `info --json` without a query flag does not compute it.
- `environment_checks(services, dependencies=)` gives the `EnvironmentCheck` lines of `info --check-env` (plan 08
  §8): Python version, pinned dependencies (`RUNTIME_DEPENDENCIES`) and built-in rule catalog fail (`STATUS_FAIL`);
  git and the project config only warn (`STATUS_WARN`).
- `addon_rows(services, no_addons=)` gives `info --addons` (plan 18 §11.5): one `{name, version, state, api}` per
  installed or enabled addon from `addons.installed_statuses` (manifests only; the API of an invalid manifest comes
  from `peek_manifest`). `info_summary` adds the `addons` key only when the list is not empty (ADD-13).
- `addon_checks` adds `addon.<name>` lines to `environment_checks`: `ok`, `invalid` or `missing` (in
  `FAILING_STATUSES` with `STATUS_FAIL`: exit 4), `disabled` for `--no-addons`, JCCS_DISABLE_ADDONS or the global
  `[addons] disable`.
- `flatten` and `render_plain` write the `--plain` `key=value` records; a list of objects with a `name` key (the
  addon rows) gives one key per object and field (`addons.python.version=1.0.0`).

`addons.py` is the setup side of the addon system for `doctor`, `info`, `init` and the completion: it reads
`Services.candidates()` and imports manifests only (`sources/addons/loader.py:import_candidate`), never a frontend,
primitive or fixer. `usable_manifests` leaves out addons disabled for the run or the machine and invalid manifests;
`required_chain` is an addon then the addons its manifest requires, recursively.

`sources/subcommands/info/handler.py` re-exports `REPORT_SCHEMA_FILE`, `EnvironmentCheck`, `environment_checks` and
`render_plain` (`__all__`), so `sources/selftest/cases.py` keeps importing them from there.

### 6.8 Update notice

Plan 35 (NOTICE-03, NOTICE-04, NOTICE-05). `notice_block.py` owns the block of the shell rc files;
`update_notice.py` runs at the end of every command of a user session and holds the choice of the user.

Block (`render_block(shell)`): `BLOCK_START` (`# >>> jccs update notice >>>`), the version line `BLOCK_VERSION_LINE`
(`# jccs update notice 1`), a body, `BLOCK_END` (`# <<< jccs update notice <<<`). `POSIX_BODY` (bash, zsh) runs only
when `$-` holds `i` and prints `${XDG_STATE_HOME:-$HOME/.local/state}/jccs/update-notice` with `read` and `printf`;
`FISH_BODY` does the same under `status is-interactive`. No body starts a process.

| Function         | Does                                                                                                                                              |
|------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `block_state`    | `ABSENT` (no start marker), `BROKEN` (no end marker after it), `CURRENT` or `OUTDATED` (version line)                                             |
| `present_shells` | Every `Shell` found by `shutil.which` on `PATH`, plus `shells.py:login_shell`                                                                     |
| `install_block`  | Per present shell with an rc file (created for the login shell only): append, rewrite an `OUTDATED` block in place, keep `CURRENT`, skip `BROKEN` |
| `remove_block`   | Per existing rc file of every `Shell`: cut from the start marker to the end marker line, skip `BROKEN`                                            |
| `block_states`   | `{Shell: (path, BlockState)}` of every existing rc file, for `shell.update_notice`                                                                |

Each write goes through `repairs.py:back_up` (`<file>.bak-<UTC stamp>`, `-2` when taken) when the file exists, then
`_write`: a temporary `.<name>.jccs-tmp`, the mode of the replaced file (`0o644` for a new one), `os.replace`.
`BlockChange.action` is `written`, `rewritten`, `kept`, `removed`, `absent`, `skipped` or `planned` (`dry_run`).
An appended block is separated from the previous text by one blank line; removing a block at the end of the file also
removes the blank line before it.

`update_notice.py:after_command(services, tokens)`, called by `sources/application.py:_after_command`:

1. Returns at once for `QUIET_COMMANDS` (`update`, `prompt`), `--completion`, and `JCCS_NO_UPDATE_CHECK=1`.
2. `interactive` is stdin or stderr a terminal, no `--ci`, `CI` unset; `start_check` runs with `[update] check`
   (`GlobalConfig.update_check`) and `Services.update_starter`.
3. Returns for a non-interactive run, `SCREEN_COMMANDS` (`ui`, `watch`), `quiet_line` (a flag of `QUIET_FLAGS`, or
   `-f`/`--format` other than `text`) or stderr not a terminal.
4. `[update] notice` unset, stdin a terminal, `check` true and a global directory: `_ask` puts `NOTICE_QUESTION` with
   `ask_yes_no(default=True)`, then `apply_choice` and one `jccs: <line>` per `describe_changes` line. An interrupted
   question stores nothing; an `OSError` of the rc files prints a warning and stores `output`.
5. Else, with `notice` neither `shell` nor `off` and `check` true, `notice.py:output_notice` gives the line, written
   dim on stderr as `jccs: notice: <text>`.

`apply_choice(services, shell, dry_run)` calls `install_block` or `remove_block`, then `save_notice_choice` with
`UPDATE_NOTICE_SHELL` or `UPDATE_NOTICE_OUTPUT` (not on a dry run). `save_notice_choice` edits
`~/.JCCS-global/config.ini` with `sources/configs/editor.py:IniEditor`, creates the folder (`0o700`) and the file when
missing, writes with `write_atomically`, and restores the old text when the result does not load. The `init` handler
(`sources/subcommands/init/handler.py:_update_notice`) calls `apply_choice` for `--install-update-notice` and
`--remove-update-notice` and turns an `OSError` into `ProjectEnvironmentError` (exit `4`).

## 7. Extension points

| Change               | Where                                                                                                                                                                 |
|----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| New check            | A `_result(...)` in the function of its group, at its catalogue place; ID `<group>.<name>` in `DOCTOR_CHECK_IDS`, and a fault in `tests/JT/DOCTOR/faults.py`          |
| New group            | A `DoctorGroup` member (order = run order) and an entry in `GROUP_CHECKS`                                                                                             |
| New repair           | An operation in `repairs.py`, a `Repair(action, apply, level)` on the result (`confirm` for an installer or a committed file); never a deletion; a fault of its level |
| New shell            | `Shell` member, `completion_candidates` and `rc_file` branches                                                                                                        |
| New `init` step kind | An `InitAction` member and its `DONE_WORDS` entry                                                                                                                     |
| New `init` step      | A step builder in `project_init.py`, called from `plan_init`; a flag in `InitAnswers.argv`                                                                            |
| New `info` key       | `info.py:info_summary`, `SUMMARY_KEYS` or `QUERY_FLAGS`; rendering in the info handler                                                                                |

Tests: `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Doctor.py`, through `run_main` with a temporary `HOME` and
`JCCS_GLOBAL_DIR`; the fault catalogue, its coverage and the repair contract in `tests/JT/DOCTOR/` (`devs/docs/tests.md`
§5.12); a change of an install method, an installer or a launcher also runs `make tests-doctor-install` (the Tests
workflow runs it on every pull request). Document a new check in `docs/guides/doctor.md`. The `init` operations are
tested in the `SETUP` group (`tests/JT/SETUP/JT_SETUP_JCCS_Hooks.py`, `JT_SETUP_JCCS_PreCommit.py`) and through
`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py`; document a change in `docs/guides/init.md`.

## 8. Invariants and limits

INVARIANT: `run_checks` writes nothing and creates no directory (`JT_APPLICATION_JCCS_Doctor:JT_doctor_report`
compares the tree of the project, `HOME` and the global directory), except the update state of an online
`install.update` (plan 35).
INVARIANT: `install.update_notice` never deletes the notice file: a stale one is moved aside (`auto` repair).
INVARIANT: `sources/setup/` imports no `sources/engine/` module except `engine/plan.py:build_plan`, inside
`project_init.py:validated_config` (preset validation of `init`, SETUP-36).
INVARIANT: `plan_answers` and `inspect_init` write nothing; the UI writes only through `apply_init`, with the steps
`run_init` plans for the same flags.
INVARIANT: the target column of the `init` lines is as wide as the longest target
(`JT_SETUP_JCCS_Hooks:JT_action_lines`).
INVARIANT: the rules of `.JCCS/.gitignore` never stop `init` from adding the root `.gitignore` lines
(`JT_APPLICATION_JCCS_Init:JT_init_presets_and_existing_config`, project created by `check`).
INVARIANT: a backup made by `init` is never overwritten (`actions.py:next_backup`,
`JT_SETUP_JCCS_Hooks:JT_backups_and_atomic_writes`).
INVARIANT: `merge_pre_commit` never rewrites a layout it refuses (`JT_SETUP_JCCS_PreCommit:JT_pre_commit_refusals`).
INVARIANT: a corrupt file is moved aside, never deleted (`repairs.py:move_aside`, `JT_doctor_fix`).
INVARIANT: only a file with the JCCS completion header is rewritten (`JT_doctor_completion`).
INVARIANT: without addon installed or enabled, `doctor`, `info` and `init` print what they printed before the addon
           system, plus the single `addons` line of `doctor` (`JT_doctor_addons_vanilla`, `JT_info_addons`).
INVARIANT: no `addons.*` result is `fixable`; their repairs are `confirm` (`JT_doctor_addons`).
INVARIANT: a `confirm` repair runs only after its own `y` on a terminal: `-y` never answers it, without a terminal it
           is listed as `needs a terminal`, and `--no-install` does not offer it
           (`JT_DOCTOR_JCCS_Contract:JT_contract_confirm_needs_an_answer`, `JT_DOCTOR_JCCS_Faults`).
LIMIT:     `addons.<name>.startup` measures the first import in the process; a manifest imported earlier (tests,
           `project.config`) reads near 0 ms.
LIMIT:     the configuration written from an addon preset lists only the vanilla rules as commented `[rule:<id>]`
           blocks (`InitContext.rules` is the vanilla catalogue).
LIMIT:     `inspect_init` (UI) passes no addon presets to `config_state`: a file written from `<addon>:<preset>` reads
           as edited in the Project tab.
LIMIT:     completion files are found only at the paths of `completion_candidates`; a file in another `fpath`
directory is not seen.
LIMIT:     `shell.prompt` and the rc part of `shell.completion.*` look for literal text and miss rc files that source
other files.
LIMIT:     `project.hooks` and `project.gitignore` call `git_run` with a literal 2 s timeout, not a named constant.
LIMIT:     an installer that finds the package already installed may change nothing (`pip install`, `uv pip install`
           without an upgrade flag): the repair reads `done` and the second run keeps the `error` and its hint.
LIMIT:     `install.dependencies` sees only a pinned package JCCS does not import before the checks run; a missing
           `jarbin-toolkit-*` stops every command first, with the missing-module error of `application.py:main`
           (exit `4`, `MISSING_MODULE_HINT`).
LIMIT:     `pipx inject` takes no pin for JCCS itself: pip may upgrade JCCS when the addon needs it; the question shows
           the command.
LIMIT:     the pre-commit merge refuses valid YAML layouts it cannot edit safely; the user pastes the printed block.
LIMIT:     `hooks.py` holds its own `GIT_SETUP_TIMEOUT` (5 s) while `doctor.py` uses a literal 2 s.
INVARIANT: the update notice block is written only after a yes, a flag of `init` or a `confirm` repair, with a backup
of an existing file; removal cuts exactly the marked lines
(`JT_SETUP_JCCS_NoticeBlock:JT_notice_block_write_and_remove`).
INVARIANT: the rendered blocks print the notice in interactive bash, zsh and fish and start no process
(`JT_notice_block_bash`, `JT_notice_block_zsh`, `JT_notice_block_fish`).
INVARIANT: services not built by `Services.from_process` never start a check, ask or print the notice line
(`JT_APPLICATION_JCCS_UpdateNotice:JT_notice_tests_never_check`).
LIMIT:     a block with a start marker and no end marker is never changed automatically; the user edits it.
LIMIT:     `shell.update_notice` requires the block in the rc file of the login shell only; another present shell
without its block is not reported.
LIMIT:     `after_command` runs only when the command returns: a command stopped by a `JccsError` starts no check.
INVARIANT: `sources/outputs/json/doctor.schema.json` (`DOCTOR_SCHEMA_FILE`) accepts the `doctor --json` report, with and
           without a project and after `--fix` (`JT_APPLICATION_JCCS_Doctor:JT_doctor_json_schema`, `JT_doctor_fix`; plan 36
           POLISH-14).
INVARIANT: `info --cache-key` gives the same key for a copy of the project in another folder, and another key when
           `.JCCS/jccs.ini` or a custom rule file changes (`JT_APPLICATION_JCCS_Info:JT_info_cache_key`).
LIMIT:     the cache key hashes the configuration files as bytes: a comment edit in `jccs.ini` changes the key.
