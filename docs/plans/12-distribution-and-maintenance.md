# 12 — Distribution and Maintenance

|                     |                                                                       |
|---------------------|-----------------------------------------------------------------------|
| **Status**          | Draft v0.1 — proposal for review                                      |
| **Date**            | 2026-11-30                                                            |
| **Depends on**      | 01 Architecture, 02 CLI, 03 Rules, 05 Configuration, 08 Output, 11 QA |
| **Feeds**           | Release process, installation documentation, CI/CD                    |
| **Decision prefix** | `DIST-`                                                               |

## 1. Purpose and scope

Roadmap definition: *define packaging, installation, distribution channels, versioning, updates, compatibility guarantees, release management and documentation.*

JCCS must be easy to install, update and distribute across different development environments. It must support individual students, developers, CI/CD pipelines and potentially Epitech infrastructure.

**In scope**

- Python package structure and build backend.
- Package naming and import mapping.
- PyPI distribution.
- Installation methods and package managers.
- Standalone executable distribution.
- Container distribution.
- Release artifacts and metadata.
- Versioning and compatibility guarantees.
- Update mechanism and release channels.
- Automated publishing and release management.
- Supply-chain security and dependency management.
- Installation and maintenance documentation.

**Out of scope** (owned by other plans): internal architecture (01), CLI behavior (02), rule implementation (03), configuration formats (05), output schemas (08), test infrastructure (11).

## 2. Distribution strategy

JCCS uses one canonical source repository and one canonical Python distribution, with multiple delivery methods.

| Distribution channel      | Target audience                   | Priority    | Purpose                                      |
|---------------------------|-----------------------------------|-------------|----------------------------------------------|
| PyPI                      | Developers, students              | Primary     | Official Python package distribution         |
| pipx                      | CLI users                         | Primary     | Isolated installation of JCCS                |
| uv                        | Developers, CI/CD                 | Secondary   | Fast installation and environment management |
| GitHub Releases           | Users without Python environments | Secondary   | Standalone executables and release artifacts |
| GitHub Container Registry | CI/CD, infrastructure             | Secondary   | Reproducible containerized execution         |
| Direct source             | Contributors                      | Development | Editable installation and development        |

**Canonical distribution (DIST-01):**

- PyPI is the official package distributor.
- GitHub Releases is the official binary and release-artifact distributor.
- GitHub Container Registry is the optional container distributor.
- The Git repository remains the source of truth.
- Every distribution channel must correspond to the same tagged source release.

No distribution channel may introduce independent application logic or a separate versioning system.

## 3. Python package identity and structure

**Package identifiers (DIST-02)**

| Identifier        | Value                      | Purpose                 |
|-------------------|----------------------------|-------------------------|
| Repository        | `Jarbin-C-Coding-Style`    | GitHub repository       |
| PyPI distribution | `jarbin-c-coding-style`    | Package installation    |
| Python import     | `jccs`                     | Importable package      |
| CLI executable    | `jccs`                     | Main command            |
| Module execution  | `python -m jccs`           | Alternative entry point |
| Docker image      | `ghcr.io/jarjarbin06/jccs` | Container image         |

The distribution name and import name are intentionally different.

**Package mapping:**

The architecture retains `sources/` as the source directory but maps it to the `jccs` import package during building (ARCH-01).

The resulting wheel must expose:

- `jccs/__init__.py`
- `jccs/__main__.py`
- `jccs/cli/`
- `jccs/engine/`
- `jccs/rules/`
- `jccs/configs/`
- `jccs/outputs/`
- `jccs/selftest/`
- `jccs/py.typed`

All required built-in resources must be included in the wheel:

- Built-in rule `.ini` definitions.
- Configuration presets.
- Configuration schemas.
- Report schemas.
- Self-test fixtures and resources.
- Other runtime-required files.

Development-only files (`tests/`, `benchmarks/`, documentation sources) must not be included unnecessarily.

**Package metadata:**

The package must declare:

- Name and version.
- Description and README.
- License.
- Author and maintainers.
- Supported Python versions.
- Supported operating systems, when applicable.
- Runtime dependencies.
- Optional dependencies.
- Project URLs.
- Entry points.
- Package classifiers.

## 4. Build system and package generation

**Recommended build stack (DIST-03)**

| Component            | Tool             | Responsibility                           |
|----------------------|------------------|------------------------------------------|
| Build backend        | `hatchling`      | Build wheels and source distributions    |
| Build frontend       | `build`          | Invoke the configured backend            |
| Package metadata     | `pyproject.toml` | Single source of packaging configuration |
| Artifact validation  | `twine`          | Validate distribution metadata           |
| Installation testing | `pip` / `pipx`   | Verify generated packages                |

Build commands:

```bash
python -m build
python -m twine check --strict dist/*
```

Expected artifacts:

```text
dist/
├── jarbin_c_coding_style-1.0.0-py3-none-any.whl
└── jarbin_c_coding_style-1.0.0.tar.gz
```

The actual wheel compatibility tag depends on the runtime dependencies and packaging configuration.

**Wheel requirements:**

- Correct import mapping (`jccs`).
- All runtime resources included.
- No development-only dependencies.
- Correct entry-point registration.
- No dependency on the repository working directory.
- Installation must work from an isolated environment.

**Source distribution requirements:**

- Contains everything necessary to rebuild the wheel.
- Includes the required build configuration and metadata.
- Does not depend on untracked files.
- Must be tested by building a wheel from the generated source archive.

The build must be reproducible from a clean checkout and a tagged source revision.

## 5. Installation methods

### 5.1 pipx (DIST-04)

**Recommended installation method for normal CLI users.**

```bash
pipx install jarbin-c-coding-style
```

Advantages:

- Isolated Python environment.
- Dedicated executable installation.
- No modification of the user's project dependencies.
- Independent package updates.
- Suitable for global CLI usage.

### 5.2 pip

For users who explicitly want to manage their own environment:

```bash
python -m pip install jarbin-c-coding-style
```

Recommended inside a virtual environment.

### 5.3 uv

Alternative installation:

```bash
uv tool install jarbin-c-coding-style
```

Also supports installation in project-managed environments.

### 5.4 Development installation

```bash
git clone https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git

cd Jarbin-C-Coding-Style

python -m pip install -e ".[dev]"
```

Development dependencies must remain separate from runtime dependencies.

### 5.5 Installation verification

Every installation method must support:

```bash
jccs --version
jccs --help
jccs info --check-env
jccs test
```

A successful installation must not depend on the presence of the source repository.

Release builds (PyPI, GitHub releases) must run `python scripts/write_build_info.py --source pypi|github-release --date <ISO 8601> --commit <sha>` before packaging, so that `jccs info --build` knows where an installation without git comes from (`sources/build_info.json`, git-ignored).

## 6. Standalone executable distribution

**Objective:** allow users to run JCCS without installing Python or manually managing its dependencies.

**Recommended tool: PyInstaller (DIST-05).**

| Tool        | Advantages                                                            | Disadvantages                                   |
|-------------|-----------------------------------------------------------------------|-------------------------------------------------|
| PyInstaller | Mature, straightforward bundling, supports multiple operating systems | Large executables, platform-specific builds     |
| Nuitka      | Compiles Python modules, offers compilation and optimization          | More complex build process                      |
| cx_Freeze   | Python application bundling                                           | Less attractive for this distribution strategy  |
| zipapp      | Native Python archive execution                                       | Still requires a compatible Python installation |

**Recommendation:** PyInstaller for the first standalone release.

Expected artifacts:

```text
jccs-1.0.0/
├── linux-x86_64/
│   └── jccs
├── linux-aarch64/
│   └── jccs
├── windows-x86_64/
│   └── jccs.exe
└── macos-arm64/
    └── jccs
```

Only platforms that pass the compatibility and installation tests (plan 11) are published.

**Binary requirements:**

- Include all required Python modules and runtime resources.
- Include required native dependencies.
- Support all five subcommands.
- Preserve exit-code behavior.
- Preserve terminal output behavior.
- Work without a Python installation.
- Provide version and environment information.
- Never require administrator privileges for normal execution.

Each binary must be built on its target platform or an appropriate native build environment.

Cross-compilation must not be assumed.

**Binary verification:**

- SHA-256 checksum for every artifact.
- Version and architecture verification.
- Clean-machine execution tests.
- Malware/security scanning.
- Smoke tests for all subcommands.

Standalone binaries are optional distribution artifacts, not the canonical installation method.

## 7. Container distribution

**Recommended distributor: GitHub Container Registry (DIST-06).**

Image:

```text
ghcr.io/jarjarbin06/jccs:<version>
```

Potential tags:

```text
1.0.0
1.0
1
latest
```

**Container requirements:**

- Minimal base image.
- Non-root execution.
- No unnecessary system packages.
- Reproducible dependency installation.
- Explicit version and architecture labels.
- Health/environment verification.
- Support mounted source directories.
- Support configuration and report output mounts.
- Correct propagation of process exit codes.

Example:

```bash
docker run --rm \
    -v "$PWD:/workspace" \
    -w /workspace \
    ghcr.io/jarjarbin06/jccs:1.0.0 \
    check
```

The container is primarily intended for CI/CD and reproducible execution environments.

It is not a replacement for the Python package.

## 7.1 Self-update (`jccs update`) — implemented 2026-12-02

The install method comes from `info --build` (git checkout, `sources/build_info.json` with source `pypi` or `github-release`, else unknown).

| Method         | Versions from                                   | Install                                                                                                                                         | Rollback                          |
|----------------|-------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------|
| git checkout   | `v*` tags of `origin` (`git ls-remote`)         | `git fetch --tags origin`, checkout of the tag (detached HEAD), `uv sync`; refused when the working tree has changes                             | checkout of the previous commit   |
| PyPI           | PyPI JSON API (yanked releases ignored)         | the owning installer: `pipx install --force`, `uv tool install --force`, or the venv's `pip install`; system Python refused (no sudo), exit 4 | reinstall of the previous version |
| GitHub release | GitHub Releases API (drafts ignored)            | asset `jccs-<version>-<os>` (`linux`, `macos`, `windows.exe`), single PyInstaller binary, verified against `<asset>.sha256`, atomic replace | the kept binary                   |

- **Release asset convention:** every GitHub release publishes `jccs-<version>-linux`, `jccs-<version>-macos`, `jccs-<version>-windows.exe`, each with a `<asset>.sha256` file (`<hex>` or `<hex>  <name>`). A release without the checksum is refused.
- **Channels:** `stable` (no pre-release) or `beta` (pre-releases included: `vX.Y.Z-beta.N`, `-rc.N`, PEP 440 `a`/`b`/`rc`, GitHub pre-releases). `--channel` is remembered when an update runs; `--check` and `--notes` only use it for that run.
- **Pin:** `--pin X` installs X and locks it (`update` then does nothing and `--check` exits 0); `--pin latest` installs the latest version of the channel and removes the pin. `--rollback` removes the pin.
- **Notes:** `--notes` prints the section of `CHANGELOG.md` at the tag of the target version (`## X.Y.Z` / `## [X.Y.Z] - date`). The changelog must therefore be kept up to date at every release.
- **State:** `$XDG_STATE_HOME/jccs/update.json` (default `~/.local/state/jccs/`), with `backups/` for the kept binaries. Per user, never per project.
- **Network:** standard library only, TLS verified, proxies from the environment, 15 s timeout; `GITHUB_TOKEN` is sent to the GitHub API only. Service URLs can be replaced by `JCCS_PYPI_URL`, `JCCS_GITHUB_API_URL`, `JCCS_GITHUB_RAW_URL` (mirrors).
- **Exit codes:** `--check` 0 / 10 (update available); no terminal without `--yes`: 2; network, unsupported method, write permission, checksum: 4.

## 8. Versioning and compatibility

**Semantic Versioning (DIST-07)**

Format:

```text
MAJOR.MINOR.PATCH
```

| Change                                | Version component | Example        |
|---------------------------------------|-------------------|----------------|
| Breaking CLI/API/schema/config change | MAJOR             | 1.2.0 -> 2.0.0 |
| New backward-compatible functionality | MINOR             | 1.2.0 -> 1.3.0 |
| Backward-compatible bug fix           | PATCH             | 1.2.0 -> 1.2.1 |

Additional rules:

- Rule IDs are immutable after release (plan 03).
- Rule behavior changes must be documented.
- Report schemas follow their own schema versioning.
- Configuration changes require migration documentation when necessary.
- Deprecated functionality must have a documented removal policy.
- Pre-release versions
