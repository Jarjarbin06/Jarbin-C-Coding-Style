# 10 — Integrations

|                     |                                                                                     |
|---------------------|-------------------------------------------------------------------------------------|
| **Status**          | v0.2 — implemented except Docker, LSP and the Epitech compat output (S4 pending)    |
| **Date**            | 2026-11-30                                                                          |
| **Depends on**      | 02 CLI, 06 Diagnostics, 08 Output                                                   |
| **Feeds**           | 11, 12                                                                              |
| **Decision prefix** | `INT-`                                                                              |

## 1. Purpose and scope

Roadmap definition: *define Git integration, CI/CD, GitHub Actions, editor integrations and potential Epitech infrastructure integration.*

Integrations are **thin adapters** around the CLI contract (flags, exit codes, report schemas) defined in plans 02 and 08. Anything an integration needs that the CLI cannot do is a *CLI gap*, listed in section 10 and fed back to plan 02.

**Guiding rules**

- The CLI is the integration surface; integrations never reach into Python internals.
- JCCS never executes repository code and makes no network calls during `check` (plan 05 security notes).
- Provider-specific behaviour lives in `integrations/`; serialization stays in `outputs/` (plan 01).

## 2. Capability matrix

| Integration                                   | Needs from the CLI                         | Release                    |
|-----------------------------------------------|--------------------------------------------|----------------------------|
| Git helpers (`--changed-only`, tracked files) | git ref handling, `--stdin-filelist`       | v1                         |
| Generic CI contract                           | `--ci`, `--format`, `--report`, exit codes | v1                         |
| GitHub Actions (composite action + docs)      | `--format github`, SARIF, step summary     | v1                         |
| Docker image                                  | entrypoint `jccs`                          | v1                         |
| pre-commit hook                               | positional `PATH ...`                      | v1                         |
| GitLab CI / Jenkins / others                  | JUnit, (optional) `gitlab` format          | v1 docs, formats on demand |
| Editors via output formats                    | stable text line format, `--stdin`         | v1 docs                    |
| LSP server                                    | `--stdin`, JSON diagnostics                | v2                         |
| Epitech parity/compat                         | parity tests, optional compat format       | v1 (tests), later (format) |

## 3. Git integration (INT-01)

Implemented in `integrations/git/` by calling the `git` executable (no libgit2 dependency).

| Capability     | Behaviour                                                                                                                                                                                                                                                   |
|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Repo detection | `git rev-parse --show-toplevel`; absence of git or a repo is **not an error** unless a git-dependent flag is used (then exit 4)                                                                                                                             |
| Tracked files  | `git ls-files -z` (and `-co --exclude-standard` when untracked files count)                                                                                                                                                                                 |
| Changed files  | `git diff --name-only -z --diff-filter=ACMR <ref>...HEAD` (merge-base semantics) plus working-tree changes; renames reported under the new path                                                                                                             |
| Staged files   | Special ref `:staged` -> `git diff --cached ...` (candidate, for hooks)                                                                                                                                                                                     |
| Shallow clones | If the base ref is missing: exit 4 with remediation text (`fetch-depth: 0` in GitHub Actions, or `git fetch origin <ref>`)                                                                                                                                  |
| Submodules     | Skipped by default                                                                                                                                                                                                                                          |
| Safety         | `subprocess` with an argument list (never `shell=True`), `--end-of-options`/`rev-parse --verify` for ref arguments so a ref beginning with `-` cannot inject options, timeouts on every call, `GIT_*` environment sanitised, output parsed as NUL-separated |
| Performance    | One or two git calls per run, never per file                                                                                                                                                                                                                |

## 4. Generic CI contract

A provider-independent, documented recipe: install pinned version -> run `jccs check --ci ...` -> publish artifacts -> interpret the exit code.

| Concern       | Contract                                                                                                                                                       |
|---------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Invocation    | `jccs check --ci --format <fmt> --report json:jccs.json --report sarif:jccs.sarif`                                                                             |
| Exit codes    | Table in plan 02; `--exit-zero` only for report-only stages                                                                                                    |
| Determinism   | `--ci` reports are byte-reproducible (plan 08)                                                                                                                 |
| Pull requests | `--changed-only <base-sha>` for speed; periodic full scans on the default branch                                                                               |
| Trust         | Run with a protected config (`--config` from the base branch or an organisation repo) when PR authors must not be able to weaken the gate (plan 05 section 11) |
| Cache         | Restore only from protected branches (plan 09, PERF-08)                                                                                                        |
| Preflight     | `jccs info --check-env` then `jccs info --json` for diagnostics                                                                                                |

## 5. GitHub Actions (INT-02)

**Composite action** (separate repo or `.github/actions/jccs/` in this one):

| Input                   | Maps to                                                          |
|-------------------------|------------------------------------------------------------------|
| `version`               | pinned install (`pipx install jccs==<version>`), cached          |
| `path`                  | positional paths / `--root`                                      |
| `config`                | `--config`                                                       |
| `fail-on`, `max-errors` | same flags                                                       |
| `changed-only`          | `--changed-only` (default: PR base SHA on `pull_request` events) |
| `sarif` (bool)          | adds `--report sarif:jccs.sarif` and uploads it                  |
| `exit-zero`             | `--exit-zero`                                                    |

Behaviour:

1. Install JCCS (pip/pipx or the Docker image), with the Python/pip cache.
2. Run `jccs check --ci --format github --report json:jccs.json [--report sarif:jccs.sarif]`.
3. Annotations appear inline on the PR (`github` format, capped; see plan 08 limits).
4. Append a markdown summary to `$GITHUB_STEP_SUMMARY`; set outputs (`findings`, `exit_code`) in `$GITHUB_OUTPUT`.
5. Upload JSON/SARIF as artifacts; upload SARIF to code scanning when permitted.

Constraints to document: SARIF upload needs `security-events: write` and a repository where code scanning is available (private repositories may require extra licensing); **pull requests from forks get read-only tokens** — SARIF upload is skipped and annotations/step summary are the fallback; `actions/checkout` defaults to a shallow clone, so `--changed-only` needs `fetch-depth: 0` or an explicit fetch.

Minimal workflow documented in `docs/user/ci-github.md`; the action itself is versioned with tags (`v1`) following plan 12.

## 6. Other CI systems (INT-07)

| System                            | Mechanism                                                                                                              |
|-----------------------------------|------------------------------------------------------------------------------------------------------------------------|
| GitLab CI                         | `--report junit:...xml` as `artifacts:reports:junit`; Code Quality widget needs the `gitlab` format (backlog, plan 08) |
| Jenkins                           | JUnit publisher; SARIF/Checkstyle via the warnings plugin if wanted                                                    |
| Azure DevOps, CircleCI, Bitbucket | JUnit + generic contract; documented one-liners                                                                        |
| Docker-based pipelines            | Official image (section 8)                                                                                             |

## 7. pre-commit and git hooks (INT-03)

- Ship `.pre-commit-hooks.yaml` with two hooks: `jccs-check` (`entry: jccs check --ci`, `types_or: [c, header]`, `pass_filenames: true` — requires **positional paths**) and a manual-stage `jccs-fix`.
- Plain git hook example: `jccs check --changed-only :staged --ci -s`.
- Hooks must stay fast: cache on, serial below a file threshold (plan 09).
- Never auto-fix inside a commit hook by default (hook modifying files surprises users); offer `jccs-fix` as an opt-in stage.

## 8. Docker image

- Multi-architecture image on GHCR, tags: exact version, `major`, `latest`.
- Non-root user; works with a read-only root filesystem and a mounted working directory; entrypoint `jccs`.
- Pinned base image digest, minimal layers, SBOM and provenance attached (plan 12).
- Provides a hermetic way to run on CI runners without a suitable Python.

## 9. Editors (INT-04)

| Stage          | Approach                                                                                                                                                                              |
|----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| v1 (docs only) | The stable text line format is regex-friendly: VS Code `problemMatcher`, Vim `errorformat`, Emacs `compilation-error-regexp-alist`, CLion file watchers; JSON for richer integrations |
| v1.x           | `check --stdin --stdin-filename <name>` to lint unsaved buffers (candidate flags) and `--fix --diff` for code actions                                                                 |
| v2             | `jccs lsp` language server (new subcommand) providing diagnostics and quick fixes; thin VS Code extension and Neovim config as separate repositories                                  |

Editors never apply fixes without an explicit user action.

## 10. Epitech infrastructure (INT-05)

JCCS is an **unofficial** tool inspired by the official Epitech coding style; documentation and output must never claim equivalence with the official grader.

| Topic                | Plan                                                                                                                                                                                                                                                                |
|----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Official checker     | Understood to be distributed as a Docker image producing a line-based report (`path:line: SEVERITY:CODE` style) and used by Epitech's own CI templates. **Spike S4:** confirm the image name, invocation, output file name and format before relying on any of this |
| Parity testing       | Nightly job runs the official checker and JCCS on the same corpus, produces a **parity report** per rule (agree / false positive / false negative) and tracks the percentage over time (plan 11)                                                                    |
| Compatibility output | Optional `epitech`-style report (same line format and file name) so existing student CI templates could swap the checker; backlog (plan 08, OUT-06) pending S4                                                                                                      |
| Preset               | `epitech` preset aims at parity; deviations documented rule by rule in the coverage matrix (plan 03)                                                                                                                                                                |
| Grading context      | Inline suppression disabled in the `epitech` preset (plan 06); documentation explains that JCCS results are advisory                                                                                                                                                |
| Licensing            | Check the licence/permission of the official specification text before reproducing any wording; refer to rule codes only                                                                                                                                            |
| Coordination         | Consider contacting the Epitech pedagogical team about listing JCCS as a community tool; track official specification updates (plan 12 maintenance)                                                                                                                 |

## 11. Security model for integrations

- CI frequently analyses **untrusted pull requests**. JCCS therefore: executes no repository code, loads plugins only from user config, never follows symlinks outside the root, enforces file-size and time limits, and makes no network calls in `check`.
- Do not print environment variables; mask tokens if they appear in paths or messages.
- Prefer pinned, hash-verified installs in CI docs; recommend `pull_request` over `pull_request_target`.
- Supply chain: signed releases, provenance and SBOM (plan 12).

## 12. CLI gaps found (feed back to plan 02)

| Gap                               | Needed by                |
|-----------------------------------|--------------------------|
| Positional `PATH ...` for `check` | pre-commit, editors      |
| `--changed-only :staged`          | git hooks                |
| `--stdin` + `--stdin-filename`    | editors, LSP             |
| `--color always\|never\|auto`     | CI logs that render ANSI |
| `--max-annotations <n>`           | GitHub caps              |
| `--log-dir` / `--log-file`        | CI artifact collection   |
| `--write-baseline`                | onboarding in CI         |

## 12.1 Implementation notes (2026-12-02)

- `sources/integrations/git/repository.py`: `--changed-only <ref>` (merge base `<ref>...HEAD`, plus staged, unstaged and untracked files; `ACMR` filter; submodules ignored) and `--changed-only :staged`. git runs with an argument list, a timeout, `GIT_*` removed from the environment, and `rev-parse --verify --end-of-options` for refs. The whole project stays loaded; findings are reported for the changed files only (same mechanism as positional paths). No git, no work tree, or unknown ref (with the shallow-clone hint): exit 4.
- `--stdin-filelist` (lines, or NUL-separated with `--null`), combined with positional paths. `--stdin` + `--stdin-filename` analyse an unsaved buffer (the rest of the project from disk); `--fix` needs `--diff` there.
- `sources/integrations/ci/github.py`: under `--ci` with `GITHUB_ACTIONS=true`, the markdown job summary is appended to `$GITHUB_STEP_SUMMARY` and `findings`, `counted`, `exit_code`, `exit_reason` to `$GITHUB_OUTPUT`. `--max-annotations` caps the `github` format with a notice.
- Shipped files: `action.yml` (composite action at the repository root, inputs passed through environment variables, never interpolated into scripts; installs from PyPI, so it works once JCCS is published), `.pre-commit-hooks.yaml` (`language: system`; `jccs-fix` on the manual stage), user documentation in `docs/user/` (GitHub, other CI, git hooks, editors, trust model).
- Not done: Docker image (decided 2026-12-02: no Docker), LSP (v2), Epitech compat output and parity job (spike S4).

## 13. Decisions register

| ID     | Decision         | Options                                        | Recommendation                                    | Status   |
|--------|------------------|------------------------------------------------|---------------------------------------------------|----------|
| INT-01 | Git access       | libgit2/GitPython / `git` subprocess           | `git` subprocess with strict argument handling    | Accepted |
| INT-02 | GitHub Actions   | Docs only / official composite action          | Official composite action + docs + Docker image   | Accepted without Docker; action in this repository |
| INT-03 | pre-commit       | Docs only / hook definitions                   | Ship `.pre-commit-hooks.yaml`                     | Accepted |
| INT-04 | Editors          | Extensions now / output formats now, LSP later | Formats + stdin first, LSP in v2                  | Proposed |
| INT-05 | Epitech          | None / parity tests + optional compat output   | Parity tests in v1; compat output after S4        | Proposed |
| INT-06 | CI trust model   | Implicit / explicit documented model           | Explicit (section 11)                             | Proposed |
| INT-07 | Other CI systems | Dedicated plugins / generic formats            | Generic formats and docs; formats added on demand | Proposed |

## 14. Risks

| Risk                                             | Mitigation                                           |
|--------------------------------------------------|------------------------------------------------------|
| Official checker details differ from assumptions | Spike S4 before committing to compat output          |
| Provider limits (annotations, SARIF size)        | Caps, summaries, artifacts as fallback               |
| Hook slowness annoys users                       | Cache, changed-only, serial mode, budgets            |
| Untrusted PR weakens the gate via config         | Protected config guidance, `epitech` preset policy   |
| Maintaining many integrations                    | Keep them thin; contract tests; formats via registry |

## 15. Planning tasks and exit criteria

- [ ] Run spike S4 (official checker invocation, output, licence) and record findings.
- [ ] Draft the composite action inputs/outputs and a reference workflow.
- [ ] Specify git behaviours as test cases (shallow clone, renames, submodules, detached HEAD).
- [ ] Decide v1 scope for editors and for the compat output format.
- [ ] Write the CI trust-model page.
- [ ] Decide which CLI gaps (section 12) are accepted into plan 02.

**Exit criteria:** CI contract approved; action design approved; Epitech integration approach confirmed by S4.

## 16. Open questions

1. Should the GitHub Action live in this repository or a dedicated one (marketplace-friendly)?
2. Is there interest from Epitech staff in an official integration, or is this a community tool only?
3. Which editors do target users actually use (VS Code, Vim/Neovim, Emacs, CLion)? This sets the v1 documentation priority.
