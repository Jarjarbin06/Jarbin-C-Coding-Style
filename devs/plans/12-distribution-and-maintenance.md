# 12: Distribution and maintenance

Code:    pyproject.toml, Makefile, bin/, scripts/write_build_info.py, sources/utils/build_info.py,
         sources/integrations/update/, sources/subcommands/update/, CHANGELOG.md, VERSION
Plans:   01-core-architecture.md, 02-cli-specification.md, 03-rule-system.md, 05-configuration-system.md,
         08-output-and-reporting.md, 11-testing-and-quality-assurance.md, 13-insights.md, 16-project-setup.md,
         17-terminal-ui.md, 18-addon-system.md, 19-public-api.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  DIST-

How JCCS is packaged, installed, updated, versioned and released, and how its per-user data lives across versions.

## 1. Purpose and scope

JCCS MUST be easy to install, update and distribute for students, developers and CI pipelines, and potentially
Epitech infrastructure.

In scope: package structure and build backend; package naming; PyPI distribution; installation methods; standalone
executables; container image; release artifacts and metadata; versioning and compatibility; self-update and release
channels; optional extras; the lifecycle of the per-user global directory; support entry point; release management
and the 2.2.0 release scope; supply-chain security and dependency management.

Out of scope (owned by other plans): internal architecture (01), CLI behaviour (02), rule implementation (03),
configuration formats (05), output schemas (08), test infrastructure (11), content of the global store (13).

## 2. Distribution strategy

One source repository, one Python distribution, several delivery methods (DIST-01).

| Channel                   | Audience                     | Priority    | Purpose                                      | Status      |
|---------------------------|------------------------------|-------------|----------------------------------------------|-------------|
| PyPI                      | Developers, students         | Primary     | Official Python package                      | implemented |
| pipx                      | CLI users                    | Primary     | Isolated installation (from PyPI)            | implemented |
| uv tool                   | Developers, CI               | Secondary   | Fast installation (from PyPI)                | implemented |
| GitHub Releases           | Users without a Python setup | Secondary   | Standalone executables and release artifacts | partial     |
| GitHub Container Registry | CI, infrastructure           | Secondary   | Reproducible containerised execution         | proposed    |
| Checkout                  | Contributors, maintainers    | Development | `make install` and `bin/jccs`                | implemented |

- PyPI is the official package distributor; GitHub Releases is the official binary distributor; the container
  registry is optional.
- The git repository is the source of truth. Every channel MUST correspond to the same tagged source release.
- No channel MAY add its own application logic or its own version number.
- GitHub Releases is partial: `jccs update` installs release binaries (section 8), but the build of the binaries is
  not part of the repository.

## 3. Package identity and structure

### 3.1 Identifiers (DIST-02)

| Identifier        | Value                              | Purpose                         |
|-------------------|------------------------------------|---------------------------------|
| Repository        | `Jarbin-C-Coding-Style`            | GitHub repository               |
| PyPI distribution | `jarbin-c-coding-style`            | Package installation            |
| Python import     | `sources`                          | Importable package of the wheel |
| Public API import | `jccs_api` (3.0.0)                 | The only module addons import   |
| Entry point       | `jccs = "sources.application:run"` | Main command                    |
| Module execution  | `python -m sources`                | Alternative entry point         |
| Checkout launcher | `bin/jccs`                         | Runs a checkout with `.venv/`   |
| Docker image      | `ghcr.io/jarjarbin06/jccs`         | Container image (proposed)      |

The distribution name and the import name differ. Earlier drafts mapped `sources/` to a `jccs` import package at
build time (ARCH-01); the wheel ships `sources` as is (`pyproject.toml` `tool.hatch.build.targets.wheel`), so
`import jccs` and `python -m jccs` do not exist.

### 3.2 Wheel content

The wheel holds the `sources` package with every file needed at run time:

- built-in rule `.ini` files (`sources/rules/sets/<ruleset>/<category>/`, 3.0.0) and their fixtures,
  `sources/rules/data/verbs.txt`;
- report schema `sources/outputs/json/report.schema.json`;
- the shipped self-test `sources/selftest/`;
- `sources/build_info.json` when `scripts/write_build_info.py` wrote it before the build;
- 2.2.0: config presets (plan 16; since 3.0.0 `sources/configs/presets/epitech.ini`, `linux.ini` and `gnu.ini`,
  `strict` and `relaxed` removed), Textual styles `sources/ui/styles/*.tcss`, and the schema files of the new JSON
  outputs (not written yet: plan 08, OUT-16).

hatchling includes every file under `sources/` that git does not ignore; a data file needs no packaging change, but a
JSON file MUST be force-included in `.gitignore` (`*.json` is ignored, devs/docs/repository.md §7).

Development files (`tests/`, `devs/`, `docs/`, `scripts/`) MUST NOT be in the wheel. The sdist holds `sources`,
`README.md`, `LICENSE`, `CHANGELOG.md` and `VERSION`.

### 3.3 Metadata

`pyproject.toml` declares name, version, description, README, licence (`GPL-3.0-or-later`), author, supported Python
(`>=3.12`), classifiers (including `Operating System :: POSIX :: Linux`), exact runtime pins of the jarbin toolkit
packages, project URLs and the entry point. Values kept in sync with `sources/constants.py` are listed in
devs/docs/repository.md §2.

### 3.4 Optional extra ui (2.2.0)

`jccs ui` (plan 17) needs Textual, which the other commands do not. It ships as an optional extra so that a plain
installation stays small (DIST-09):

```toml
[project.optional-dependencies]
ui = ["textual==<pinned version>"]
```

| Installation   | Command                                             |
|----------------|-----------------------------------------------------|
| pipx, new      | `pipx install "jarbin-c-coding-style[ui]"`          |
| pipx, existing | `pipx inject jarbin-c-coding-style textual==<pin>`  |
| pip            | `python -m pip install "jarbin-c-coding-style[ui]"` |
| uv tool        | `uv tool install "jarbin-c-coding-style[ui]"`       |
| Checkout       | `uv sync --extra ui`                                |

- The pin is exact, like the runtime dependencies; Textual is also pinned in the `dev` dependency group so the UI
  tests run in development (plan 11 §10.8).
- `jccs ui` without Textual exits 4 and prints the install command of the install method; `doctor` reports the
  extra as present or absent, absent is never an error.
- `info --check-env` checks the runtime pins only; a Textual version different from the pin is a `doctor` warning.
- `jccs update` MUST keep the extra: when Textual is importable, the PyPI installer reinstalls
  `jarbin-c-coding-style[ui]==<version>` (a `pipx install --force` drops injected packages otherwise).

### 3.5 Public API and addon development (3.0.0)

- `jccs_api` (plan 19) ships in the same wheel and sdist as `sources`: `tool.hatch.build.targets.wheel` has
  `packages = ["sources", "jccs_api"]`; there is no separate `jccs-api` distribution (API-02, DIST-14). Addons depend
  on `jarbin-c-coding-style>=3.0,<4`.
- `tool.uv.package` is `true` (API-08, DIST-15) so that an addon author can depend on a checkout with
  `uv add --editable ../Jarbin-C-Coding-Style`; `bin/jccs` keeps putting the repository root on `sys.path`.
- Extra `[addon-dev]` (API-09, DIST-16) pulls `jarbin-toolkit-jartest` for the test kit `jccs_api.testing`:

```toml
[project.optional-dependencies]
addon-dev = ["jarbin-toolkit-jartest==<pinned version>"]
```

- Addons are separate distributions `jccs-<name>` installed next to JCCS with the command of plan 18 §3.2
  (`pipx inject`, `uv tool install --with`, the venv's `pip`). Since 3.6.0 `jccs doctor --fix` installs a missing
  addon, or one whose manifest or API fails, after a question of its own (never with `--no-install`); `make install`
  installs the official addons of a checkout in editable mode (since 3.4.0). No other command installs an addon.
- `jccs update` keeps the installed addons (ADD-22): with pipx it lists the injected `jccs-*` distributions, installs
  the target with `pipx install --force` (keeping the `[ui]` extra), then injects them again; uv tool reinstalls with
  every `--with jccs-<name>`; pip and checkout installs leave them in the environment.
- Official addons (`addons/<name>/`, ADD-20) are built and published separately, each with its own version and
  CHANGELOG; the release of JCCS does not release them. `jccs-sample` is never published (ADD-12).
- 3.0.0 is a major version (rule IDs, plan 22): the release notes start with the breaking changes and link
  `docs/guides/migrating-to-3.md`.

## 4. Build

### 4.1 Build stack (DIST-03)

| Component            | Tool             | Responsibility                           | Status      |
|----------------------|------------------|------------------------------------------|-------------|
| Build backend        | `hatchling`      | Wheel and sdist                          | implemented |
| Build frontend       | `uv build`       | Invoke the backend                       | implemented |
| Package metadata     | `pyproject.toml` | Single source of packaging configuration | implemented |
| Artifact validation  | `twine check`    | Validate distribution metadata           | proposed    |
| Installation testing | `pipx`, `pip`    | Install the built wheel in a clean venv  | proposed    |

```bash
python scripts/write_build_info.py --source pypi --date 2026-12-20T00:00:00Z --commit <sha>
uv build
python -m twine check --strict dist/*
```

```text
dist/
  jarbin_c_coding_style-2.2.0-py3-none-any.whl
  jarbin_c_coding_style-2.2.0.tar.gz
```

### 4.2 Requirements

- The wheel has the right entry point, every run-time resource, no development dependency, and no dependency on the
  repository working directory.
- The sdist holds everything needed to rebuild the wheel and does not depend on untracked files; a wheel built from
  the sdist MUST equal the published one in content.
- The build is reproducible from a clean checkout of a tag.
- Release builds (PyPI, GitHub releases) run `scripts/write_build_info.py --source pypi|github-release` before
  packaging, so that `jccs info --build` and `jccs update` know where an installation without git comes from
  (`sources/utils/build_info.py:collect_build_info`).

## 5. Installation methods

| Method   | Command                                       | Notes                                                                        |
|----------|-----------------------------------------------|------------------------------------------------------------------------------|
| pipx     | `pipx install jarbin-c-coding-style`          | Recommended for CLI users (DIST-04): isolated, own updates                   |
| pip      | `python -m pip install jarbin-c-coding-style` | Inside a virtual environment; system Python is not updated by `jccs update`  |
| uv tool  | `uv tool install jarbin-c-coding-style`       | Also in uv-managed project environments                                      |
| Checkout | `git clone ...`, then `make install`          | `uv venv`, `uv sync`, official addons (3.4.0), launcher in `~/.local/bin`    |

A checkout is not an installed package up to 2.2.0 (`tool.uv.package = false`): `uv sync` installs the dependencies
into `.venv/` and `bin/jccs` runs `sources.application:run` with `python -I`. In 3.0.0 `uv sync` also installs the
checkout itself in editable mode (`tool.uv.package = true`, section 3.5); `bin/jccs` is unchanged. Development
dependencies are the `dev` dependency group, separate from the runtime dependencies.

Every method MUST pass, without the source repository:

```bash
jccs --version
jccs --help
jccs info --check-env
jccs test
jccs doctor --offline
```

`jccs doctor --offline` is added in 2.2.0 (section 11).

## 6. Standalone executables

Superseded in 3.8.0 by plan 33 (`33-portable-archive.md`): the standalone form is the portable archive
`jccs-<version>-linux-x86_64.tar.gz` (an embedded CPython, faster than a compiled binary); this section and DIST-05
stay as the history of the first design.

Users without Python run a single executable (DIST-05). Recommended tool: PyInstaller.

| Tool        | Advantages                                         | Disadvantages                         |
|-------------|----------------------------------------------------|---------------------------------------|
| PyInstaller | Mature, simple bundling, several operating systems | Large executables, built per platform |
| Nuitka      | Compiles Python modules, optimisation              | More complex build                    |
| cx_Freeze   | Python application bundling                        | No advantage for this strategy        |
| zipapp      | Native Python archive                              | Still needs a compatible Python       |

- Asset names are fixed by the update client: `jccs-<version>-linux`, `jccs-<version>-macos`,
  `jccs-<version>-windows.exe`, each with `<asset>.sha256` (`sources/integrations/update/installers.py:asset_name`).
  Only platforms that pass the compatibility tests of plan 11 are published: Linux only today.
- A binary includes every module and resource, supports every subcommand, keeps exit codes and terminal output,
  runs without Python and without administrator rights, and reports its version and build.
- Each binary is built on its target platform; cross-compilation is not assumed.
- Verification: SHA-256 for every artifact, version and architecture check, run on a clean machine, smoke test of
  every subcommand.
- The `[ui]` extra is not bundled in the binary in 2.2.0; `jccs ui` exits 4 from a binary.
- Binaries are optional artifacts, not the canonical installation.

## 7. Container image

Proposed (DIST-06): `ghcr.io/jarjarbin06/jccs:<version>`, tags `X.Y.Z`, `X.Y`, `X`, `latest`.

- Minimal base image, non-root user, no extra system packages, reproducible dependency install, version and
  architecture labels.
- Mounted source, configuration and report directories; exit codes propagated.
- Intended for CI and reproducible environments, not a replacement for the Python package.

```bash
docker run --rm -v "$PWD:/workspace" -w /workspace ghcr.io/jarjarbin06/jccs:2.2.0 check
```

## 8. Self-update

`jccs update` is implemented (2.0.0). The install method comes from `info --build`: git checkout,
`sources/build_info.json` with source `pypi` or `github-release`, else unknown.

| Method         | Versions from                           | Install                                                                                                                             | Rollback                          |
|----------------|-----------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------|
| git checkout   | `v*` tags of `origin` (`git ls-remote`) | `git fetch --tags origin`, checkout of the tag (detached HEAD), `uv sync`; refused when the working tree has changes                | checkout of the previous commit   |
| PyPI           | PyPI JSON API (yanked releases ignored) | the owning installer: `pipx install --force`, `uv tool install --force`, or the venv's `pip install`; system Python refused, exit 4 | reinstall of the previous version |
| GitHub release | GitHub Releases API (drafts ignored)    | asset of this platform, verified against `<asset>.sha256`, atomic replace                                                           | the kept binary                   |

- A release without the checksum file is refused.
- Channels: `stable` (no pre-release) or `beta` (pre-releases: `vX.Y.Z-beta.N`, `-rc.N`, PEP 440 `a`, `b`, `rc`,
  GitHub pre-releases). `--channel` is remembered when an update runs; `--check` and `--notes` use it for that run.
- Pin: `--pin X` installs X and locks it (`update` then does nothing, `--check` exits 0); `--pin latest` installs
  the latest version of the channel and removes the pin; `--rollback` removes the pin.
- Notes: `--notes` prints the section of `CHANGELOG.md` at the tag of the target version.
- State: `$XDG_STATE_HOME/jccs/update.json` (default `~/.local/state/jccs/`), with `backups/` for kept binaries.
  Per user, never per project (`sources/integrations/update/state.py:state_directory`).
- Network: standard library only, TLS verified, proxies from the environment, 15 s timeout; `GITHUB_TOKEN` is sent
  to the GitHub API only. `JCCS_PYPI_URL`, `JCCS_GITHUB_API_URL`, `JCCS_GITHUB_RAW_URL` replace the service URLs.
- Exit codes: `--check` 0 or 10 (update available); no terminal without `--yes`: 2; network, unsupported method,
  write permission, checksum: 4.
- `update` never touches the global directory (section 10); a schema migration it needs happens on the next run
  that opens the store.
- Addons (3.0.0, DIST-17, plan 18 §11.8): `update` keeps the installed addons. pipx installs the target with
  `pipx install --force`, then injects each addon again (`pipx inject`, a failure is reported with the command to
  run); uv tool reinstalls with one `--with jccs-<name>` per installed addon; in a pip venv and a git checkout the
  addons stay in the environment (`sources/integrations/update/installers.py:reinject_command`). Before installing,
  `update` compares the target version with the `Requires-Dist` constraint of each installed addon on
  `jarbin-c-coding-style`, read from distribution metadata without importing addon code, and warns (or, without
  `--yes`, asks) when an addon would become `invalid`. A GitHub-release binary loads no pip addon.

## 9. Versioning and compatibility

Semantic Versioning (DIST-07): `MAJOR.MINOR.PATCH`.

| Change                                | Component | Example        |
|---------------------------------------|-----------|----------------|
| Breaking CLI, API, schema or config   | MAJOR     | 2.2.0 -> 3.0.0 |
| New backward-compatible functionality | MINOR     | 2.1.0 -> 2.2.0 |
| Backward-compatible bug fix           | PATCH     | 2.2.0 -> 2.2.1 |

- Rule IDs are immutable after release (plan 03); rule behaviour changes are listed in `CHANGELOG.md`.
- Report schemas carry their own `schema_version`; the history store has its own schema version (section 10.2).
- Configuration changes come with migration notes when needed. New config keys of 2.2.0 are additive: a 2.1.0
  `.jccs.ini` stays valid. 3.0.0 moves to configuration schema 3 and refuses schema 1 and 2 files (exit 3, migration
  guide); rule schema 4 loads older rule files unchanged. Rule schema 5 (3.4.0) and configuration schema 4 (3.5.0,
  `[suppressions]`) read older files unchanged. Since 3.2.0 the project file is `.JCCS/jccs.ini`.
- `jccs_api` has its own version: `API_VERSION` stays `1` for the whole 3.x series and `API_REVISION` grows with
  additions (ADD-08, plan 19 §7); `CHANGELOG.md` gets a `### API` subsection when it changes.
- Deprecated behaviour is announced in one MINOR release and removed in the next MAJOR.
- Pre-releases use `X.Y.Z-beta.N` and `X.Y.Z-rc.N` tags, reached with `jccs update --channel beta`.
- The version is written in `pyproject.toml`, `sources/constants.py:PROGRAM_VERSION` and `VERSION` (`vX.Y.Z`); the
  three MUST agree at each tag.

## 10. Global directory lifecycle (2.2.0)

`~/.JCCS-global/` holds per-user data (plan 13 owns its content). This section owns its life across
installs, updates and removals (DIST-10).

### 10.1 Creation

- Location `$HOME/.JCCS-global/`, overridden by `JCCS_GLOBAL_DIR`.
- Created on first need, with mode `0700`, by the first command that writes to it (`check` recording a run,
  `doctor --fix`, `ui`). Installation never creates it.
- Read-only commands never create it (`explain`, `prompt --status`, `doctor` without `--fix`, `history` without a
  store).

### 10.2 Schema migrations of the history store

- The store is `history-3.sqlite`, and the snapshots are in `projects-3/`, since 3.0.0 (rule IDs changed, plan 22
  SET-12); the 2.x `history.sqlite` and `projects/` stay on disk and are never read.
- The schema version is the `schema_version` row of the `meta` table (`sources/insights/store.py:HistoryStore`).
  The code knows the current version (`SCHEMA_VERSION`, 4 since 3.5.0) and the forward migrations from each older
  version (`MIGRATIONS`).
- A store with an older version is migrated on open, in one transaction, after a copy to
  `history-3.sqlite.bak-v<old>`. A failed migration leaves the store and its copy unchanged and warns.
- A store with a newer version (written by a newer JCCS, then downgraded with `update --rollback` or `--pin`) is
  read-only for that version: no row is recorded, `check` warns and keeps its exit code, `doctor` reports it.
- `projects-3/<id>.json` carries its own `schema_version` key and follows the same rules; `config.ini` has none.

### 10.3 Update, uninstall, removal

| Event                                | Effect on the global directory                                                                 |
|--------------------------------------|------------------------------------------------------------------------------------------------|
| `jccs update`, `--rollback`, `--pin` | None                                                                                           |
| `pipx uninstall`, `pip uninstall`    | None                                                                                           |
| `make uninstall` (checkout)          | None                                                                                           |
| `jccs history --forget`              | Removes the current project's rows and `projects-3/` file                                      |
| `jccs history --forget --all`        | Removes every project's rows and `projects-3/` files; keeps `config.ini` and `logs/`           |
| `jccs doctor --fix`                  | Moves a corrupt file to `<name>.corrupt-<timestamp>`; makes a read-only store writable (3.6.0) |
| User removes the directory           | Re-created on the next write                                                                   |

The directory is never deleted by JCCS: it holds user data that outlives one installation. The user guide documents
`rm -r ~/.JCCS-global` for a full removal.

## 11. Support entry point (2.2.0)

`jccs doctor` (plan 16) is the first command of every support request (DIST-11).

- The issue template and `docs/troubleshooting.md` ask for `jccs doctor --offline --json`.
- Doctor output MUST NOT contain secrets: it reports whether `GITHUB_TOKEN` is set, never its value; paths only, no
  source text.
- `info --check-env` stays the narrow, script-friendly check used by `action.yml`; doctor is the human-facing
  superset (install method, `[ui]` extra, completion and prompt files, project, global directory, integrations).

## 12. Release management

### 12.1 Steps of a release

1. `CHANGELOG.md`: move `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (read by `jccs update --notes`).
2. Set the version in `pyproject.toml`, `sources/constants.py:PROGRAM_VERSION` and `VERSION`.
3. `make docs` (no diff left), `make tests`, `bin/jccs test`.
4. `scripts/write_build_info.py --source pypi`, `uv build`, `twine check`.
5. Install the wheel in a clean venv, with and without `[ui]`, and run the commands of section 5.
6. Tag `vX.Y.Z`, push, publish to PyPI, create the GitHub release with its notes.

The maintainer's private checklist (`devs/RELEASING.md`, never committed) holds the account-specific steps.

### 12.2 2.2.0 release scope

| In 2.2.0                                                                     | Plan       |
|------------------------------------------------------------------------------|------------|
| Global directory, run recording, `history`, `stats`, `score`, `--since-last` | 13         |
| `watch`, `--notify`, `prompt`                                                | 14         |
| `explain`, `check --explain`                                                 | 15         |
| `init --preset`, `doctor`                                                    | 16         |
| `ui` and the `[ui]` extra                                                    | 17         |
| `check --group-by`, `--top`, `--interactive`, `--no-history`                 | 02, 07, 08 |
| Global `config.ini` and the new config keys                                  | 05         |

Not in 2.2.0: `check --parallel` (shipped in 3.3.0) and `--timeout` (shipped in 3.6.0), `--baseline`, the container
image, macOS and Windows binaries, configurable score weights.

## 13. Supply chain and dependencies

- Runtime dependencies are pinned exactly (`==`); `info --check-env` fails on a mismatch. Bumps go through a MINOR
  or PATCH release with the suite green.
- Optional dependencies (Textual) are pinned exactly as well; the `dev` group pins JarTest and Textual.
- The update client verifies TLS and SHA-256 checksums and never runs with elevated rights.
- CodeQL analyses the repository (`.github/workflows/codeql.yml`); `pip-audit` on the pinned set is proposed
  (plan 11 §12).

## 14. Decisions

| ID        | Topic                  | Decision                                                                              | Status      |
|-----------|------------------------|---------------------------------------------------------------------------------------|-------------|
| `DIST-01` | Canonical distribution | PyPI for the package, GitHub Releases for binaries, repository as source of truth     | partial     |
| `DIST-02` | Package identity       | Distribution `jarbin-c-coding-style`, import package `sources`, command `jccs`        | implemented |
| `DIST-03` | Build stack            | hatchling, `uv build`; `twine check` before upload                                    | partial     |
| `DIST-04` | Recommended install    | pipx                                                                                  | implemented |
| `DIST-05` | Standalone executables | PyInstaller, one binary per supported platform, `.sha256` per asset                   | superseded  |
| `DIST-06` | Container image        | GHCR, non-root, version tags                                                          | proposed    |
| `DIST-07` | Versioning             | Semantic Versioning, beta and rc pre-releases                                         | implemented |
| `DIST-08` | Self-update            | `jccs update` per install method, channels, pin, rollback, notes                      | implemented |
| `DIST-09` | UI dependency          | Optional extra `[ui]` with an exact Textual pin; kept by `jccs update`                | implemented |
| `DIST-10` | Global directory life  | Created on demand `0700`; forward migrations with backup; never deleted by JCCS       | partial     |
| `DIST-11` | Support entry point    | `jccs doctor --offline --json` in issue reports                                       | partial     |
| `DIST-12` | Presets                | Shipped in the wheel under `sources/configs/presets/`                                 | implemented |
| `DIST-13` | Supported platforms    | Linux only (since 2.0.0)                                                              | implemented |
| `DIST-14` | Public API package     | `jccs_api` in the same wheel and sdist (`packages = ["sources", "jccs_api"]`, API-02) | implemented |
| `DIST-15` | Checkout packaging     | `tool.uv.package = true` for editable installs by addon authors (API-08)              | implemented |
| `DIST-16` | Addon development      | Extra `[addon-dev]` with the exact `jarbin-toolkit-jartest` pin (API-09)              | accepted    |
| `DIST-17` | Update with addons     | Keep addons (pipx re-inject, uv `--with`); check addon constraints before updating    | implemented |

## 15. Invariants and limits

INVARIANT: every channel ships the same tagged source; the version in `pyproject.toml`, `PROGRAM_VERSION` and
`VERSION` agree at each tag.
INVARIANT: runtime dependencies are pinned exactly; `info --check-env` enforces the pins.
INVARIANT: no install, update or uninstall path deletes `~/.JCCS-global/`.
INVARIANT: built-in presets, rule files and schemas are read from the installed package, never from the working
directory.
LIMIT:     the update state (`$XDG_STATE_HOME/jccs/`) and the global directory (`~/.JCCS-global/`) are two per-user
locations.
LIMIT:     a store migrated by a newer version is not readable for writing by an older one after a downgrade.
LIMIT:     the global `config.ini` has no schema version: a file with a key this version does not know is ignored as a
whole, with a warning.
LIMIT:     `pipx inject` of Textual is lost by a manual `pipx install --force` without the extra; injected addons too.
LIMIT:     standalone binaries cannot load addons (no pip environment); `jccs addons` lists none there.
TODO:      copy of the store to `history-3.sqlite.bak-v<old>` before a migration; the migration runs in one
transaction without a copy (section 10.2, DIST-10).
TODO:      issue template asking for `jccs doctor --offline --json`, and the `GITHUB_TOKEN` line of doctor (section 11,
DIST-11).
TODO:      extra `[addon-dev]` with the JarTest pin; JarTest is in the `dev` group only (section 3.5, DIST-16).
TODO:      `twine check` and clean-venv install tests in the release steps (section 4.1, DIST-03).
TODO:      standalone binary build pipeline and its GitHub Releases assets (section 6, DIST-01, DIST-05).
TODO:      container image (section 7).

## 16. Open questions

1. Should the update state move into `~/.JCCS-global/` in a later MAJOR, so there is one per-user location?
2. Should `make install` gain an `install-ui` target, or document `uv sync --extra ui` only?
3. Should a standalone binary bundle Textual, at the cost of size?
4. How long are migration backups `history-3.sqlite.bak-v<N>` kept?
