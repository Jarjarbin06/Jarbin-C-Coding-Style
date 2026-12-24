# Repository root files

Code:    .gitignore, .pre-commit-hooks.yaml, .python-version, action.yml, CHANGELOG.md, Makefile, pyproject.toml,
         VERSION, STATUS, BADGES, DEPENDS, resources/, .github/workflows/, addons/
Plans:   devs/plans/10-integrations.md, devs/plans/12-distribution-and-maintenance.md, devs/plans/17-terminal-ui.md,
         devs/plans/19-public-api.md, devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md,
         devs/plans/34-format-and-lsp.md, devs/plans/37-hardening.md
Checked: 2026-12-24

The files at the root of the repository that are not code: project metadata, build and install entry points,
integration definitions and version records.

## 1. Overview

| File                     | Role                                                                                                                                   | Read by                                        |
|--------------------------|----------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------|
| `pyproject.toml`         | Project metadata, Python version, pinned dependencies                                                                                  | `uv`, packaging tools                          |
| `.python-version`        | Python version of the development environment                                                                                          | `uv`, `pyenv`                                  |
| `Makefile`               | Install, update, test and clean targets                                                                                                | Maintainers, users of a checkout               |
| `VERSION`                | Released version, as a tag name                                                                                                        | Profile README (section 6)                     |
| `CHANGELOG.md`           | Release notes, one section per version                                                                                                 | `jccs update --notes`                          |
| `.gitignore`             | Files git never tracks                                                                                                                 | git, `sources/engine/scanner.py` (through git) |
| `.pre-commit-hooks.yaml` | Hooks offered to projects using pre-commit                                                                                             | pre-commit, in other repositories              |
| `action.yml`             | Composite GitHub Action offered to other repositories                                                                                  | GitHub Actions, in other repositories          |
| `addons/`                | Official addons, each its own distribution (§10)                                                                                       | `make tests-addons`, JCCS tests (fixtures)     |
| `STATUS`                 | Status badge of the project (`stable`), one shields.io image                                                                           | Profile README (section 6)                     |
| `BADGES`                 | shields.io badges of the project (project, language, type, domain, quality) on one line                                                | Profile README (section 6)                     |
| `DEPENDS`                | Toolkit packages JCCS uses, one `jarbin-toolkit:<Name>` per line; the test-only ones after `# tests`                                   | Profile README (section 6)                     |
| `resources/`             | `epitech_c_coding_style.pdf` (Epitech C Coding Style v8, source of the `epitech` rules); the logo, `jccs_logo.svg` and `jccs_logo.png` | Maintainers (plans 03 and 22); not packaged    |

`.github/workflows/codeql.yml` (CodeQL analysis of this repository) is not part of JCCS and is not documented here.
`.github/workflows/notify-profile.yml` (`Notify profile`) runs on a push to the default branch that changes `VERSION`,
`STATUS`, `BADGES` or `DEPENDS`: it calls the reusable workflow `notify-profile.yml` of the `Jarjarbin06/Jarjarbin06`
repository with the `PROFILE_DISPATCH_TOKEN` secret, so that the profile README of the owner reads those files again.
Four workflows run on every pull request to `main` and on each push to it, in parallel, one test command each (the
quality gates one job each), so that one run can be cancelled without the others; Python 3.12 comes through `uv`. A
failing or erroring test fails the job, and a new push cancels the previous run of the same workflow.

| Workflow                                     | Name                   | Job                         | Runs                                                     |
|----------------------------------------------|------------------------|-----------------------------|----------------------------------------------------------|
| `.github/workflows/tests.yml`                | `Tests`                | `make tests`                | `make tests`, with zsh and fish for the completion tests |
| `.github/workflows/tests-addons.yml`         | `Addon tests`          | `make tests-addons`         | `make tests-addons`                                      |
| `.github/workflows/tests-doctor-install.yml` | `Doctor install tests` | `make tests-doctor-install` | `uv tool install pipx`, then `make tests-doctor-install` |
| `.github/workflows/quality.yml`              | `Quality gates`        | `benchmark workloads`       | `scripts/bench.py --tolerance $CI_TIME_TOLERANCE` (20)   |
|                                              |                        | `fixer fuzzer`              | `make fuzz`                                              |
|                                              |                        | `real-world corpus`         | `scripts/corpus.py --tolerance $CI_TIME_TOLERANCE` (20)  |

The baselines of the benchmark and the corpus hold the timings of the maintainer's machine: on a runner, the quality
gates compare the results exactly (digests, crashes, parse errors, failing variants) and accept any time up to 20
times the baseline. The real time budgets stay those of `make bench` and `make corpus`, run by hand before a release.
Each quality job installs the official addons (`make install-addons`) so that their workloads and projects run.

No test job is a required check of `main` (ruleset `Main protection`), so a cancelled run does not block a merge.

## 2. pyproject.toml

| Key                                | Value                                                     | Kept in sync with                                        |
|------------------------------------|-----------------------------------------------------------|----------------------------------------------------------|
| `project.name`                     | `jarbin-c-coding-style`                                   | `sources/constants.py:DISTRIBUTION_NAME`                 |
| `project.version`                  | `3.8.0`                                                   | `sources/constants.py:PROGRAM_VERSION`, `VERSION`        |
| `project.authors`                  | name and email                                            | `sources/constants.py:PROGRAM_AUTHOR`, `PROGRAM_CONTACT` |
| `project.requires-python`          | `>=3.12`                                                  | `sources/constants.py:MINIMUM_PYTHON`, `.python-version` |
| `project.license`                  | `GPL-3.0-or-later`                                        | `sources/constants.py:PROGRAM_LICENSE`, `LICENSE`        |
| `project.dependencies`             | jarbin toolkit packages, exact pins                       | `sources/constants.py:RUNTIME_DEPENDENCIES`              |
| `project.optional-dependencies.ui` | `textual==8.2.8` (the `[ui]` extra of `jccs ui`)          | `sources/constants.py:UI_DEPENDENCIES`                   |
| `dependency-groups.dev`            | `jarbin-toolkit-jartest`, `textual`, exact pins           | -                                                        |
| `project.scripts`                  | `jccs = "sources.application:run"`                        | `bin/jccs` (checkout launcher)                           |
| `build-system`                     | `hatchling`                                               | -                                                        |
| `tool.hatch.build`                 | `sources/` and `jccs_api/` (plus root files in the sdist) | -                                                        |
| `tool.uv.package`                  | `true`                                                    | -                                                        |

- Dependencies are pinned exactly (`==`). `jccs info --check-env` fails (exit `4`) when an installed version differs
  (`sources/setup/info.py:environment_checks`); it checks `RUNTIME_DEPENDENCIES` only, not the `[ui]` extra.
- The `[ui]` extra holds Textual, needed by `jccs ui` only: `pipx install 'jarbin-c-coding-style[ui]'` installs it,
  and `jccs update` keeps it (`sources/integrations/update/installers.py:requirement`,
  `devs/docs/sources/integrations.md` §5.4). Without it, every other command works and `jccs ui` exits `4`
  (`UiUnavailableError`, hint: the install command).
- `textual` is also in `dependency-groups.dev`, so `uv sync` of a checkout (`make install`, `make update`) installs
  it and the `UI` JarTest group runs.
- `tool.uv.package = true` (plan 19, API-08): `uv sync` installs the dependencies and JCCS itself, editable, into
  `.venv/`, so that `import jccs_api` works from the checkout and an addon checkout can depend on a JCCS checkout.
  `bin/jccs` still runs the checkout (`devs/docs/bin.md`).
- `uv build` builds the wheel and sdist published on PyPI as `jarbin-c-coding-style` (installed with
  `pipx install jarbin-c-coding-style`). The wheel holds the `sources` and `jccs_api` packages (API-02,
  `devs/docs/jccs_api.md` §5), `sources` with its data files (rule `.ini` files, `report.schema.json`, `verbs.txt`)
  and `sources/build_info.json` when `scripts/write_build_info.py` wrote it before the build (`devs/docs/scripts.md`).
- JarTest is a development dependency only: `jccs test` treats its absence as "JarTest suite unavailable"
  (`sources/subcommands/test/runner.py:jartest_cases`).

## 3. .python-version

One line, `3.12`. `uv venv` and `uv sync` create `.venv/` with this interpreter. It MUST stay compatible with
`project.requires-python`.

## 4. Makefile

`SHELL` is `/bin/bash`; the default goal is `install`.

| Target                 | Runs                                                                                                                                                         |
|------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `install`              | Installs `uv` with `pip --user` when missing, `uv venv`, `uv sync`, `install-addons`, then `install-bin`                                                     |
| `update`               | `uv sync`, then `install-addons` (dependencies only; not `jccs update`)                                                                                      |
| `install-addons`       | `uv pip install --no-deps --editable` of every `INSTALL_ADDON_DIRS` folder into `.venv` (after `uv sync`, which removes them)                                |
| `uninstall`            | `bin/jccs init --remove-update-notice` unless `KEEP_UPDATE_NOTICE` (plan 35), `uninstall-bin`, removes `.venv/`                                              |
| `reinstall`            | `uninstall KEEP_UPDATE_NOTICE=1` (the update notice block and choice are kept), then `install`                                                               |
| `install-bin`          | Installs the `jccs` launcher in `PREFIX` (`devs/docs/bin.md` §3)                                                                                             |
| `uninstall-bin`        | Removes the launcher from `PREFIX`                                                                                                                           |
| `tests`                | `uv run python -m tests` (`devs/docs/tests.md`)                                                                                                              |
| `tests-addons`         | The suite of each `ADDON_DIRS` folder in its own process; fails when one suite fails (§10)                                                                   |
| `tests-doctor-install` | Warms the uv cache online, then `jccs doctor` on each install method, offline (`devs/docs/tests.md` §5.12); not run by `tests`, run by its own workflow      |
| `bench`                | `uv run python scripts/bench.py`: the benchmark workloads against `tests/bench/baseline.json` (`devs/docs/scripts.md` §7)                                    |
| `bench-update`         | `scripts/bench.py --update`: writes the baseline                                                                                                             |
| `fuzz`                 | `scripts/fuzz_fixers.py --seed $(SEED) --variants $(VARIANTS) --save`, then the same with `--format` (`devs/docs/scripts.md` §8); fails on a failing variant |
| `corpus`               | `scripts/corpus.py` (`devs/docs/scripts.md` §10): pinned corpus of `tests/corpus/projects.toml`; fails on a crash, a new parse error, a slow project         |
| `corpus-update`        | `scripts/corpus.py --update`: writes `tests/corpus/baseline.json`                                                                                            |
| `field`                | `scripts/field.py` (`devs/docs/scripts.md` §11): fixes the corpus projects; fails on a broken build, a fix off the changed lines, a memory peak              |
| `release-prepare`      | `scripts/release.py prepare $(RELEASE)` (`devs/docs/scripts.md` §12): version in its three places and the CHANGELOG heading; exit `2` without `RELEASE`      |
| `release-check`        | `scripts/release.py check $(RELEASE)`: the three version places agree (and hold `RELEASE` when given)                                                        |
| `archive`              | `scripts/build_archive.py --python $(ARCHIVE_PYTHON) --out dist --test`: the portable archive of plan 33, tested (`devs/docs/scripts.md` §9)                 |
| `docs`                 | `uv run python scripts/generate_docs.py` (`devs/docs/scripts.md` §4)                                                                                         |
| `clean`                | Removes `__pycache__/`, `*.egg-info`, `*.xml`, `trace`, `htmlcov`, `.pytest_cache`, `.coverage`                                                              |

| Variable             | Default                                              | Use                                  |
|----------------------|------------------------------------------------------|--------------------------------------|
| `UV`                 | `uv`                                                 | Package manager command              |
| `VENV`               | `.venv`                                              | Virtual environment directory        |
| `PYTHON`             | `python3.12`                                         | Only to install `uv` with `pip`      |
| `PREFIX`             | `~/.local/bin`, or `/usr/local/bin` when run as root | Launcher directory                   |
| `SCRIPT_NAME`        | `Jarbin-C-Coding-Style`                              | Name shown in the target messages    |
| `ADDON_DIRS`         | `addons/jccs-*/` folders with a `pyproject.toml`     | Suites run by `tests-addons`         |
| `INSTALL_ADDON_DIRS` | `ADDON_DIRS` without `addons/jccs-sample`            | Addons installed by `install-addons` |
| `SEED`               | `1`                                                  | First seed of `make fuzz`            |
| `VARIANTS`           | `5`                                                  | Variants per example of `make fuzz`  |
| `ARCHIVE_PYTHON`     | `3.15`                                               | CPython embedded by `make archive`   |
| `RELEASE`, `DATE`    | empty                                                | Version and date of `release-*`      |

Every target prints a coloured start and end line (`YELLOW`, `GREEN`). All targets are `.PHONY`.

## 5. CHANGELOG.md

`jccs update --notes` downloads `CHANGELOG.md` at the tag of the target release and prints the section of that
version (`sources/integrations/update/releases.py:release_notes`, `changelog_section`). A section starts at a level-2
heading naming the version and ends at the next level-2 heading:

```markdown
## [2.1.0] - 2026-12-20

- ...

## 2.0.0

- ...
```

Accepted headings: `## 2.1.0`, `## v2.1.0`, `## [2.1.0]`, each optionally followed by text (a date). The file MUST
contain the section of a version before that version is tagged.

Since 3.0.0, the section of a release MAY state the addon API it provides on its own line,
`Addon API: <major>.<revision>` (a list item is accepted, `- Addon API: 1.2`). `jccs update` reads it before
installing that release when addons are installed (`sources/integrations/update/addons.py:target_api`, plan 18 §8);
without it, the API major follows the JCCS major and the revision is unknown. Write it in every release that changes
`jccs_api.API_REVISION`.

## 6. VERSION and profile files

`VERSION` holds one line, the version as a tag name (`v3.8.0`). `STATUS`, `BADGES` and `DEPENDS` describe the project
for the profile README of the owner (`Jarjarbin06/Jarjarbin06`), which reads the four files on the default branch;
the `Notify profile` workflow (section 1) asks it to sync when one of them changes. No code, script or test of JCCS
reads them.

## 7. .gitignore

| Section       | Entries                                                                                                                               |
|---------------|---------------------------------------------------------------------------------------------------------------------------------------|
| Folders       | `perso/`, `dist/`, `dist_done/`, `htmlcov/`, `__pycache__/`, `.idea/`, `.obsidian/`, `.run/`, `.venv/`, `.claude/`, `.tmp/`, `.JCCS/` |
| Files         | `devs/RELEASING.md`, `trace`, `*.jar-log`, `*.json`, `*.egg-info`, `coverage.xml`, `.coverage`, `uv.lock`, `.directory`               |
| Force include | `!sources/**/*.json`, `!tests/**/*.json`                                                                                              |
| Dotfiles      | `.bash_profile`, `.bashrc`, `.gitconfig`, `.gitmodules`, `.profile`, `.ripgreprc`, `.vscode`, `.zprofile`, `.zshrc`                   |

- `*.json` ignores every JSON file (reports, logs, journals written while testing), and the force-include section
  re-allows every JSON file under `sources/` and `tests/` (the report schema, the build record of a release, the API
  surface, the benchmark baseline, the saved fuzz cases). A `!` line makes git see the file again; it does not add
  it.
- `.JCCS/` ignores the JCCS state of this repository when `jccs check` runs on it.
- `devs/RELEASING.md` is the maintainer's private release checklist (GitHub and PyPI); it is never committed.
- When JCCS analyses a project inside a git work tree, it lists files with `git ls-files --exclude-standard`, so the
  `.gitignore` files of that project decide which files are checked (`sources/engine/scanner.py:discover_files`).

## 8. .pre-commit-hooks.yaml

Hook definitions used by other repositories through their `.pre-commit-config.yaml` (plan 10 §7). User guide:
`docs/integrations/git-hooks.md`.

| Hook          | Entry                                      | Stage  | Effect                                              |
|---------------|--------------------------------------------|--------|-----------------------------------------------------|
| `jccs-check`  | `jccs check --ci --no-log`                 | commit | Checks the staged `.c` and `.h` files               |
| `jccs-format` | `jccs format --check`                      | commit | Fails when `jccs format` would change a staged file |
| `jccs-fix`    | `jccs check --fix --no-backup --no-log -s` | manual | Applies the safe fixes to the same files            |

- `language: system`: pre-commit installs nothing and runs the `jccs` found on the `PATH`.
- `pass_filenames: true` with `types_or: [c, header]`: the staged C files become positional paths of `jccs check`;
  the whole project stays loaded, findings are reported for those files only.
- `require_serial: true`: one `jccs` process per hook run, so cross-file rules see all files at once.
- `jccs-fix` is on the `manual` stage: a hook that rewrites files is never run by a plain `git commit`.
- `jccs-format` (3.10.0, plan 34 EDIT-05) writes nothing: it runs at commit time, with the same `types_or`,
  `pass_filenames` and `require_serial` as `jccs-check` (`JT_APPLICATION_JCCS_Format:JT_format_pre_commit_hook`).

## 9. action.yml

Composite GitHub Action used by other repositories with `uses: Jarjarbin06/Jarbin-C-Coding-Style@<tag>` (plan 10 §5).
User guide: `docs/integrations/ci-github.md`.

| Step                          | Does                                                                                                                                                                                                               |
|-------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Set up Python                 | `actions/setup-python@v5`, Python 3.12                                                                                                                                                                             |
| Install jccs                  | `pipx install jarbin-c-coding-style[==<version>]`, `pipx inject` of the `addons` input then `jccs addons`, then `jccs info --check-env`                                                                            |
| Run jccs format --check       | When `format-check` is true: `jccs format --check --root <root> [--config <config>] [<path> ...]`, one `::error` annotation per `would format` line (the `root` prepended to its path), the exit code in `GITHUB_ENV` (`jccs_format_exit`), exits `0` |
| Run jccs check                | Builds the argument list from the inputs, runs `jccs check --ci --format github --report json:jccs.json`, stores the exit code in `GITHUB_ENV` and exits `0`                                                       |
| Upload reports                | `actions/upload-artifact@v4`, `jccs.json` and `jccs.sarif`, always                                                                                                                                                 |
| Upload SARIF to code scanning | `github/codeql-action/upload-sarif@v3`, when `sarif` is true and the run is not a fork pull request                                                                                                                |
| Report result                 | Exits with the stored exit code of the check; when it is `0`, with the code of the format check                                                                                                                                                                                    |

- Inputs reach the scripts only through `env:` variables; no `${{ }}` expression appears inside a `run:` block, so an
  input cannot inject shell code (`JT_APPLICATION_JCCS_Integrations` checks it).
- `changed-only: auto` passes the pull request base SHA to `--changed-only` on `pull_request` events.
- `changed-lines` (default `none`, plan 32 TEAM-02): any other value replaces `changed-only` and is passed to
  `--changed-lines` (`JCCS_CHANGED_LINES`); `auto` gives the pull request base SHA on `pull_request` events, as
  `changed-only` does (`JT_APPLICATION_JCCS_ChangedLines:JT_changed_lines_action_input`).
- `review` (default `false`, plan 36 POLISH-06): on `pull_request` events, adds `--report review:jccs-review.json`
  and `--changed-lines` (the pull request base unless `changed-lines` names a ref), then the step
  `Post review suggestions` runs `python "$GITHUB_ACTION_PATH/sources/integrations/review/post.py" github` with the
  `token` input (default `github.token`) as `GITHUB_TOKEN`; `jccs-review.json` joins the uploaded reports
  (`JT_APPLICATION_JCCS_Review:JT_review_action_input`).
- `addons` (default empty, plan 37, 3.9.1): the space-separated packages (`jccs-python==1.5.1 jccs-cpp`) reach the
  install step as `JCCS_ADDONS`, are split with `read -r -a` and given to `pipx inject jarbin-c-coding-style`, then
  `jccs addons` lists them in the log (`JT_APPLICATION_JCCS_Hardening:JT_hardening_action_addons`).
- The step outputs `findings` and `exit_code` come from `$GITHUB_OUTPUT`, written by `jccs check --ci` itself
  (`sources/integrations/ci/github.py:write_github_files`).
- The exit code is kept until the last step, so the reports are uploaded even when the check fails.
- `format-check` (default `false`, 3.10.0, plan 34 EDIT-05): the step `Run jccs format --check` runs before the check
  with the `root`, `config` and `path` inputs (`JCCS_ROOT`, `JCCS_CONFIG`, `JCCS_PATHS`), writes its stdout to
  `jccs-format.txt`, turns each `would format <path>` line into `::error file=<path>,title=jccs format::...`, and
  stores `jccs_format_exit`. `Report result` exits with the code of the check, or with `jccs_format_exit` when the
  check gave `0`; the outputs stay those of the check (`JT_APPLICATION_JCCS_Format:JT_format_action_input`).

## 10. addons/

The official addons maintained with JCCS (plan 18 §3.4, ADD-20). Each `addons/jccs-<name>/` folder is a separate
distribution with its own version and `CHANGELOG.md`; it imports `jccs_api` only, and is not part of the JCCS wheel
(`tool.hatch.build.targets.wheel.packages` lists `sources` and `jccs_api`).

```text
addons/
  jccs-sample/                 sample addon, template of every addon, never published (ADD-12)
    pyproject.toml             distribution jccs-sample 0.1.0, entry point sample = "jccs_sample.addon:ADDON"
    CHANGELOG.md, README.md
    jccs_sample/               manifest, frontend, primitives, fixers, errors, selftest
      rulesets/<set>/...       sets sample (default) and strict, package data
      presets/<name>.ini       presets relaxed and strict (sample:relaxed, sample:strict)
    tests/                     its own JarTest suite (devs/docs/tests.md §11)
  jccs-cpp/                    C++ addon (plan 24): sets core (default) and google; JCCS >=3.5,<4
  jccs-python/                 Python addon (plan 23): sets pep8 (default), google, pep257; JCCS >=3.5,<4
  jccs-typescript/             TypeScript addon (plan 27): sets google (default) and core; JCCS >=3.5,<4
    jccs_typescript/           manifest, lexer, parser, scopes, facts, verifier, primitives, fixers, rulesets, presets
    docs/rules/<set>/          rule pages generated by scripts/generate_docs.py (make docs; --check in the suite)
    tests/                     its own JarTest suite: CONTRACT, UNITS, RUNS, DOCS
```

- JCCS tests read these folders through `sources/addons/testing.py:fixture_addons` (`devs/docs/sources/addons.md`
  §3.8); a developer uses one with `JCCS_ADDON_PATH=addons/jccs-sample`.
- `jccs-sample` depends on `jarbin-c-coding-style>=3.0,<4`, which the checkout satisfies. The opt-in
  install test installs it offline with `--no-deps --target` (`devs/docs/tests.md` §5.11). `JCCS_ADDON_PATH` and the
  fixtures never check the dependency.
- `uv build` of an addon folder writes `dist/` there unless `--out-dir` is given.
- The language addons have the layout of `jccs-sample`, plus `docs/rules/` and `scripts/generate_docs.py`; their
  READMEs describe their frontend and how to add a rule to a set.
- `jccs-python`, `jccs-cpp` and `jccs-typescript` require JCCS 3.5 (`jarbin-c-coding-style>=3.5,<4`: native
  suppression forms, `jccs_api` 1.2), which the checkout satisfies. `JCCS_ADDON_PATH` and the fixtures never check
  the dependency.

## 11. Invariants and limits

LIMIT:     the `textual` pin is written three times (`project.optional-dependencies.ui`, `dependency-groups.dev`,
`sources/constants.py:UI_DEPENDENCIES`) and no test compares them.
INVARIANT: runtime pins in `pyproject.toml` equal `sources/constants.py:RUNTIME_DEPENDENCIES`, and the first author
email equals `PROGRAM_CONTACT` (`JT_APPLICATION_JCCS_Info`).
INVARIANT: `action.yml` never interpolates an expression inside a `run:` block (`JT_APPLICATION_JCCS_Integrations`).
INVARIANT: the version is written in three places (`pyproject.toml`, `sources/constants.py:PROGRAM_VERSION`,
`VERSION`) that agree (`scripts/release.py check`, `JT_APPLICATION_JCCS_Release:JT_release_refusals`).
LIMIT:     the wheel installs the top-level package as `sources`, a generic name that can clash with another package
in a shared environment (none with pipx, which isolates each application).
LIMIT:     `!sources/build_info.json` makes the generated build record trackable: a file written in a checkout shows
as untracked and can be committed (the release procedure deletes it after `uv build`).
LIMIT:     `make clean` removes every `*.xml` at the repository root, including JUnit reports written there.
LIMIT:     `SCRIPT_DIR` is defined in the Makefile but not used.
LIMIT:     `make release-prepare` covers the version and the CHANGELOG heading only; the build record, the tag, the
builds and the uploads stay manual steps of `devs/RELEASING.md` (confirmation rows of the release skill).
