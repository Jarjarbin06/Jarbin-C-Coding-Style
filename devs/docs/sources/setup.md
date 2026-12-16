# setup

Code:    sources/setup/
Plans:   devs/plans/16-project-setup.md, devs/plans/02-cli-specification.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/17-terminal-ui.md,
         devs/plans/ui/08-project-and-setup.md, devs/plans/ui/09-system.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md
Checked: 2026-12-16

Health checks of the installation, the shell files, the project and the global directory, and their safe repairs:
the domain side of `jccs doctor`; the planning and file operations of `jccs init`: steps, backups, atomic writes,
wizard questions, git hook, pre-commit merge and root `.gitignore` lines; and the data of `jccs info`.

## 1. Responsibility

`sources/setup/` runs the checks of plan 16 §4.3 and describes what `doctor --fix` may repair. It returns results;
it never prints, asks or exits. The handler `sources/subcommands/doctor/handler.py` builds the context, renders the
results, asks for the confirmation and applies the repairs (`devs/docs/sources/subcommands.md` §14).

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/`, `sources/services.py`,
  `sources/cli/completion.py:generate_completion`, `sources/configs/project.py`, `sources/configs/preset.py`
  (`project_init.py`), `sources/rules/catalog.py`, `sources/insights/store.py:global_directory` (`project_init.py`),
  `sources/fixers/journal.py` (`list_journals`, `journals_directory`), `sources/insights/store.py:HistoryStore`,
  `sources/integrations/update/` (`detect_install`, `available_releases`, `http_fetcher`, `select_latest`),
  `sources/utils/build_info.py` and `sources/utils/git.py:git_run`.
- It MUST NOT import `sources/engine/` for `doctor` and `info`: no analysis runs there. The modules of other packages
  are imported inside the check functions, so a group that does not run loads nothing of them. The only `engine`
  import is `sources/engine/plan.py:build_plan`, inside `project_init.py:validated_config` (selection and binding of
  a preset, no analysis, SETUP-36).
- The checks MUST NOT write: every file is opened read-only (SQLite with a `mode=ro` URI). Only the `Repair.apply`
  callables write, and only when the handler calls them.
- `environment.py` is also used by `sources/setup/info.py:environment_checks` (`info --check-env`).
- `project_init.py` holds the logic of `jccs init` moved out of `sources/subcommands/init/handler.py` (section 6.6):
  configuration state, presets, step planning, refusals and application. `actions.py`, `hooks.py`, `precommit.py` and
  `gitignore.py` build or apply its steps. The handler keeps the questions (`_choose`, `wizard.py`) and the output.
  `wizard.py` is the only module that reads stdin and writes stderr, through `Services`.
- `info.py` holds the data of `jccs info` moved out of `sources/subcommands/info/handler.py` (section 6.7); the
  handler keeps the human rendering and the exit codes.
- Callers outside `sources/subcommands/`: `sources/ui/backend/project.py` (`project_init.py`, the init wizard of the
  Project tab) and `sources/ui/backend/system.py` (`info.py`, `doctor.py` through the doctor handler).
- The texts shared by `doctor` and `init` (`COMPLETION_HEADER`, `COMPLETION_LOADER`, `PROMPT_LOADER`,
  `PRE_COMMIT_ENTRY`, `PRE_COMMIT_FILE`, `HOOK_MARKER`) live in `sources/constants.py`.

## 2. Files

| File              | Holds                                                                                                                                           |
|-------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `__init__.py`     | Empty                                                                                                                                           |
| `actions.py`      | `Action`, `DONE_WORDS`, `next_backup`, `copy_file`, `write_atomic`, `apply_actions`                                                             |
| `wizard.py`       | `ask_choice`, `ask_yes_no`, `match_answer`, `MAXIMUM_ATTEMPTS`                                                                                  |
| `hooks.py`        | `render_git_hook`, `hook_state`, `git_top_level`, `git_hook_path`, `git_ignores`, `shell_quote`                                                 |
| `precommit.py`    | `PreCommitMerge`, `entry_block`, `merge_pre_commit`                                                                                             |
| `gitignore.py`    | `ROOT_GITIGNORE_COMMENT`, `root_gitignore_lines`, `missing_lines`, `appended_text`                                                              |
| `doctor.py`       | `Repair`, `CheckResult`, `DoctorContext`, one function per group, `GROUP_CHECKS`, `run_checks`                                                  |
| `environment.py`  | `python_status`, `dependency_status`, `builtin_rules_status` (shared with `info --check-env`)                                                   |
| `repairs.py`      | `move_aside`, `regenerate_completion`, `make_private`                                                                                           |
| `shells.py`       | `home_of`, `login_shell`, `completion_candidates`, `rc_file`, `rc_mentions` (read-only)                                                         |
| `project_init.py` | `InitChoices`, `InitContext`, `config_state`, `initial_preset`, `refuse_edited`, `validated_config`, `plan_init`, `build_actions`, `apply_init` |
| `project_init.py` | Step builders: `config_actions`, `gitignore_action`, `git_hook_actions`, `pre_commit_actions`, `completion_actions`, `prompt_actions`           |
| `project_init.py` | `render_presets`, `group_presets`, `parent_project`, `global_dir`, `shown`, `prompt_loaded`, `next_step`, `load_rules`                          |
| `project_init.py` | UI side: `InitAnswers`, `InitPlan`, `plan_answers`, `StepPreview`, `InitInspection`, `inspect_init`                                             |
| `info.py`         | `EnvironmentCheck`, `environment_checks`, `info_summary`, `info_value`, `rules_count`, `config_path`, `license_info`                            |
| `info.py`         | `flatten`, `render_plain`, `REPORT_SCHEMA_VERSIONS`, `SUMMARY_KEYS`                                                                             |
| `info.py`         | `addon_rows`, `addon_checks`                                                                                                                    |
| `addons.py`       | `project_requirements`, `installed_statuses`, `usable_manifests`, `required_chain`, `addon_presets`, `completion_addons`                        |

Model (`doctor.py`, frozen slotted dataclasses):

| Class           | Fields                                                                                           |
|-----------------|--------------------------------------------------------------------------------------------------|
| `CheckResult`   | `id`, `group` (`DoctorGroup`), `status` (`DoctorStatus`), `message`, `hint`, `details`, `repair` |
| `Repair`        | `action` (text shown before the confirmation), `apply` (callable, raises `OSError`/`JccsError`)  |
| `DoctorContext` | `services`, `root` (or `None`), `global_directory` (or `None`), `offline`, `git_work_tree`       |

`CheckResult.fixable` is true when a `repair` exists and the status is `warning` or `error`. `_result` builds a result
and takes the group from the first part of the ID.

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
                   ->  handler.apply_repairs: Repair.apply (setup.repairs) -> run_checks again
                   ->  handler.write_repair_log: <global>/logs/doctor-<UTC time>.log

subcommands.init.handler.run_init               flags, wizard answers (_choose)
  -> setup.project_init.config_state, initial_preset, refuse_edited
  -> setup.project_init.build_actions           validated_config, plan_init: every refusal raised here
  -> setup.project_init.apply_init              apply_actions, exit 4 on a failed write
ui.backend.project                              InitAnswers -> plan_answers (InitPlan) | inspect_init
```

## 4. Check catalogue

The IDs, groups and order follow plan 16 §4.3. `DOCTOR_HTTP_TIMEOUT`, `CACHE_WARNING_SIZE`, `HOOK_MARKER`,
`DIRECTORY_PRIVATE_MODE` and `UTC_STAMP_FORMAT` are in `sources/constants.py`.

| ID                         | Problem statuses                                        | Repair (`Repair.action`)           |
|----------------------------|---------------------------------------------------------|------------------------------------|
| `install.python`           | `error` under `MINIMUM_PYTHON`                          | -                                  |
| `install.dependencies`     | `error`: a pin missing or at another version            | -                                  |
| `install.rules`            | `error`: the built-in rulesets or rules fail to load    | -                                  |
| `install.method`           | `warning`: `detect_install` method `unknown`            | -                                  |
| `install.path`             | `warning`: no `jccs` on `PATH`, or another one first    | -                                  |
| `install.launchers`        | `warning`: several `jccs`, or a foreign `#!` Python     | -                                  |
| `install.pipx`             | `warning`: pipx venv of JCCS without its `jccs` link    | -                                  |
| `install.update`           | `warning`: newer stable release, or check failed        | -                                  |
| `install.ui`               | none: `ok` with or without `textual`                    | -                                  |
| `shell.completion.<shell>` | `warning` stale, foreign or missing; zsh `error` (old)  | `regenerate <path>` (JCCS header)  |
| `shell.prompt`             | none: `ok` with or without `jccs prompt` in the rc file | -                                  |
| `project.directory`        | `warning`: no `.JCCS/`; the other project checks skip   | `create <path>`                    |
| `project.config`           | `error`: the config, its selectors or rulesets fail     | -                                  |
| `project.rules`            | `error`: the custom rules fail to load                  | -                                  |
| `project.cache`            | `warning`: corrupt, or larger than `CACHE_WARNING_SIZE` | `move <path> aside` (corrupt only) |
| `project.journal`          | `warning`: a `manifest.json` is unreadable              | -                                  |
| `project.hooks`            | none: `ok` with or without a hook                       | -                                  |
| `project.gitignore`        | `warning`: a local state path is not ignored            | `update .JCCS/.gitignore`          |
| `global.directory`         | `error` not writable; `warning` mode not `0700`         | `chmod 700 <path>` (mode only)     |
| `global.config`            | `error`: `load_global_config` raised                    | -                                  |
| `global.history`           | `error`: corrupt, unreadable or newer schema            | `move <path> aside`                |
| `global.projects`          | `warning`: a snapshot is not valid JSON                 | `move N snapshot(s) aside`         |
| `integrations.git`         | `warning`: no `git` on `PATH`                           | -                                  |
| `addons.<name>.manifest`   | `error`: refused entry point, import failure, invalid   | - (hint: fix or uninstall)         |
| `addons.<name>.api`        | `error`: `check_api` refuses the API of the manifest    | -                                  |
| `addons.<name>.startup`    | `warning`: import over `ADDON_STARTUP_LIMIT` (50 ms)    | -                                  |
| `addons.project`           | `error`: an enabled addon missing or out of range       | - (hint: `install_command`)        |
| `addons.path`              | `warning`: `JCCS_ADDON_PATH` is set                     | -                                  |

Details of the checks:

- `install.update` is the only network access: `available_releases` with `http_fetcher(env, DOCTOR_HTTP_TIMEOUT)`
  and `git_timeout=DOCTOR_HTTP_TIMEOUT`. A `JccsError` becomes `could not check for updates: <first line>`. With
  `offline`, it is `skipped`.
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
- `project.cache` and `global.history` run `PRAGMA quick_check` on a read-only connection (`_sqlite_problem`).
  `global.history` then opens `HistoryStore.open_reader`, which raises `HistoryStoreError` for a newer schema.
- `project.hooks`: `.pre-commit-config.yaml` holding `PRE_COMMIT_ENTRY` (`id: jccs-check`), else the file of
  `git rev-parse --git-path hooks/pre-commit` holding `HOOK_MARKER`.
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
  addons are not disabled, the `requires` chain through `addon_statuses`. No `addons.*` result has a `Repair`:
  `--fix` never installs or removes an addon (SETUP-17).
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

No repair installs a package, edits a shell rc file, writes a hook or a pre-commit file, or deletes a file.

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
addons fully, and the catalogue includes their rules), then calls `plan_init`, which returns the steps in order: `config_actions` (`.JCCS/`, the configuration
with a backup when it is replaced, `rules/`, `.JCCS/.gitignore`), `gitignore_action`, `git_hook_actions` or
`pre_commit_actions`, `completion_actions` (the shell of `$SHELL`, or another shell given by the UI) and
`prompt_actions` (instructions only). Every refusal is raised there, before anything is written. `apply_init` runs
the steps with `apply_actions`; an `OSError` becomes the exit `4` of the command (plan 16 I16).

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
- `REPORT_SCHEMA_VERSIONS` is `(3,)`: the JSON report contract versions this program writes, listed as
  `report_schema_versions` (plan 22 §7.1; version 3 since 3.5.0, plan 25 §8).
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

## 7. Extension points

| Change               | Where                                                                                      |
|----------------------|--------------------------------------------------------------------------------------------|
| New check            | A `_result(...)` in the function of its group, at its catalogue place; ID `<group>.<name>` |
| New group            | A `DoctorGroup` member (order = run order) and an entry in `GROUP_CHECKS`                  |
| New repair           | An operation in `repairs.py`, a `Repair(action, apply)` on the result; never a deletion    |
| New shell            | `Shell` member, `completion_candidates` and `rc_file` branches                             |
| New `init` step kind | An `InitAction` member and its `DONE_WORDS` entry                                          |
| New `init` step      | A step builder in `project_init.py`, called from `plan_init`; a flag in `InitAnswers.argv` |
| New `info` key       | `info.py:info_summary`, `SUMMARY_KEYS` or `QUERY_FLAGS`; rendering in the info handler     |

Tests: `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Doctor.py`, through `run_main` with a temporary `HOME` and
`JCCS_GLOBAL_DIR`. Document a new check in `docs/guides/doctor.md`. The `init` operations are tested in the `SETUP`
group (`tests/JT/SETUP/JT_SETUP_JCCS_Hooks.py`, `JT_SETUP_JCCS_PreCommit.py`) and through
`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py`; document a change in `docs/guides/init.md`.

## 8. Invariants and limits

INVARIANT: `run_checks` writes nothing and creates no directory (`JT_APPLICATION_JCCS_Doctor:JT_doctor_report`
compares the tree of the project, `HOME` and the global directory).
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
INVARIANT: no `addons.*` result is repairable (`JT_doctor_addons`).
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
LIMIT:     `project.hooks` only detects a hook; the old marker, old `rev` and uninstalled pre-commit warnings of plan 16
§4.3 are not checked.
LIMIT:     the pre-commit merge refuses valid YAML layouts it cannot edit safely; the user pastes the printed block.
LIMIT:     `hooks.py` holds its own `GIT_SETUP_TIMEOUT` (5 s) while `doctor.py` uses a literal 2 s.
LIMIT:     `install.ui` does not compare the `textual` version with its pin `sources/constants.py:UI_DEPENDENCIES`.
TODO:      `integrations.notify` (`notify-send`, `gdbus`): `watch --notify` exists, the check is still deferred
           (SETUP-28, plan 16 §4.3).
TODO:      `sources/outputs/json/doctor.schema.json` and a schema test for `doctor --json` (plan 16 §4.5).
