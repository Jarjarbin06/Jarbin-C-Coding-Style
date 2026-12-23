# integrations

Code:    sources/integrations/
Plans:   devs/plans/01-core-architecture.md, devs/plans/10-integrations.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/14-watch-and-shell.md,
         devs/plans/16-project-setup.md, devs/plans/17-terminal-ui.md, devs/plans/18-addon-system.md,
         devs/plans/32-team-adoption.md, devs/plans/35-update-notice.md, devs/plans/37-hardening.md
Checked: 2026-12-23

Adapters to the world outside the project: the git executable, the CI environment, the release services used by
`jccs update`, the interactive shells that show the prompt segment, and the desktop notifications of `jccs watch`.

## 1. Responsibility

`sources/integrations/` talks to external programs, files and services, and turns them into plain Python values or
`ProjectEnvironmentError` (exit `4`).

- It MUST NOT depend on `engine` (plan 01). Today it imports only `sources/errors/environment.py`,
  `sources/utils/git.py` (git runner), `sources/constants.py` (shared constants: program name and version, git
  timeout, symbol sets, release names, notification limits, `SEVERITY_RANK`), `sources/enums.py` (`shell/`,
  `notify/`, `review/`) and its own modules, except `review/suggest.py`, which imports `sources/fixers/engine.py`
  (`FixOptions`, `collect_fixes`), `sources/fixers/model.py` and `sources/fixers/conflicts.py`.
- `sources/constants.py` imports `shell/symbols.py`: `symbols.py` MUST NOT import `sources/constants.py`.
- It never reads `os.environ` implicitly when an environment mapping is passed: callers pass
  `sources/services.py:Services.env`.
- Network access exists only in `update/` and is reached only from `jccs update`, from the `install.update` check
  of `jccs doctor` (plan 01 confines the network to `update`; plan 16 §4.6 adds the doctor check, 3 s timeout), and
  from the detached background check of `update/notice.py:record_main` (plan 35, `NOTICE_HTTP_TIMEOUT`, 5 s).
- Every external process runs with an argument list (never a shell) and a timeout.

| Sub-package | Used by                                                                                           |
|-------------|---------------------------------------------------------------------------------------------------|
| `git/`      | `check --changed-only` (`subcommands/check/handler.py:read_options`), `update` on a git checkout  |
|             | `check --changed-lines` (`read_options`, `changed_lines_report`)                                  |
| `ci/`       | `check --ci` under GitHub Actions (`subcommands/check/handler.py:_github_files`, `read_settings`) |
| `update/`   | `jccs update` (`subcommands/update/handler.py`)                                                   |
|             | update notice: `setup/update_notice.py:after_command`, `setup/doctor.py`, `ui/app.py` (plan 35)   |
| `shell/`    | `jccs prompt` (`subcommands/prompt/handler.py:run_prompt`)                                        |
| `notify/`   | `jccs watch --notify` (`subcommands/watch/handler.py:build_session`, `watch/session.py:_notify`)  |
| `editors/`  | Nothing: empty package reserved for editor integrations (plan 10 §9)                              |

`sources/ui/backend/` (the `jccs ui` backend) also calls `git/` (Findings scope), `update/` (System tab), `shell/`
(snippets and segment preview) and `notify/` (live mode).

## 2. Files

| File                   | Holds                                                                                                                                |
|------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `git/repository.py`    | `run_git`, `repository_root`, `verify_ref`, `changed_files`, `staged_contents` (plan 37, HARDEN-11)                                  |
| `git/repository.py`    | `ChangedLines`, `HUNK_HEADER`, `parse_unified_zero`, `changed_lines` (plan 32, TEAM-02)                                              |
| `ci/github.py`         | `in_github_actions`, `step_summary`, `step_outputs`, `write_github_files`                                                            |
| `review/suggest.py`    | `ReviewSuggestion`, `review_suggestions`, `fix_suggestions`, `line_span` (plan 36, POLISH-06, POLISH-11)                             |
| `review/post.py`       | `post_github`, `post_gitlab`, `comment_body`, `summary_body`, `http_request`, `main`; standard library only                         |
| `update/releases.py`   | `Version`, `Release`, version parsing, release sources, `http_fetcher`, notes                                                        |
| `update/state.py`      | `UpdateState`, `PreviousInstall`, `state_directory`, `load_state`, `save_state`                                                      |
| `update/notice.py`     | `notice_text`, `notice_path`, `newer_release`, `check_due`, `check_wanted`, `check_command`, `start_check`, `record_check`           |
| `update/notice.py`     | `write_notice`, `remember_latest`, `output_notice`, `known_notice`, `record_main` (plan 35)                                          |
| `update/installers.py` | `InstallTarget`, `detect_install`, `available_releases`, `install`, `restore`, `manual_command`, `ui_extra_installed`, `requirement` |
| `update/installers.py` | `addon_requirement`, `reinject_command`, `_reinject` (addons kept by an update, plan 18 §11.8)                                       |
| `update/addons.py`     | `AddonDistribution`, `installed_addons`, `jccs_constraint`, `incompatible`, `conflict_warning`, `normalised`                         |
| `update/addons.py`     | `TargetApi`, `notes_api`, `target_api`, `api_problem`, `revision_warning`, `api_warning`, `invalid_addons` (plan 18 §8)              |
| `shell/symbols.py`     | `SymbolSet` (marks of one prompt symbol set); no imports from `sources/`                                                             |
| `shell/status.py`      | `find_status`, `parse_status`, `render_segment`, `read_segment`                                                                      |
| `shell/snippets.py`    | `BASH_SNIPPET`, `ZSH_HOOK`, `ZSH_SNIPPET`, `P10K_SNIPPET`, `FISH_SNIPPET`                                                            |
| `shell/snippets.py`    | `render_snippet`, `_checked`                                                                                                         |
| `notify/notifier.py`   | `select_backend`, `notification_command`, `gvariant_string`, `should_notify`                                                         |
| `notify/notifier.py`   | `Notifier` (rate limit, failure count), `BACKEND_NOTIFY_SEND`, `BACKEND_GDBUS`                                                       |
| `editors/__init__.py`  | Empty                                                                                                                                |

## 3. git

### 3.1 run_git

`git/repository.py:run_git(directory, *arguments, environment, timeout)` is the entry point to git in this package. It
runs `sources/utils/git.py:git_run`, the single call site of git for all of JCCS:

- `git -C <directory> <arguments>` as an argument list, timeout `sources/constants.py:GIT_TIMEOUT` (30 s) unless the
  caller gives `timeout` (`jccs doctor` gives `DOCTOR_HTTP_TIMEOUT`, 3 s, through `available_releases`).
- Environment: the given mapping (or `os.environ` when `None`) without any `GIT_*` variable (`GIT_DIR` or
  `GIT_WORK_TREE` could point git at another repository), plus `GIT_ENVIRONMENT` (`LC_ALL=C`, no optional locks, no
  prompt). Built by `sources/utils/git.py:git_environment`.
- Errors: git missing, timeout, or non-zero exit raise `ProjectEnvironmentError`; the message keeps the first
  `fatal:`/`error:` line of git's stderr.

### 3.2 Changed files

`changed_files(directory, ref, environment)` returns absolute paths:

| `ref`     | Files                                                                                                        |
|-----------|--------------------------------------------------------------------------------------------------------------|
| `:staged` | `git diff --cached --name-only -z --diff-filter=ACMR --ignore-submodules`                                    |
| any other | merge-base diff `<sha>...HEAD`, plus `git diff HEAD` (staged and unstaged), plus untracked files not ignored |

`verify_ref` resolves the ref with `rev-parse --verify --quiet --end-of-options <ref>^{commit}`, so a ref that starts
with `-` is never read as an option. An unknown ref in a shallow clone gets the `fetch-depth: 0` hint.

The engine receives the result as `sources/engine/api.py:CheckOptions.restrict_to`: the whole project stays loaded,
only these files are analysed.

`staged_contents(directory, environment)` (plan 37, HARDEN-11) gives, for `:staged`, the index version of each file
of the same `git diff --cached --name-only -z --diff-filter=ACMR --ignore-submodules` list (`git show :<path>`), by
absolute path. `subcommands/check/handler.py:read_options` passes it as `CheckOptions.contents`, so the engine checks
what the commit holds, not the work tree (`engine.md` §3.1).

### 3.3 Changed lines

`changed_lines(directory, ref, environment)` returns a `ChangedLines` (`root`: the work tree root, `lines`: the
1-based added or changed lines of each path, `new_files`) for `check --changed-lines` (plan 32, TEAM-02). It runs
`git -c core.quotePath=false diff -U0 -M --no-color --no-ext-diff --src-prefix=a/ --dst-prefix=b/
--diff-filter=ACMR --ignore-submodules` with:

| `ref`     | Diff                                                                                                    |
|-----------|---------------------------------------------------------------------------------------------------------|
| `:staged` | `--cached`: the index against HEAD; no untracked file                                                   |
| any other | `verify_ref`, then the work tree against `merge-base <ref> HEAD`, plus untracked files not ignored (new) |

`parse_unified_zero(output)` reads the diff: the `+++` path (prefix removed, quoted names decoded by `_unquote`), the
`+c,d` range of each `@@` header (`HUNK_HEADER`; no `d` means one line, `d = 0` a pure deletion that adds no line),
and the files whose `---` side is `/dev/null` (new). `-M` reports a renamed file under its new path. The paths are
relative to the work tree root; `sources/insights/changed_lines.py:project_changes` maps them to the project
(`insights.md` §6.9).

## 4. ci

`ci/github.py:write_github_files(environment, report, codes)` does nothing outside GitHub Actions
(`GITHUB_ACTIONS=true`). Inside, it appends:

- `step_summary` to `$GITHUB_STEP_SUMMARY`: result, totals table, an `Addons: <name> <version>, ...` line when the
  JSON report has `tool.addons` (`Addons: disabled` when `run.addons` is `disabled`; plan 18 §10.6), a
  `**<name> limits: <status>** (<sev> <n>/<max>, ..., findings/tolerated)` line when `run.limits` is set, findings by
  rule (at most `SUMMARY_RULE_LIMIT` rows).
  Cells and the limits name are escaped by `_cell`.
- `step_outputs` to `$GITHUB_OUTPUT`: `findings`, `counted`, `exit_code`, `exit_reason`, and `limits`
  (`run.limits.status`, or `none` when `run.limits` is null), one line each (`_one_line`).

Input is the JSON report object (`sources/outputs/json/renderer.py:json_document`), not a `CheckReport`, so the
package does not depend on the engine. Write problems are returned as strings; the caller prints them as warnings.

The `github` report format (annotations) is serialisation and lives in `sources/outputs/github/`, not here (plan 01).

### 4.1 Review suggestions (plan 36, POLISH-06)

`review/suggest.py:fix_suggestions(report, changes=...)` takes a report after `--changed-lines`
(`ChangedLinesSummary.changed` and `new_files` hold the changed lines; `changes=None` allows every line). The check
handler passes it the report after `hide_below`, so only the findings `--min-severity` shows get a suggestion (plan
37, HARDEN-17). It calls `fixers/engine.py:collect_fixes` on the shown findings that have a fix, with the safe and
unsafe applicabilities and `FixOptions.changed_lines` built from `changes` (`None` for a new file: every line), so
the fixer is asked only for findings on a changed line and a fix whose edits leave the changed lines or touch another
file is dropped. A fixer that declares a proof gives its fix only when the proof holds on the fix alone (`fixers.md`);
no fix pass and no re-check of the file run. A fix gives a candidate when it edits only its own file
(`Fix.extra_edits` empty), belongs to a shown finding (by fingerprint, once each), and every line its edits touch
(`line_span`) is a changed line (any line of a new file).

`_overlapping` groups the candidates whose line ranges overlap; each group gives one suggestion (HARDEN-17). The edits
of the group are applied together (`fixers/conflicts.py:apply_edits`); when two of them overlap, only the fix of the
lead finding is applied. The lead finding is the most severe, then the first line, then the code: the suggestion
takes its rule, code, severity and fingerprint, its message followed by `(and N more fix(es) on these lines)` for a
group, the descriptions joined by `; `, and `unsafe` when any fix of the group is unsafe. The replacement is the text
of the whole lines of the group after the edits; a group whose text does not change gives none. Its paths are project
paths, as SARIF
`fixes` need them (POLISH-11, `devs/docs/sources/outputs.md` §6.4). `review_suggestions(report, suggestions)` gives
them the folder of the project inside its git work tree (`_work_tree_prefix`), the path a review comment names,
computing them first when `suggestions` is None.

`review/post.py` reads the `review:` report and posts it; it imports nothing from `sources/`, so the Action runs it
by file path with the Python of `actions/setup-python`, and GitLab with `python -m`. Each comment ends with the hidden
`<!-- <marker>:<fingerprint> -->`: a later run updates (`PATCH`, `PUT`) the comments of the fingerprints still there
when their text changed, deletes the others it wrote, and adds the new ones, at most `comment_limit`
(`REVIEW_COMMENT_LIMIT`, 30); the rest is counted in the review body (GitHub) or one note (GitLab). GitHub gets one
review (`event: COMMENT`, `commit_id` of the head, `line`/`start_line` on the `RIGHT` side); GitLab one discussion per
suggestion on its first line with the `diff_refs` of the merge request and a `suggestion:-0+N` block, with
`JCCS_REVIEW_TOKEN` (`PRIVATE-TOKEN`) before `CI_JOB_TOKEN` (`JOB-TOKEN`). A refused post (a fork token) prints the
reason and exits `0`; a missing event or variable exits `2`.

LIMIT:     GitHub and GitLab suggest on lines of the diff only, so a fix that edits a line outside the change is
           never suggested, even when the finding is on a changed line.
LIMIT:     a suggestion is not verified like a `--fix` pass: the rules are not run again on the result, so a suggestion
           MAY leave the finding or raise another one (`review/suggest.py:fix_suggestions`).
LIMIT:     when the edits of one line range overlap, the other fixes of the range are dropped from the suggestion
           (`review/suggest.py:_file_suggestions`).

## 5. update

### 5.1 Data flow

```text
subcommands.update.handler.run_update
  -> utils.build_info.collect_build_info          source: git | pypi | github-release | archive | unknown
  -> update.installers.detect_install             InstallTarget (method, installer, location, problem)
  -> update.state.load_state                      channel, pin, previous install
  -> update.installers.available_releases
       git            -> git.repository.run_git ls-remote --tags origin  -> releases.git_tag_releases
       pypi           -> releases.pypi_releases   (PyPI JSON API)
       github-release, archive -> releases.github_releases (GitHub Releases API)
  -> update.addons.installed_addons               AddonDistribution per `jccs.addons` distribution (metadata only)
  -> releases.select_latest / find_release
  -> handler._target_api                          with addons only: release_notes of the target (errors ignored)
                                                   -> update.addons.target_api: `Addon API:` line, else the major
  -> handler._warn_conflicts                       one stderr warning per addon: Requires-Dist refuses the target, or
                                                   the target API major differs (api_problem); revision_warning once
  -> update.installers.install | restore           returns (PreviousInstall, failed `pipx inject` commands)
  -> handler._addons_kept                          stderr warning per failed command; `addons` of the JSON result
  -> update.state.save_state
```

### 5.2 releases.py

- `parse_release_version` accepts `X.Y.Z` with an optional pre-release (`-beta.1`, `-rc.2`, PEP 440 `b1`, `rc2`,
  `a1`); `Version` orders pre-releases before the final release (`PRERELEASE_RANK`, `FINAL_RANK`).
- `select_latest(releases, beta=...)` is the channel rule: stable excludes pre-releases.
- `http_fetcher(environment, timeout)` returns the production `Fetcher` (`Callable[[str], bytes]`): standard library,
  TLS verification, proxies from the environment, `timeout` (default `HTTP_TIMEOUT`; `jccs doctor` gives
  `DOCTOR_HTTP_TIMEOUT`), `MAX_RESPONSE_SIZE`, `ALLOWED_SCHEMES` only.
  `GITHUB_TOKEN` is sent to the GitHub API host only.
- `service_url` lets `JCCS_PYPI_URL`, `JCCS_GITHUB_API_URL`, `JCCS_GITHUB_RAW_URL` replace the services (mirrors,
  `file://` in tests).
- `release_notes` downloads `CHANGELOG.md` at the release tag and extracts the section with `changelog_section`.

### 5.3 state.py

Per-user state in `$XDG_STATE_HOME/jccs/` (default `~/.local/state/jccs/`, `state_directory`): `update.json`
(`UpdateState`), `backups/` for kept binaries and folders, the notice file `update-notice` and the lock `update.lock`
(§5.6). `load_state` returns defaults on a missing or invalid file; `save_state` writes through a temporary file and
`os.replace`, with `schema_version` = `STATE_VERSION` (2 since 3.8.0, `devs/docs/schemas.md`).

| Key               | Type             | Written by                                                     |
|-------------------|------------------|----------------------------------------------------------------|
| `channel`         | `stable`, `beta` | `jccs update` (an update or a pin with `--channel`)            |
| `pinned`          | version or null  | `jccs update --pin`, cleared by `--pin latest` and a rollback  |
| `previous`        | object or null   | an update or a rollback (`PreviousInstall`)                    |
| `last_check`      | UTC time or null | `record_check`, `remember_latest` (since 3.8.0)                |
| `latest`          | version or null  | `record_check` on success, `remember_latest` (since 3.8.0)     |
| `checked_version` | version or null  | the running version at that check (since 3.8.0)                |
| `last_notice`     | UTC time or null | `output_notice`, when the notice line is printed (since 3.8.0) |

Times use `notice.py:TIME_FORMAT` (`%Y-%m-%dT%H:%M:%SZ`). A version 1 file loads with the four new keys None; a key
that is not a non-empty string loads as None.

### 5.4 installers.py

| Method           | `install`                                                                                                                                                                                                                  | `restore`                      |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------|
| `git`            | `_install_git`: refuse local changes, fetch tags, checkout the tag, `uv sync`                                                                                                                                              | checkout the previous commit   |
| `pypi`           | `_install_pypi`: `pipx install --force`, `uv tool install --force` or the venv's `pip`                                                                                                                                     | reinstall the previous version |
| `github-release` | `_install_release`: download `asset_name`, check its `.sha256`, keep the old binary, `_replace_binary`                                                                                                                     | write the kept binary back     |
| `archive`        | `_install_archive`: download `archive_asset_name`, check its `.sha256`, `_extract_archive` (tar `data` filter, one folder with `bin/jccs` and `python/`), `_swap_folder` (two renames, the old folder moved to `backups/`) | swap the kept folder back      |

- `detect_install` knows pipx and uv by the file each writes in the environment it creates (`PIPX_METADATA_FILE`,
  `UV_TOOL_RECEIPT_FILE`), then by the default folder names (`pipx/venvs`, `uv/tools`): a moved `PIPX_HOME` or
  `UV_TOOL_DIR` was read as `pip` before 3.6.0 (found by the install matrix of plan 29).
- `detect_install` returns `archive` for a build source `archive` whose `sys.prefix` is the `python/` folder of an
  archive with its launcher `bin/jccs` (`archive_root`, plan 33 ARCH-06); the location is the archive folder.
- `detect_install` sets `InstallTarget.problem` for installations JCCS refuses to modify (system Python, a non-binary
  release, an archive without its launcher, unknown origin); `install` and `restore` then raise with `manual_command` as hint.
- The optional `[ui]` extra (`UI_EXTRA`, Textual) is kept by an update (plan 12 §3.4): `ui_extra_installed` tells
  whether `UI_EXTRA_MODULE` (`textual`) can be imported, and `requirement(version, ui_extra)` gives
  `jarbin-c-coding-style[ui]==<version>` when it is, else `jarbin-c-coding-style==<version>`. `_install_pypi` installs
  that requirement with `pipx install --force`, `uv tool install --force` or `pip install` (`pipx install --force`
  drops the extra otherwise); `_sync_dependencies` runs `uv sync --extra ui` on a git checkout;
  `manual_command` quotes the requirement (`pipx install --force 'jarbin-c-coding-style[ui]==<version>'`). Each takes
  an optional `ui_extra` that overrides the detection (tests).
- Commands run through a `CommandRunner` (`run_command` in production, a fake in tests), with `INSTALL_TIMEOUT`.

### 5.5 addons.py

Addons survive an update (plan 18 §8, §11.8), read from distribution metadata only (`importlib.metadata`), never
imported. `installed_addons(distributions=None)` gives one `AddonDistribution` (`name`, `distribution`, `version`,
`constraint`) per entry point of the group `ADDON_ENTRY_POINT_GROUP` (`jccs.addons`) of the running environment
(the pipx venv, the uv tool, the virtual environment). `jccs_constraint` takes the specifiers of the
`jarbin-c-coding-style` entry of `Requires-Dist` (names compared after PEP 503 `normalised`, extras and parentheses
dropped, entries behind an `extra ==` marker skipped). `AddonDistribution.accepts(version)` checks it with
`sources/addons/versions.py:parse_requirement`; an unreadable constraint accepts every version.

| Installer / method | What `install` and `restore` do with the addons                                                             |
|--------------------|-------------------------------------------------------------------------------------------------------------|
| pipx               | `pipx install --force`, then `_reinject`: `reinject_command` per addon; failures are returned, never raised |
| uv tool            | `uv tool install --force --with <addon requirement>... <jccs requirement>`                                  |
| pip venv           | nothing: the addons stay in the environment                                                                 |
| git checkout       | `uv sync --inexact` (`_sync_dependencies(keep_extra=True)`) so that the addons stay in `.venv`              |

`addon_requirement` is `jccs-<name>==<version>` when the addon accepts the new version, else `jccs-<name>` (the
installer picks the newest compatible one). The handler warns before installing for every addon of `incompatible`;
the update goes on (ADD-22: a failed re-inject is reported with its command, the update is kept). The JSON result
gains `addons` (`name`, `distribution`, `version`, `compatible`, `result`: `reinjected`, `reinstalled`, `kept` or
`failed`, `command`) only when an addon is installed.

The API of the target release (plan 18 §8) is read without importing addon code: an installed addon targets the API of
the running JCCS (`sources/addons/manifest.py:supported_api`; `sources/` outside `addons/` never imports `jccs_api`),
else it is already `invalid`. `target_api(version, notes)` takes the first `API_NOTES_LINE` of the notes (`Addon API:
1.2`, `jccs_api 1.2`, optionally a list item; source `API_SOURCE_NOTES`), else the major tied to the JCCS major (ADD-08:
`major - FIRST_API_JCCS_MAJOR + 1`, none below 3.0.0; revision unknown, source `API_SOURCE_VERSION`). `_target_api`
reads the notes of the target `Release` only when an addon is installed and never for a rollback (no `Release`); a fetch
or section error falls back to the version, so the check works offline. `_warn_conflicts` writes one warning per addon
of `invalid_addons` (the Requires-Dist one first, else `api_warning` when `api_problem` gives a reason; the System >
Update confirmation of `jccs ui` lists the same lines through `SystemBackend.update_addon_warnings`), then
`revision_warning` once when
the target states an older revision of the same major; it returns the names of the addons that would be invalid, and
`_addons_kept` sets `compatible` false for them.

### 5.6 notice.py

The update notice of plan 35: a background check at most once a day, its result in the state file, and the notice
file read by the shells.

```text
application.main -> application._after_command -> setup.update_notice.after_command
  -> update.notice.start_check        check_wanted, check_due, check_command, _take_lock, Starter (detached)
       (child) python -I -c ... record_main -> record_check
             -> installers.detect_install, available_releases, releases.select_latest (state channel)
             -> state.save_state       last_check, latest, checked_version
             -> write_notice           update-notice written or removed; _release_lock
  -> update.notice.output_notice      notice line once per NOTICE_LINE_INTERVAL, last_notice saved
subcommands.update.handler.run_update -> remember_latest (--check: latest; update, rollback: None removes the file)
setup.doctor._update_check            -> remember_latest (install.update)
ui.app.JccsApp                        -> known_notice (read only)
```

| Constant                | Value         | Meaning                                                           |
|-------------------------|---------------|-------------------------------------------------------------------|
| `NOTICE_CHECK_INTERVAL` | 24 h          | Age of `last_check` past which a terminal command starts a check  |
| `NOTICE_LINE_INTERVAL`  | 24 h          | Age of `last_notice` past which the notice line prints again      |
| `NOTICE_HTTP_TIMEOUT`   | 5 s           | Time budget of each request of the background check               |
| `LOCK_FILE_NAME`        | `update.lock` | Lock of the state directory, `O_CREAT` and `O_EXCL`               |
| `LOCK_STALE_SECONDS`    | 600 s         | Age past which a lock left by a dead check is taken over          |
| `CI_VARIABLE`           | `CI`          | Set: no check                                                     |

- `notice_text(current, latest)` is the only builder of the text,
  `jccs <latest> is available (you have <current>): run jccs update`; the notice file, the notice line, the UI banner
  and the prompt mark (through the file) all come from it.
- `notice_path(env)` is `state_directory(env) / sources/constants.py:NOTICE_FILE_NAME` (`update-notice`).
- `newer_release(state, current)` is `state.latest` when it parses and is greater than the running version and the
  version is not pinned, else None.
- `check_wanted(env, interactive, enabled, state)`: a terminal without `--ci`, `[update] check` true, `CI` unset,
  `JCCS_NO_UPDATE_CHECK` (`sources/constants.py:NO_UPDATE_CHECK_VARIABLE`) not `1`, no pin. `check_due(state, now)`:
  no `last_check`, an unreadable one, one older than `NOTICE_CHECK_INTERVAL`, or one in the future.
- `check_command()` is `[sys.executable, "-I", "-c", <code>]`, the code putting `INSTALL_ROOT` first on `sys.path` and
  calling `record_main`; None for a compiled binary (`sources/utils/build_info.py:compiled_binary`). No hidden CLI flag
  is involved.
- `start_check` takes the lock in the calling process, then runs the `Starter` (default `_detached`:
  `subprocess.Popen` with stdio on `/dev/null`, `start_new_session=True`, `close_fds=True`); an `OSError` releases the
  lock. The child releases it at the end of `record_check`.
- `record_check(env, fetch, target, now, current)` lists the releases of `detect_install` with `http_fetcher(env,
  NOTICE_HTTP_TIMEOUT)` and keeps `select_latest` of the state channel. On success it sets `latest` and
  `checked_version` and calls `write_notice` (None when pinned); on `JccsError`, `OSError` or `ValueError` only
  `last_check` changes and the notice file stays.
- `write_notice(env, latest, current)` writes the line and a newline through `.update-notice.tmp` and `os.replace`, or
  removes the file when `latest` is None or not newer; write errors are ignored.
- `remember_latest(env, latest)` records an explicit check like `record_check`; `latest` None only removes the notice
  file (after an update or a rollback, `subcommands/update/handler.py`).
- `output_notice(env, now)` returns the text and saves `last_notice` when a newer release is known and the last line is
  older than `NOTICE_LINE_INTERVAL`; None otherwise. `known_notice(env)` returns the text without writing.
- `record_main()` is the entry point of the child: it never prints and catches every exception, releasing the lock.

## 6. shell

### 6.1 Segment

`shell/status.py` reads the status file written by `sources/insights/recorder.py:write_status`
(`devs/docs/sources/insights.md` §4) and computes the prompt segment the same way as the snippets. It is used by
`jccs prompt --status` and by the tests that compare it with the snippets.

- `find_status(start)`: the first `.JCCS/status` from `start` up to `/` (`STATUS_RELATIVE_PATH`).
- `parse_status(line)`: state, counted findings and epoch; fields after the sixth are ignored; an unknown state or an
  empty line gives `None`, so the prompt shows nothing.
- `render_segment(status, symbols, now)`: `passed`, `failed` followed by a space and the counted findings, or
  `error` from the `SymbolSet` of `sources/constants.py:SYMBOL_SETS`; the `stale` suffix is added when the run is
  older than `sources/constants.py:STALE_AFTER_SECONDS` (3600 s).
- `read_segment(start, symbols, now)`: the three steps above; `None` without a readable, valid status file.

| Symbols   | Pass  | Fail mark | Error | Stale |
|-----------|-------|-----------|-------|-------|
| `unicode` | `✔`   | `✘`       | `!`   | `~`   |
| `ascii`   | `+`   | `x`       | `!`   | `~`   |
| `nerd`    | glyph | glyph     | glyph | glyph |

`SymbolSet.update` (a space then `⬆` for unicode, `^` for ascii, U+F062 for nerd) is used by the snippets only (§6.2):
`render_segment`, and so `jccs prompt --status`, never adds the update mark.

The segment is `SEGMENT_LABEL(<mark><stale>)`, e.g. `JCCS(✘ 12)` or `JCCS(✔~)`
(`sources/integrations/shell/status.py:render_segment`, label `sources/constants.py:SEGMENT_LABEL`; the snippets
build the same text).

The `nerd` glyphs are the Nerd Fonts check, times, warning and clock icons; the pass and error glyphs are followed by
a space and `jccs`, like the other sets.

### 6.2 Snippets

`shell/snippets.py:render_snippet(shell, symbols, version)` returns `HEADER` plus the body of `SNIPPETS[shell]`, with
the `@@...@@` placeholders replaced: `@@VERSION@@`, `@@SHELL@@`, `@@SYMBOLS@@`, `@@PASS@@`, `@@FAIL@@`, `@@ERROR@@`,
`@@STALE@@`, `@@UPDATE@@`, `@@NOTICE@@` and `@@STALE_AFTER@@`. Placeholders are plain text replacements, not
`str.format`, because the bodies are full of shell braces. Each symbol text goes through `_checked`, which raises
`ValueError` on a quote, a backslash, a dollar, a backquote or a line feed (`UNSAFE_SYMBOL_CHARACTERS`), since the
texts are written inside quoted shell strings.

Design common to every snippet (plan 14 §5.3 to §5.9):

- The hook runs before every prompt and uses shell builtins only: no subprocess, no `jccs` call. It walks up from
  `$PWD` with `${d%/*}` (bash, zsh) or `string replace` (fish) until it finds a readable `.JCCS/status`.
- It reads the first line with `read`, builds the segment, appends the stale suffix, and exports `JCCS_PROMPT` and
  one of `JCCS_PROMPT_PASS`, `JCCS_PROMPT_FAIL`, `JCCS_PROMPT_ERROR`, after unsetting all four. Outside a project
  every variable is unset.
- After the stale suffix, the hook appends the update mark (`@@UPDATE@@`) when
  `${XDG_STATE_HOME:-$HOME/.local/state}/jccs/update-notice` (`@@NOTICE@@`) is readable: `[[ -r ... ]]` in bash and
  zsh, `test -r` in fish (plan 35, NOTICE-06). The exported variables carry it.
- Sourcing a snippet twice installs the hook and the prompt change once: each change is guarded by a test on the
  current `PROMPT_COMMAND`, `PS1`, `PROMPT` or function.

| Shell  | Constant       | Hook installed by the snippet                     |
|--------|----------------|---------------------------------------------------|
| `bash` | `BASH_SNIPPET` | `_jccs_prompt` prepended to `PROMPT_COMMAND`      |
| `zsh`  | `ZSH_SNIPPET`  | `ZSH_HOOK`, `add-zsh-hook precmd _jccs_prompt`    |
| `p10k` | `P10K_SNIPPET` | `ZSH_HOOK`, `prompt_jccs`, `instant_prompt_jccs`  |
| `fish` | `FISH_SNIPPET` | `function _jccs_prompt --on-event fish_prompt`    |

- bash: the hook saves `$?` in `last` first and returns it on every path, so the rest of the prompt still sees the
  exit status of the user's last command. The time comes from `printf -v now '%(%s)T' -1`.
  `${JCCS_PROMPT:+[$JCCS_PROMPT] }` is prepended to `PS1`.
- zsh: the hook runs under `emulate -L zsh` and also stores the segment in `psvar[9]`; `%(9V.[%9v] .)` is prepended
  to `PROMPT` unless a `p10k` function exists. The time comes from `EPOCHSECONDS` (`zmodload -F zsh/datetime`).
- p10k: `prompt_jccs` calls the hook, then `p10k segment -f <colour> -t "$JCCS_PROMPT"` (2 green for pass, 1 red for
  fail, 3 yellow for error). `instant_prompt_jccs` calls `prompt_jccs`, so the segment also shows in the instant
  prompt. The user adds `jccs` to `POWERLEVEL9K_LEFT_PROMPT_ELEMENTS` or `POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS`.
- fish: the handler runs on the `fish_prompt` event, before the prompt functions. The age comes from
  `path mtime --relative` of the status file, not from its epoch field. `fish_right_prompt` is defined only when
  none exists.

The bash and zsh hooks compare the epoch field of the line with the clock; the fish hook uses the age of the file,
which is the same value because the file is replaced at the end of each run.

## 7. notify

Desktop notifications of `jccs watch --notify` (plan 14 §3). `build_session` selects the backend once;
`sources/watch/session.py:WatchSession._notify` decides and sends after each run.

### 7.1 Backend

`select_backend(env, which)` returns `(backend, reason)`:

1. No session bus: `DBUS_SESSION_BUS_ADDRESS` empty and `$XDG_RUNTIME_DIR/bus` absent gives
   `(None, "no D-Bus session bus")`.
2. `notify-send` on `PATH`, else `gdbus`, through `shutil.which`.
3. Neither: `(None, "neither notify-send nor gdbus found")`.

Without a backend the handler prints `jccs: warning: --notify: <reason>; notifications disabled` and the session has
no `Notifier`.

### 7.2 Command lines

`notification_command(backend, title, body, critical)` builds an argument list:

| Backend       | Arguments                                                                                                |
|---------------|----------------------------------------------------------------------------------------------------------|
| `notify-send` | `--app-name=jccs`, `--urgency=normal or critical`, `--expire-time=5000`, `--`, title, body               |
| `gdbus`       | `call --session`, `org.freedesktop.Notifications.Notify`, GVariant strings, `{'urgency': <byte 1 or 2>}` |

`gvariant_string` quotes a text for `gdbus` (`\` and `'` escaped). The expiry is `NOTIFY_EXPIRE_MS`.

### 7.3 Trigger

`should_notify(mode, first, before, after, was_error, is_error)` compares the counted fingerprint sets of the
previous successful run (`before`) and of this run (`after`, `None` for an error run):

| `mode`   | Notifies                                                                                  |
|----------|-------------------------------------------------------------------------------------------|
| `always` | Every run                                                                                 |
| `new`    | Not the first run; `after` has fingerprints not in `before`                               |
| `change` | Not the first run; entering the error state, leaving it, or fingerprints added or removed |

The texts are built by `WatchSession._notify`: title `JCCS: <root name>`, body `<n> new, <m> fixed - <c> findings
(PASSED|FAILED)`, `Clean - PASSED` or `Error - <first line>`; critical when the previous successful run passed and
this one fails.

### 7.4 Notifier

`Notifier.send(title, body, critical)` returns the warnings to print and never raises:

- Rate limit: a call within `NOTIFY_MIN_GAP` (2 s, monotonic clock) of the last sent one is dropped.
- The command runs with stdin and stdout `DEVNULL`, stderr captured, timeout `NOTIFY_TIMEOUT` (2 s).
- A non-zero exit, a timeout or an `OSError` gives `notification failed: <first stderr line>`; after
  `NOTIFY_MAX_FAILURES` (3) failures in a row, `enabled` turns false and a second warning says so. A success resets
  the count.

## 8. Extension points

| Change                   | Where                                                                                |
|--------------------------|--------------------------------------------------------------------------------------|
| Another git query        | A function in `git/repository.py` built on `run_git`                                 |
| Another CI provider      | A module in `ci/` with the same shape as `github.py`, called from `check/handler.py` |
| Another release source   | A `<source>_releases` function in `update/releases.py`, a method in `installers.py`  |
| Editor integration (LSP) | `editors/` (plan 10 §9, v2)                                                          |
| Another shell or theme   | A `PromptShell` member, a body in `shell/snippets.py:SNIPPETS`, a case in the tests  |
| Another symbol set       | A `PromptSymbols` member and a `SymbolSet` in `sources/constants.py:SYMBOL_SETS`     |
| Another notify backend   | A `BACKEND_*` name, a case in `select_backend` and `notification_command`            |

## 9. Invariants and limits

INVARIANT: no `GIT_*` variable of the caller reaches git (`sources/utils/git.py:git_environment`; tested by
`JT_APPLICATION_JCCS_Integrations`).
INVARIANT: a ref given to `--changed-only` or `--changed-lines` cannot become a git option (`verify_ref`,
           `--end-of-options`).
INVARIANT: a release binary is replaced only when its SHA-256 matches the release's `.sha256` file
(`installers.py:_install_release`; tested by `JT_APPLICATION_JCCS_Update`).
INVARIANT: an update of an installation with the `[ui]` extra installs the new version with the extra
(`JT_APPLICATION_JCCS_Update:JT_update_keeps_ui_extra`).
INVARIANT: an update never imports addon code and never undoes itself after a failed `pipx inject`
           (`JT_APPLICATION_JCCS_Update:JT_update_keeps_addons`).
INVARIANT: an update warns before installing about every addon the target API or Requires-Dist makes invalid, and
           reads release notes only when an addon is installed
           (`JT_APPLICATION_JCCS_Update:JT_update_warns_api_change`).
LIMIT:     the `Addon API:` line is a convention of the CHANGELOG section of a release; without it, a revision change is
           not seen (only the major, from the version).
LIMIT:     the API version of the target release is not read: a conflict comes from `Requires-Dist` only.
LIMIT:     `ui_extra_installed` checks only that `textual` is importable, not its version; a `textual` installed
outside the extra also keeps it.
INVARIANT: no command waits for the update check: `start_check` starts a detached process and returns
(`JT_APPLICATION_JCCS_UpdateNotice:JT_notice_start_check_rules`).
INVARIANT: a failed background check changes only `last_check` and keeps the notice file
(`JT_APPLICATION_JCCS_UpdateNotice:JT_notice_record_check`).
INVARIANT: a pinned version, `CI`, `--ci`, `JCCS_NO_UPDATE_CHECK=1` and `[update] check = false` never start a check
(`notice.py:check_wanted`, `JT_notice_start_check_rules`).
LIMIT:     a compiled binary has no background check (`check_command` returns None); `jccs update --check` still
records.
LIMIT:     the notice comes up to `NOTICE_CHECK_INTERVAL` after a release, and a shell opened before the check ended
shows it only in the next terminal.
LIMIT:     `known_notice` and the notice line read `latest` of the state file, not the notice file: after a rollback,
they announce the newer release again while the notice file stays absent until the next background check.
INVARIANT: nothing in this package writes outside the project, the JCCS installation, the state directory or the
GitHub files named by the environment.
INVARIANT: the prompt snippets start no process: no command substitution, no backquote, no `date`, `cat`, `stat`
or `jccs` call (`JT_APPLICATION_JCCS_Prompt:JT_prompt_snippets_builtins_only`).
INVARIANT: in the real shells, the snippets show the segment of `shell/status.py:render_segment`, keep `$?` in bash
and install the hook and the prompt prefix once (`JT_prompt_snippets_in_shells`, `JT_prompt_snippet_p10k`).
INVARIANT: 1000 hook runs take under 1 s in bash and zsh (`JT_prompt_snippet_budget`); measured, one hook costs
about 0.05 to 0.15 ms (1000 runs: bash 0.10 s, zsh 0.05 s, fish 0.15 s).
LIMIT:     the shell tests are skipped for a shell that is not installed.
LIMIT:     read-only git queries also run outside this package (`sources/engine/scanner.py`,
`sources/subcommands/check/fixing.py:dirty_files`, `sources/utils/build_info.py:_git`), through the same
`sources/utils/git.py:git_run`.
LIMIT:     `git/repository.py`, `update/releases.py`, `update/installers.py`, `shell/status.py` and `shell/snippets.py`
import `sources/constants.py`, outside the `utils`/`errors` dependencies allowed by plan 01.
LIMIT:     `ci/` only knows GitHub Actions; GitLab and Jenkins rely on report formats (plan 10 §6).
LIMIT:     the update of a git checkout uses the `origin` remote and `v*` tags; a checkout without them has no release.
LIMIT:     there is no starship snippet: a starship `custom` module spawns a shell for each prompt (plan 14 §5.8).
LIMIT:     a symbol text with a quote, backslash, dollar, backquote or line feed cannot be used (`_checked`).
INVARIANT: a notification never stops `jccs watch`: `Notifier.send` catches the timeout and `OSError`
(`JT_APPLICATION_JCCS_Watch:JT_watch_notifications`).
LIMIT:     a notification dropped by the rate limit is not logged, and the backend is not checked again after start.
TODO:      no editor plugin: `--stdin` and the stable text format are the only editor support (plan 10 §9).
