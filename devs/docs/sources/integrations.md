# integrations

Code:    sources/integrations/
Plans:   devs/plans/01-core-architecture.md, devs/plans/10-integrations.md,
         devs/plans/12-distribution-and-maintenance.md
Checked: 2026-12-03

Adapters to the world outside the project: the git executable, the CI environment, and the release services used by
`jccs update`.

## 1. Responsibility

`sources/integrations/` talks to external programs, files and services, and turns them into plain Python values or
`ProjectEnvironmentError` (exit `4`).

- It MUST NOT depend on `engine` (plan 01). Today it imports only `sources/errors/exceptions.py`,
  `sources/utils/git.py` (git runner), `sources/constants.py` (program name and version for the HTTP user agent)
  and its own modules.
- It never reads `os.environ` implicitly when an environment mapping is passed: callers pass
  `sources/services.py:Services.env`.
- Network access exists only in `update/` and is reached only from `jccs update` (plan 01: network confined to this
  command).
- Every external process runs with an argument list (never a shell) and a timeout.

| Sub-package | Used by                                                                                           |
|-------------|---------------------------------------------------------------------------------------------------|
| `git/`      | `check --changed-only` (`subcommands/check/handler.py:read_options`), `update` on a git checkout  |
| `ci/`       | `check --ci` under GitHub Actions (`subcommands/check/handler.py:_github_files`, `read_settings`) |
| `update/`   | `jccs update` (`subcommands/update/handler.py`)                                                   |
| `editors/`  | Nothing: empty package reserved for editor integrations (plan 10 §9)                              |

## 2. Files

| File                   | Holds                                                                           |
|------------------------|---------------------------------------------------------------------------------|
| `git/repository.py`    | `run_git`, `repository_root`, `verify_ref`, `changed_files`, `STAGED_REF`       |
| `ci/github.py`         | `in_github_actions`, `step_summary`, `step_outputs`, `write_github_files`       |
| `update/releases.py`   | `Version`, `Release`, version parsing, release sources, `http_fetcher`, notes   |
| `update/state.py`      | `UpdateState`, `PreviousInstall`, `state_directory`, `load_state`, `save_state` |
| `update/installers.py` | `InstallTarget`, `detect_install`, `available_releases`, `install`, `restore`   |
| `editors/__init__.py`  | Empty                                                                           |

## 3. git

### 3.1 run_git

`git/repository.py:run_git(directory, *arguments, environment)` is the entry point to git in this package. It runs
`sources/utils/git.py:git_run`, the single call site of git for all of JCCS:

- `git -C <directory> <arguments>` as an argument list, timeout `GIT_TIMEOUT` (30 s).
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

## 4. ci

`ci/github.py:write_github_files(environment, report, codes)` does nothing outside GitHub Actions
(`GITHUB_ACTIONS=true`). Inside, it appends:

- `step_summary` to `$GITHUB_STEP_SUMMARY`: result, totals table, findings by rule (at most `SUMMARY_RULE_LIMIT`
  rows). Cells are escaped by `_cell`.
- `step_outputs` to `$GITHUB_OUTPUT`: `findings`, `counted`, `exit_code`, `exit_reason`, one line each (`_one_line`).

Input is the JSON report object (`sources/outputs/json/renderer.py:json_document`), not a `CheckReport`, so the
package does not depend on the engine. Write problems are returned as strings; the caller prints them as warnings.

The `github` report format (annotations) is serialisation and lives in `sources/outputs/github/`, not here (plan 01).

## 5. update

### 5.1 Data flow

```text
subcommands.update.handler.run_update
  -> utils.build_info.collect_build_info          source: git | pypi | github-release | unknown
  -> update.installers.detect_install             InstallTarget (method, installer, location, problem)
  -> update.state.load_state                      channel, pin, previous install
  -> update.installers.available_releases
       git            -> git.repository.run_git ls-remote --tags origin  -> releases.git_tag_releases
       pypi           -> releases.pypi_releases   (PyPI JSON API)
       github-release -> releases.github_releases (GitHub Releases API)
  -> releases.select_latest / find_release
  -> update.installers.install | restore           returns PreviousInstall
  -> update.state.save_state
```

### 5.2 releases.py

- `parse_release_version` accepts `X.Y.Z` with an optional pre-release (`-beta.1`, `-rc.2`, PEP 440 `b1`, `rc2`,
  `a1`); `Version` orders pre-releases before the final release (`PRERELEASE_RANK`, `FINAL_RANK`).
- `select_latest(releases, beta=...)` is the channel rule: stable excludes pre-releases.
- `http_fetcher(environment)` returns the production `Fetcher` (`Callable[[str], bytes]`): standard library,
  TLS verification, proxies from the environment, `HTTP_TIMEOUT`, `MAX_RESPONSE_SIZE`, `ALLOWED_SCHEMES` only.
  `GITHUB_TOKEN` is sent to the GitHub API host only.
- `service_url` lets `JCCS_PYPI_URL`, `JCCS_GITHUB_API_URL`, `JCCS_GITHUB_RAW_URL` replace the services (mirrors,
  `file://` in tests).
- `release_notes` downloads `CHANGELOG.md` at the release tag and extracts the section with `changelog_section`.

### 5.3 state.py

Per-user state in `$XDG_STATE_HOME/jccs/` (default `~/.local/state/jccs/`, `state_directory`): `update.json`
(`UpdateState`: channel, pin, previous install) and `backups/` for kept binaries. `load_state` returns defaults on a
missing or invalid file; `save_state` writes through a temporary file and `os.replace`.

### 5.4 installers.py

| Method           | `install`                                                                                              | `restore`                      |
|------------------|--------------------------------------------------------------------------------------------------------|--------------------------------|
| `git`            | `_install_git`: refuse local changes, fetch tags, checkout the tag, `uv sync`                          | checkout the previous commit   |
| `pypi`           | `_install_pypi`: `pipx install --force`, `uv tool install --force` or the venv's `pip`                 | reinstall the previous version |
| `github-release` | `_install_release`: download `asset_name`, check its `.sha256`, keep the old binary, `_replace_binary` | write the kept binary back     |

- `detect_install` sets `InstallTarget.problem` for installations JCCS refuses to modify (system Python, a non-binary
  release, unknown origin); `install` and `restore` then raise with `manual_command` as hint.
- Commands run through a `CommandRunner` (`run_command` in production, a fake in tests), with `INSTALL_TIMEOUT`.

## 6. Extension points

| Change                   | Where                                                                                |
|--------------------------|--------------------------------------------------------------------------------------|
| Another git query        | A function in `git/repository.py` built on `run_git`                                 |
| Another CI provider      | A module in `ci/` with the same shape as `github.py`, called from `check/handler.py` |
| Another release source   | A `<source>_releases` function in `update/releases.py`, a method in `installers.py`  |
| Editor integration (LSP) | `editors/` (plan 10 §9, v2)                                                          |

## 7. Invariants and limits

INVARIANT: no `GIT_*` variable of the caller reaches git (`sources/utils/git.py:git_environment`; tested by
`JT_APPLICATION_JCCS_Integrations`).
INVARIANT: a ref given to `--changed-only` cannot become a git option (`verify_ref`, `--end-of-options`).
INVARIANT: a release binary is replaced only when its SHA-256 matches the release's `.sha256` file
(`installers.py:_install_release`; tested by `JT_APPLICATION_JCCS_Update`).
INVARIANT: nothing in this package writes outside the project, the JCCS installation, the state directory or the
GitHub files named by the environment.
LIMIT:     read-only git queries also run outside this package (`sources/engine/scanner.py`,
`sources/subcommands/check/fixing.py:dirty_files`, `sources/utils/build_info.py:_git`), through the same
`sources/utils/git.py:git_run`.
LIMIT:     `update/releases.py` imports `sources/constants.py`, outside the `utils`/`errors` dependencies allowed by
plan 01.
LIMIT:     `ci/` only knows GitHub Actions; GitLab and Jenkins rely on report formats (plan 10 §6).
LIMIT:     the update of a git checkout uses the `origin` remote and `v*` tags; a checkout without them has no release.
TODO:      `editors/` is empty: `--stdin` and the stable text format are the only editor support (plan 10 §9).
