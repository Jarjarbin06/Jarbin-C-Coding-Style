# setup

Code:    sources/setup/
Plans:   devs/plans/16-project-setup.md, devs/plans/02-cli-specification.md,
         devs/plans/12-distribution-and-maintenance.md
Checked: 2026-12-08

Health checks of the installation, the shell files, the project and the global directory, and their safe repairs:
the domain side of `jccs doctor`.

## 1. Responsibility

`sources/setup/` runs the checks of plan 16 §4.3 and describes what `doctor --fix` may repair. It returns results;
it never prints, asks or exits. The handler `sources/subcommands/doctor/handler.py` builds the context, renders the
results, asks for the confirmation and applies the repairs (`devs/docs/sources/subcommands.md` §14).

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/`, `sources/services.py`,
  `sources/cli/completion.py:generate_completion`, `sources/configs/project.py`, `sources/rules/catalog.py`,
  `sources/fixers/journal.py` (`list_journals`, `journals_directory`), `sources/insights/store.py:HistoryStore`,
  `sources/integrations/update/` (`detect_install`, `available_releases`, `http_fetcher`, `select_latest`),
  `sources/utils/build_info.py` and `sources/utils/git.py:git_run`.
- It MUST NOT import `sources/engine/`: no analysis runs in `doctor`. The modules of other packages are imported
  inside the check functions, so a group that does not run loads nothing of them.
- The checks MUST NOT write: every file is opened read-only (SQLite with a `mode=ro` URI). Only the `Repair.apply`
  callables write, and only when the handler calls them.
- `environment.py` is also used by `sources/subcommands/info/handler.py:environment_checks` (`info --check-env`).

## 2. Files

| File             | Holds                                                                                          |
|------------------|------------------------------------------------------------------------------------------------|
| `__init__.py`    | Empty                                                                                          |
| `doctor.py`      | `Repair`, `CheckResult`, `DoctorContext`, one function per group, `GROUP_CHECKS`, `run_checks` |
| `environment.py` | `python_status`, `dependency_status`, `builtin_rules_status` (shared with `info --check-env`)  |
| `repairs.py`     | `move_aside`, `regenerate_completion`, `make_private`                                          |
| `shells.py`      | `home_of`, `login_shell`, `completion_candidates`, `rc_file`, `rc_mentions` (read-only)        |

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
subcommands.doctor.handler._context            DoctorContext (root, global directory, offline, git work tree)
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
                   ->  handler._repair: Repair.apply (setup.repairs) -> run_checks again
```

## 4. Check catalogue

The IDs, groups and order follow plan 16 §4.3. `DOCTOR_HTTP_TIMEOUT`, `CACHE_WARNING_SIZE`, `HOOK_MARKER`,
`DIRECTORY_PRIVATE_MODE` and `UTC_STAMP_FORMAT` are in `sources/constants.py`.

| ID                         | Problem statuses                                        | Repair (`Repair.action`)           |
|----------------------------|---------------------------------------------------------|------------------------------------|
| `install.python`           | `error` under `MINIMUM_PYTHON`                          | -                                  |
| `install.dependencies`     | `error`: a pin missing or at another version            | -                                  |
| `install.rules`            | `error`: the built-in catalog fails to load             | -                                  |
| `install.method`           | `warning`: `detect_install` method `unknown`            | -                                  |
| `install.path`             | `warning`: no `jccs` on `PATH`, or another one first    | -                                  |
| `install.update`           | `warning`: newer stable release, or check failed        | -                                  |
| `install.ui`               | none: `ok` with or without `textual`                    | -                                  |
| `shell.completion.<shell>` | `warning` stale, foreign or missing; zsh `error` (old)  | `regenerate <path>` (JCCS header)  |
| `shell.prompt`             | none: `ok` with or without `jccs prompt` in the rc file | -                                  |
| `project.directory`        | `warning`: no `.JCCS/`; the other project checks skip   | `create <path>`                    |
| `project.config`           | `error`: `load_project_config` raised                   | -                                  |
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

Details of the checks:

- `install.update` is the only network access: `available_releases` with `http_fetcher(env, DOCTOR_HTTP_TIMEOUT)`
  and `git_timeout=DOCTOR_HTTP_TIMEOUT`. A `JccsError` becomes `could not check for updates: <first line>`. With
  `offline`, it is `skipped`.
- `install.path` compares `shutil.which("jccs", path=$PATH)` with the resolved `sys.argv[0]`; when the running entry
  is not named `jccs` (tests, `python -m sources`), the found path is `ok`.
- `shell.completion.<shell>`: the first existing file of `shells.completion_candidates` is compared byte for byte
  with `generate_completion(ROOT_COMMAND, shell)`. A zsh file holding `OLD_ZSH_LINE` (`emulate -L zsh`) is an
  `error`; a file holding `COMPLETION_HEADER` is stale; any other file is foreign and gets no repair. A repair is
  offered only for a file with the header that `os.access(W_OK)` allows. Without a file: `ok` when the rc file holds
  `COMPLETION_LOADER`, `warning` for the shell of `$SHELL`, else `skipped`.
- `project.*` runs when `DoctorContext.root` is set; else every project check is `skipped` (`not inside a project`).
  An invalid configuration skips `project.rules` and `project.cache`.
- `project.cache` and `global.history` run `PRAGMA quick_check` on a read-only connection (`_sqlite_problem`).
  `global.history` then opens `HistoryStore.open_reader`, which raises `HistoryStoreError` for a newer schema.
- `project.hooks`: `.pre-commit-config.yaml` holding `PRE_COMMIT_ENTRY` (`id: jccs-check`), else the file of
  `git rev-parse --git-path hooks/pre-commit` holding `HOOK_MARKER`.
- `project.gitignore`: `git check-ignore -q` on `.JCCS/status`, `.JCCS/cache/x`, `.JCCS/logs/x` and
  `.JCCS/fix-journal/x`; exit `1` (`GIT_NOT_IGNORED`) is a missing path, another non-zero exit skips the check.
- `global.*` never creates the global directory: a missing one is `ok` (`not created yet`), the other global checks
  `skipped`.
- Paths in messages and actions show the home directory as `~` (`_home_text`); `details` keeps absolute paths.

## 5. Repairs

`repairs.py` holds the operations, `doctor.py` binds them to a path in a `Repair`:

| Function / helper       | Effect                                                                                      |
|-------------------------|---------------------------------------------------------------------------------------------|
| `regenerate_completion` | Writes `generate_completion(ROOT_COMMAND, shell)` over the file                             |
| `doctor._ensure`        | `ensure_project_directory(root, RuleCatalog.load().rules.values())`, as `check` does        |
| `move_aside`            | Renames to `<name>.corrupt-<UTC UTC_STAMP_FORMAT>`, `-2`, `-3` when taken; returns it  |
| `doctor._ignore_state`  | Appends the missing lines of `PROJECT_GITIGNORE` to `.JCCS/.gitignore` (writes it if empty) |
| `make_private`          | `os.chmod(directory, DIRECTORY_PRIVATE_MODE)`                                               |

No repair installs a package, edits a shell rc file, writes a hook or a pre-commit file, or deletes a file.

## 6. Extension points

| Change     | Where                                                                                      |
|------------|--------------------------------------------------------------------------------------------|
| New check  | A `_result(...)` in the function of its group, at its catalogue place; ID `<group>.<name>` |
| New group  | A `DoctorGroup` member (order = run order) and an entry in `GROUP_CHECKS`                  |
| New repair | An operation in `repairs.py`, a `Repair(action, apply)` on the result; never a deletion    |
| New shell  | `Shell` member, `completion_candidates` and `rc_file` branches                             |

Tests: `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Doctor.py`, through `run_main` with a temporary `HOME` and
`JCCS_GLOBAL_DIR`. Document a new check in `docs/guides/doctor.md`.

## 7. Invariants and limits

INVARIANT: `run_checks` writes nothing and creates no directory (`JT_APPLICATION_JCCS_Doctor:JT_doctor_report`
compares the tree of the project, `HOME` and the global directory).
INVARIANT: `sources/setup/` imports no `sources/engine/` module.
INVARIANT: a corrupt file is moved aside, never deleted (`repairs.py:move_aside`, `JT_doctor_fix`).
INVARIANT: only a file with the JCCS completion header is rewritten (`JT_doctor_completion`).
LIMIT:     completion files are found only at the paths of `completion_candidates`; a file in another `fpath`
directory is not seen.
LIMIT:     `shell.prompt` and the rc part of `shell.completion.*` look for literal text and miss rc files that source
other files.
LIMIT:     `project.hooks` and `project.gitignore` call `git_run` with a literal 2 s timeout, not a named constant.
LIMIT:     `project.hooks` only detects a hook; the old marker, old `rev` and uninstalled pre-commit warnings of plan 16
§4.3 are not checked.
LIMIT:     `install.ui` does not compare the `textual` version with a pin (plan 17 has no pin yet).
TODO:      `integrations.notify` (`notify-send`, `gdbus`) once `watch --notify` exists (plan 14, plan 16 §4.3).
TODO:      `sources/outputs/json/doctor.schema.json` and a schema test for `doctor --json` (plan 16 §4.5).
